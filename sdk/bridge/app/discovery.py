"""
Discovers OpenAPI spec OR AgentTrust tool manifest from the target API
and converts it to Tool definitions.
Runs entirely inside the client's network — spec never leaves.

Supported formats:
  1. OpenAPI 3.x / Swagger 2.x  — standard spec at /openapi.json etc.
  2. AgentTrust Tool Manifest    — simpler format at /at-manifest.json
     For PHP, .NET, legacy systems without Swagger. Example:
     {
       "agenttrust_manifest": "1.0",
       "tools": [
         { "name": "list_students", "description": "...",
           "method": "GET", "path": "/students.php",
           "category": "students",
           "params": [{"name": "grade", "location": "query", "type": "string"}] }
       ]
     }
"""
import re
from typing import Any

import httpx

from .config import settings
from .models import Tool, ToolParam

_SPEC_PATHS = [
    "/openapi.json", "/swagger.json", "/api-docs",
    "/api/openapi.json", "/api/swagger.json",
    "/v1/openapi.json", "/docs/openapi.json",
    "/swagger/v1/swagger.json",
]

# AgentTrust manifest paths — checked before OpenAPI paths
_MANIFEST_PATHS = [
    "/at-manifest.json",
    "/api/at-manifest.json",
    "/agenttrust-manifest.json",
]

_WRITE_METHODS = {"post", "put", "patch", "delete"}

# Categories inferred from path/tag keywords
_CATEGORY_KEYWORDS = {
    "finance":      ["invoice", "payment", "billing", "account", "ledger", "tax", "revenue", "cost"],
    "sales":        ["sale", "order", "customer", "deal", "quote", "opportunity", "crm"],
    "hr":           ["employee", "salary", "payroll", "leave", "attendance", "staff", "hr"],
    "inventory":    ["product", "stock", "warehouse", "item", "inventory", "sku"],
    "procurement":  ["purchase", "vendor", "supplier", "requisition", "po", "procurement"],
    "support":      ["ticket", "issue", "case", "support", "helpdesk", "incident"],
    "reporting":    ["report", "analytics", "dashboard", "metric", "summary", "stat"],
}


def _make_auth_headers() -> dict:
    """Headers for fetching the OpenAPI spec — only static tokens, no JWT (spec is usually public)."""
    t = settings.api_auth_type
    if t == "api_key" and settings.api_key:
        return {settings.api_key_header: settings.api_key}
    if t == "bearer" and settings.api_bearer_token:
        return {"Authorization": f"Bearer {settings.api_bearer_token}"}
    # jwt_login: skip — JWT obtained lazily per request; spec endpoint is public
    # basic: skip for spec fetch — spec is usually public
    return {}


def _infer_category(path: str, tags: list[str], summary: str) -> str:
    text = " ".join([path, summary] + tags).lower()
    for category, keywords in _CATEGORY_KEYWORDS.items():
        if any(kw in text for kw in keywords):
            return category
    return "general"


def _path_to_name(method: str, path: str, operation_id: str | None) -> str:
    """Convert GET /api/v1/invoices/{id} → get_invoice_by_id"""
    if operation_id:
        # Clean up camelCase/PascalCase operationId
        name = re.sub(r"([A-Z])", r"_\1", operation_id).lower().strip("_")
        return re.sub(r"[^a-z0-9_]", "_", name)[:60]
    # Build from method + path
    parts = [method.lower()]
    for segment in path.strip("/").split("/"):
        if segment.startswith("{"):
            parts.append("by_" + segment.strip("{}"))
        elif segment not in ("api", "v1", "v2", "v3"):
            parts.append(re.sub(r"[^a-z0-9]", "_", segment.lower()))
    return "_".join(p for p in parts if p)[:60]


