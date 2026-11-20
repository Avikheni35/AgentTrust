"""
Connector sync engine — fetches records from configured endpoints and indexes them.
"""
import json
import uuid
from datetime import datetime, timezone

import httpx
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.connectors.discovery import _make_headers, _obtain_jwt
from app.db.models import Connector, ConnectorEndpointGroup, ConnectorSyncLog, Document
from app.rag.ingestion import ingest_document

log = structlog.get_logger()


def _record_to_text(record: dict, name_field: str, content_fields: list[str]) -> tuple[str, str]:
    """Convert a JSON record to (name, text_content) for indexing."""
    name = str(record.get(name_field) or record.get("id") or record.get("_id") or record.get("name") or "record")

    parts = []
    for field in content_fields:
        val = record.get(field)
        if val is not None:
            parts.append(f"{field}: {val}")

    # Include all remaining string/number fields not already captured
    for k, v in record.items():
        if k not in content_fields and k != name_field and isinstance(v, (str, int, float, bool)):
            parts.append(f"{k}: {v}")

    content = "\n".join(parts) if parts else json.dumps(record, default=str)
    return name, content


async def _fetch_endpoint(
    client: httpx.AsyncClient,
    base_url: str,
    path: str,
    headers: dict,
) -> list[dict]:
    """Fetch records from a single endpoint, handling pagination."""
    url = base_url.rstrip("/") + path
    records: list[dict] = []
    params: dict = {"page": 1, "limit": 50}
    goto_next = True

    for _ in range(20):  # max 20 pages per endpoint
        if not goto_next:
            break
        try:
            resp = await client.get(url, headers=headers, params=params, timeout=15)
            if resp.status_code != 200:
                break
            data = resp.json()
            goto_next = False  # default: stop after one page unless pagination detected

            # Handle common response shapes
            if isinstance(data, list):
                records.extend(data)
                goto_next = False
            elif isinstance(data, dict):
                # Try common list keys; fall back to first array value in response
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

                    # Cursor / next-link pagination
                    next_url = data.get("next") or data.get("nextLink")
                    if next_url:
                        url = next_url
                        params = {}
                        goto_next = True
                    # Page-based: {page, totalPages} or {page, total, limit}
                    elif "page" in data and ("totalPages" in data or "total" in data):
                        page_num = int(data.get("page", 1))
                        total_pages = int(data.get("totalPages", 1))
                        limit = int(data.get("limit", len(batch)) or len(batch) or 50)
                        total_records = int(data.get("total", 0))
                        has_more = (page_num < total_pages) or (total_records > 0 and len(records) < total_records)
                        if has_more and len(batch) > 0:
                            params = {"page": page_num + 1, "limit": limit}
                            goto_next = True
                        else:
                            goto_next = False
                    # Offset-based pagination — only if response explicitly has a "limit" field
                    elif "limit" in data:
                        limit = int(data["limit"])
                        if len(batch) < limit:
                            goto_next = False
                        else:
                            offset = int(data.get("offset", 0)) + len(batch)
                            params = {"offset": offset, "limit": limit}
                            goto_next = True
                    else:
                        # No pagination metadata — full response returned at once
                        goto_next = False
                else:
                    records.append(data)
                    goto_next = False
        except Exception as e:
            log.warning("connector_fetch_error", url=url, error=str(e))
            break

    return records


async def run_sync(connector_id: str, db: AsyncSession) -> ConnectorSyncLog:
    """Run a full sync for a connector. Returns the sync log entry."""
    result = await db.execute(select(Connector).where(Connector.id == connector_id))
    connector = result.scalar_one_or_none()
    if not connector:
        raise ValueError(f"Connector {connector_id} not found")

    log_entry = ConnectorSyncLog(
        id=str(uuid.uuid4()),
        connector_id=connector.id,
        tenant_id=connector.tenant_id,
        started_at=datetime.now(timezone.utc),
        status="running",
    )
    db.add(log_entry)
    connector.status = "syncing"
    await db.commit()

    total_synced = 0
    error_msg = None

    try:
        result = await db.execute(
            select(ConnectorEndpointGroup).where(
                ConnectorEndpointGroup.connector_id == connector_id,
                ConnectorEndpointGroup.enabled == True,  # noqa: E712
            )
        )
        groups = result.scalars().all()

        bearer = None
        if connector.auth_type == "jwt_login":
            bearer = await _obtain_jwt(connector.base_url, connector.auth_config)
        headers = _make_headers(connector.auth_type, connector.auth_config, bearer)

        async with httpx.AsyncClient(follow_redirects=True) as client:
            for group in groups:
                group_synced = 0
                for ep_config in group.endpoints:
                    path = ep_config.get("path", "")
                    name_field = ep_config.get("name_field", "id")
                    content_fields = ep_config.get("content_fields", [])

                    records = await _fetch_endpoint(client, connector.base_url, path, headers)

                    for record in records:
                        name, content = _record_to_text(record, name_field, content_fields)
                        external_id = str(record.get("id") or record.get("_id") or record.get("uuid") or uuid.uuid4())

                        # Check if document already exists for this record
                        existing = await db.execute(
                            select(Document).where(
                                Document.tenant_id == connector.tenant_id,
                                Document.source_system == f"connector:{connector.id}",
                                Document.external_id == external_id,
                            )
                        )
                        doc = existing.scalar_one_or_none()

                        if doc:
                            # Delete old chunks and re-index
                            from app.db.models import DocumentChunk
                            from sqlalchemy import delete
                            await db.execute(
                                delete(DocumentChunk).where(DocumentChunk.document_id == doc.id)
                            )
                            doc.name = name
                            doc.sensitivity = group.sensitivity
                            doc.department = group.department
                            await db.flush()
                        else:
                            doc = Document(
                                id=str(uuid.uuid4()),
                                tenant_id=connector.tenant_id,
                                source_system=f"connector:{connector.id}",
                                external_id=external_id,
                                name=name,
                                file_type="json",
                                sensitivity=group.sensitivity,
                                department=group.department,
                                created_at=datetime.now(timezone.utc),
                            )
                            db.add(doc)
                            await db.flush()

                        # Index as text content
                        file_bytes = content.encode("utf-8")
                        await ingest_document(
                            db,
                            tenant_id=connector.tenant_id,
                            document=doc,
                            file_bytes=file_bytes,
                            file_type_override="txt",
                        )
                        group_synced += 1

                group.record_count = group_synced
                total_synced += group_synced

        connector.status = "active"
        connector.last_synced_at = datetime.now(timezone.utc)
        log_entry.status = "success"

    except Exception as e:
        error_msg = str(e)
        connector.status = "error"
        log_entry.status = "failed"
        log_entry.error = error_msg
        log.error("connector_sync_failed", connector_id=connector_id, error=error_msg)

    log_entry.finished_at = datetime.now(timezone.utc)
    log_entry.records_synced = total_synced
    await db.commit()
    return log_entry
