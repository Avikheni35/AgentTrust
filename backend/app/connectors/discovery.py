"""
OpenAPI spec discovery + AI-assisted endpoint grouping.
"""
import json
from typing import Any

import httpx

from app.config import settings

# Common paths where OpenAPI specs live
_SPEC_PATHS = [
    "/openapi.json",
    "/swagger.json",
    "/api-docs",
    "/api/openapi.json",
    "/api/swagger.json",
    "/v1/openapi.json",
    "/docs/openapi.json",
    "/swagger/v1/swagger.json",
]

# AgentTrust manifest paths — simpler format for PHP/legacy systems
_MANIFEST_PATHS = [
    "/at-manifest.json",
    "/api/at-manifest.json",
    "/agenttrust-manifest.json",
]

_SKIP_CATEGORIES = {"auth", "health", "meta", "schema", "webhook", "internal"}


async def _obtain_jwt(base_url: str, auth_config: dict) -> str:
    """Call the ERP login endpoint and return a bearer token."""
    login_path = auth_config.get("login_path", "/api/auth/login")
    if login_path.startswith("http"):
        login_url = login_path
    elif login_path.startswith("/"):
        # Absolute path — resolve from server root, not API base
        from urllib.parse import urlparse
        p = urlparse(base_url)
        login_url = f"{p.scheme}://{p.netloc}{login_path}"
    else:
        login_url = base_url.rstrip("/") + "/" + login_path

    username_field = auth_config.get("username_field", "email")
    password_field = auth_config.get("password_field", "password")
    token_field = auth_config.get("token_field", "accessToken")

    extra = auth_config.get("login_extra", {})
    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.post(login_url, json={
            username_field: auth_config.get("username", ""),
            password_field: auth_config.get("password", ""),
            **extra,
        })
        resp.raise_for_status()
        return resp.json()[token_field]


def _make_headers(auth_type: str, auth_config: dict, _bearer_override: str | None = None) -> dict:
    if auth_type == "api_key":
        header = auth_config.get("header", "X-API-Key")
        return {header: auth_config.get("key", "")}
    if auth_type in ("bearer", "jwt_login"):
        token = _bearer_override or auth_config.get("token", "")
        return {"Authorization": f"Bearer {token}"}
    if auth_type == "basic":
        import base64
        creds = base64.b64encode(
            f"{auth_config.get('username','')}:{auth_config.get('password','')}".encode()
        ).decode()
        return {"Authorization": f"Basic {creds}"}
    return {}


async def discover_spec(base_url: str, auth_type: str, auth_config: dict, spec_url: str | None = None) -> dict | None:
    """Try known spec paths and return the first valid OpenAPI spec found."""
    base_url = base_url.rstrip("/")
    bearer = None
    if auth_type == "jwt_login":
        try:
            bearer = await _obtain_jwt(base_url, auth_config)
        except Exception:
            pass  # spec endpoint may not need auth
    headers = _make_headers(auth_type, auth_config, bearer)

    async with httpx.AsyncClient(timeout=10, follow_redirects=True) as client:
        # 1. Try the explicit spec_url first (no auth needed for spec endpoints)
        if spec_url:
            try:
                resp = await client.get(spec_url)
                if resp.status_code == 200:
                    data = resp.json()
                    if "paths" in data or "swagger" in data or "openapi" in data:
                        return {"spec": data, "spec_url": spec_url}
            except Exception:
                pass

        # 2. Try AgentTrust manifest format first (simpler, no Swagger needed)
        for path in _MANIFEST_PATHS:
            try:
                resp = await client.get(f"{base_url}{path}")
                if resp.status_code == 200:
                    data = resp.json()
                    if "agenttrust_manifest" in data:
                        return {"spec": data, "spec_url": f"{base_url}{path}", "__at_manifest__": True}
            except Exception:
                continue

        # 3. Also try /api-docs.json — common but not in the standard list
        extra_paths = ["/api-docs.json", "/api-docs/swagger.json"]
        for path in extra_paths + _SPEC_PATHS:
            try:
                resp = await client.get(f"{base_url}{path}")
                if resp.status_code == 200:
                    data = resp.json()
                    if "paths" in data or "swagger" in data or "openapi" in data:
                        return {"spec": data, "spec_url": f"{base_url}{path}"}
            except Exception:
                continue
    return None