def _extract_params(detail: dict) -> list[ToolParam]:
    params = []
    # Path + query params
    for p in detail.get("parameters", []):
        schema = p.get("schema", {})
        params.append(ToolParam(
            name=p.get("name", ""),
            location=p.get("in", "query"),
            type=schema.get("type", "string"),
            required=p.get("required", False),
            description=p.get("description", ""),
        ))
    # Request body (simplified — extract top-level properties)
    body = detail.get("requestBody", {})
    content = body.get("content", {})
    for media_type in ("application/json", "application/x-www-form-urlencoded"):
        schema = content.get(media_type, {}).get("schema", {})
        props = schema.get("properties", {})
        required_body = schema.get("required", [])
        for prop_name, prop_schema in props.items():
            param_type = prop_schema.get("type", "string")
            items_type = prop_schema.get("items", {}).get("type", "string") if param_type == "array" else "string"
            params.append(ToolParam(
                name=prop_name,
                location="body",
                type=param_type,
                required=prop_name in required_body,
                description=prop_schema.get("description", ""),
                items_type=items_type,
            ))
        if props:
            break
    return params


def _is_full_url(url: str) -> bool:
    """True if the URL includes a path (not just scheme://host[:port])."""
    from urllib.parse import urlparse
    p = urlparse(url)
    return bool(p.path and p.path not in ("", "/"))


def manifest_to_tools(manifest: dict) -> list[Tool]:
    """Convert an AgentTrust tool manifest dict into Tool objects."""
    tools: list[Tool] = []
    for t in manifest.get("tools", []):
        method = t.get("method", "GET").upper()
        is_write = method in ("POST", "PUT", "PATCH", "DELETE")
        params = [
            ToolParam(
                name=p.get("name", ""),
                location=p.get("location", "query"),
                type=p.get("type", "string"),
                required=p.get("required", False),
                description=p.get("description", ""),
            )
            for p in t.get("params", [])
        ]
        tools.append(Tool(
            name=t.get("name", ""),
            description=t.get("description", ""),
            method=method,
            path=t.get("path", ""),
            params=params,
            category=t.get("category", "general"),
            sensitivity="confidential" if is_write else "internal",
            enabled=not is_write,
            is_write=is_write,
        ))
    return tools


async def fetch_spec(base_url: str | None = None) -> dict | None:
    url = (base_url or settings.api_url).rstrip("/")
    if not url:
        return None
    headers = _make_auth_headers()
    async with httpx.AsyncClient(timeout=10, follow_redirects=True) as client:
        # If a full URL with path is given, fetch it directly first
        if _is_full_url(url):
            try:
                resp = await client.get(url, headers=headers)
                if resp.status_code == 200:
                    data = resp.json()
                    # AgentTrust manifest format
                    if "agenttrust_manifest" in data:
                        return {"__at_manifest__": True, **data}
                    if "paths" in data or "openapi" in data or "swagger" in data:
                        return data
            except Exception:
                pass
            from urllib.parse import urlparse
            p = urlparse(url)
            url = f"{p.scheme}://{p.netloc}"

        # Try AgentTrust manifest paths first (simpler format, no Swagger needed)
        for path in _MANIFEST_PATHS:
            try:
                resp = await client.get(f"{url}{path}", headers=headers)
                if resp.status_code == 200:
                    data = resp.json()
                    if "agenttrust_manifest" in data:
                        return {"__at_manifest__": True, **data}
            except Exception:
                continue

        # Then probe OpenAPI spec paths
        for path in _SPEC_PATHS:
            try:
                resp = await client.get(f"{url}{path}", headers=headers)
                if resp.status_code == 200:
                    data = resp.json()
                    if "paths" in data or "openapi" in data or "swagger" in data:
                        return data
            except Exception:
                continue
    return None


def spec_to_tools(spec: dict, prefix: str = "") -> list[Tool]:
    tools: list[Tool] = []
    paths: dict[str, Any] = spec.get("paths", {})

    for path, methods in paths.items():
        for method, detail in methods.items():
            if not isinstance(detail, dict):
                continue
            if method.lower() not in ("get", "post", "put", "patch", "delete"):
                continue

            tags = detail.get("tags", [])
            summary = detail.get("summary", "") or detail.get("description", "")
            operation_id = detail.get("operationId")
            is_write = method.lower() in _WRITE_METHODS

            name = _path_to_name(method, path, operation_id)
            category = _infer_category(path, tags, summary)
            params = _extract_params(detail)

            tools.append(Tool(
                name=name,
                description=summary or f"{method.upper()} {path}",
                method=method.upper(),
                path=path,
                params=params,
                category=category,
                sensitivity="confidential" if is_write else "internal",
                enabled=not is_write,  # write ops disabled by default
                is_write=is_write,
            ))

    return tools
