"""
Connector sync — runs at bridge, fetches records from customer APIs using local credentials.
Data never leaves the bridge; records are indexed into local ChromaDB.
"""
import json

import httpx

from . import integrations, local_rag


def _record_to_text(record: dict, name_field: str, content_fields: list[str]) -> tuple[str, str]:
    name = str(
        record.get(name_field)
        or record.get("id") or record.get("_id")
        or record.get("name") or "record"
    )
    parts = []
    for field in content_fields:
        val = record.get(field)
        if val is not None:
            parts.append(f"{field}: {val}")
    for k, v in record.items():
        if k not in content_fields and k != name_field and isinstance(v, (str, int, float, bool)):
            parts.append(f"{k}: {v}")
    content = "\n".join(parts) if parts else json.dumps(record, default=str)
    return name, content


async def _fetch_endpoint(client: httpx.AsyncClient, base_url: str, path: str, headers: dict) -> list[dict]:
    url = base_url.rstrip("/") + path
    records: list[dict] = []
    params: dict = {"page": 1, "limit": 50}
    goto_next = True

    for _ in range(20):
        if not goto_next:
            break
        try:
            resp = await client.get(url, headers=headers, params=params, timeout=15)
            if resp.status_code != 200:
                break
            data = resp.json()
            goto_next = False

            if isinstance(data, list):
                records.extend(data)
            elif isinstance(data, dict):
                batch = None
                for key in ("data", "items", "results", "records", "value"):
                    if key in data and isinstance(data[key], list):
                        batch = data[key]
                        break
                if batch is None:
                    for val in data.values():
                        if isinstance(val, list) and val and isinstance(val[0], dict):
                            batch = val
                            break

                if batch is not None:
                    records.extend(batch)
                    next_url = data.get("next") or data.get("nextLink")
                    if next_url:
                        url = next_url
                        params = {}
                        goto_next = True
                    elif "page" in data and ("totalPages" in data or "total" in data):
                        page_num = int(data.get("page", 1))
                        total_pages = int(data.get("totalPages", 1))
                        limit = int(data.get("limit", len(batch)) or len(batch) or 50)
                        total_records = int(data.get("total", 0))
                        has_more = (page_num < total_pages) or (total_records > 0 and len(records) < total_records)
                        if has_more and len(batch) > 0:
                            params = {"page": page_num + 1, "limit": limit}
                            goto_next = True
                    elif "limit" in data:
                        limit = int(data["limit"])
                        if len(batch) >= limit:
                            offset = int(data.get("offset", 0)) + len(batch)
                            params = {"offset": offset, "limit": limit}
                            goto_next = True
                else:
                    records.append(data)
        except Exception as e:
            print(f"[connector_sync] fetch error {url}: {e}")
            break

    return records


async def run_connector_sync(
    tenant_id: str,
    connector_id: str,
    base_url: str,
    endpoint_groups: list[dict],
    sensitivity: str = "internal",
    department: str | None = None,
) -> dict:
    """
    Fetch records from the customer API and index them into local ChromaDB.
    Uses bridge integration credentials — no credentials from cloud needed.
    """
    # Find matching integration by base_url
    matching_intg = None
    for intg in integrations.get_all():
        if intg.url.rstrip("/") == base_url.rstrip("/"):
            matching_intg = intg
            break

    if not matching_intg:
        return {
            "success": False,
            "error": f"No bridge integration found for {base_url}. Add it via INTEGRATIONS env var or bridge UI.",
            "records_indexed": 0,
        }

    from .executor import _auth_headers_for
    headers = await _auth_headers_for(matching_intg.url, matching_intg.auth)
    headers["Accept"] = "application/json"

    total = 0
    errors = []

    try:
        async with httpx.AsyncClient(follow_redirects=True) as client:
            for group in endpoint_groups:
                group_sensitivity = group.get("sensitivity") or sensitivity
                group_department = group.get("department") or department

                for ep in group.get("endpoints", []):
                    path = ep.get("path", "")
                    if not path:
                        continue
                    name_field = ep.get("name_field", "id")
                    content_fields = ep.get("content_fields", [])

                    records = await _fetch_endpoint(client, base_url, path, headers)

                    for record in records:
                        name, content = _record_to_text(record, name_field, content_fields)
                        ext_id = str(
                            record.get("id") or record.get("_id")
                            or record.get("uuid") or name
                        )
                        doc_id = f"{connector_id}_{ext_id}"

                        local_rag.add_text_chunk(
                            text=content,
                            tenant_id=tenant_id,
                            source_system=f"connector:{connector_id}",
                            document_name=name,
                            sensitivity=group_sensitivity,
                            department=group_department,
                            doc_id=doc_id,
                            chunk_index=0,
                        )
                        total += 1

        print(f"[connector_sync] ✓ connector:{connector_id} → {total} records indexed")
        return {"success": True, "records_indexed": total}

    except Exception as e:
        msg = str(e)
        print(f"[connector_sync] ✗ connector:{connector_id} error: {msg}")
        return {"success": False, "error": msg, "records_indexed": total}