def manifest_to_groups(manifest: dict) -> list[dict]:
    """Convert AT manifest to connector endpoint groups (same shape as group_endpoints returns)."""
    from collections import defaultdict
    by_category: dict[str, list] = defaultdict(list)
    for tool in manifest.get("tools", []):
        cat = tool.get("category", "general")
        by_category[cat].append(tool.get("path", ""))

    groups = []
    for category, paths in by_category.items():
        groups.append({
            "name": category.replace("_", " ").title(),
            "category": category,
            "endpoints": paths,
            "suggested_name_field": "id",
            "suggested_content_fields": ["name", "title", "description"],
        })
    return groups


def _summarise_spec(spec: dict) -> list[dict]:
    """Extract a lightweight summary of paths for AI grouping."""
    paths = spec.get("paths", {})
    summary = []
    for path, methods in paths.items():
        for method, detail in methods.items():
            if method.upper() not in ("GET", "POST"):
                continue
            summary.append({
                "path": path,
                "method": method.upper(),
                "summary": detail.get("summary", ""),
                "tags": detail.get("tags", []),
                "operationId": detail.get("operationId", ""),
            })
    return summary[:200]  # cap to avoid huge prompts


async def group_endpoints(spec: dict) -> list[dict]:
    """
    Use the configured LLM to group endpoints into business categories.
    Returns a list of groups, each with name, category, and endpoints.
    """
    summary = _summarise_spec(spec)
    if not summary:
        return []

    from app.llm.providers import get_chat_model
    llm = get_chat_model()

    prompt = f"""You are analysing an enterprise API spec.
Group the following API endpoints into logical business categories such as Finance, Procurement, HR, Sales, Inventory, Customers, Support, or similar.

Skip endpoints that are purely technical (auth, health checks, schema, webhooks, internal).

For each group return:
- name: human-readable group name (e.g. "Finance")
- category: snake_case key (e.g. "finance")
- endpoints: list of paths that belong to this group
- suggested_name_field: the JSON field likely to hold a record name/ID (e.g. "invoice_number", "id", "name")
- suggested_content_fields: list of fields likely to hold meaningful text content

Return ONLY valid JSON, an array of group objects. No explanation.

Endpoints:
{json.dumps(summary, indent=2)}
"""

    try:
        response = await llm.ainvoke(prompt)
        raw = response.content.strip()
        # Strip markdown code fences if present
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        groups: list[dict] = json.loads(raw)
        # Filter out technical/skip categories
        return [
            g for g in groups
            if g.get("category", "").lower() not in _SKIP_CATEGORIES
        ]
    except Exception:
        # Fallback: return all GET endpoints as one group
        get_paths = [e["path"] for e in summary if e["method"] == "GET"]
        return [{
            "name": "All Data",
            "category": "general",
            "endpoints": get_paths[:20],
            "suggested_name_field": "id",
            "suggested_content_fields": ["name", "description", "title"],
        }]


async def validate_connection(base_url: str, auth_type: str, auth_config: dict) -> bool:
    """Quick check that the base URL is reachable with the given credentials."""
    import structlog
    log = structlog.get_logger()
    base_url = base_url.rstrip("/")
    try:
        bearer = None
        if auth_type == "jwt_login":
            bearer = await _obtain_jwt(base_url, auth_config)
        headers = _make_headers(auth_type, auth_config, bearer)
        async with httpx.AsyncClient(timeout=8, follow_redirects=True) as client:
            resp = await client.get(base_url, headers=headers)
            log.info("validate_connection", url=base_url, status=resp.status_code)
            return resp.status_code < 500
    except Exception as exc:
        log.warning("validate_connection_failed", url=base_url, error=str(exc))
        return False
