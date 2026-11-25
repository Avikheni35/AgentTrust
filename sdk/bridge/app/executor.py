"""
Executes a tool call against the client's API.
Builds the HTTP request from tool definition + params, applies auth.
Raw data never leaves this process.
"""
from typing import Any

import httpx

from .config import settings
from .models import Tool


async def _get_jwt_token_for(base_url: str, auth) -> str:
    """auth is an AuthConfig or settings-like object."""
    login_path = getattr(auth, "login_path", settings.api_login_path)
    if not login_path.startswith("http"):
        from urllib.parse import urlparse
        p = urlparse(base_url)
        login_url = f"{p.scheme}://{p.netloc}{login_path}"
    else:
        login_url = login_path

    username_field = getattr(auth, "username_field", None) or settings.api_login_username_field
    username = getattr(auth, "username", "") or settings.api_username
    password = getattr(auth, "password", "") or settings.api_password
    token_field = getattr(auth, "token_field", settings.api_token_field)
    login_extra = getattr(auth, "login_extra", {}) or {}

    # Legacy env-var tenantCode support
    if not login_extra and settings.api_login_tenant_code:
        login_extra = {"tenantCode": settings.api_login_tenant_code}

    body: dict = {username_field: username, "password": password, **login_extra}

    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.post(login_url, json=body)
        resp.raise_for_status()
        return resp.json()[token_field]


async def _auth_headers_for(base_url: str, auth) -> dict:
    t = getattr(auth, "type", settings.api_auth_type)
    if t == "api_key":
        header = getattr(auth, "api_key_header", settings.api_key_header)
        key = getattr(auth, "api_key", settings.api_key)
        return {header: key}
    if t == "bearer":
        token = getattr(auth, "bearer_token", settings.api_bearer_token)
        return {"Authorization": f"Bearer {token}"}
    if t == "jwt_login":
        token = await _get_jwt_token_for(base_url, auth)
        return {"Authorization": f"Bearer {token}"}
    if t == "basic":
        import base64
        u = getattr(auth, "username", settings.api_username)
        p = getattr(auth, "password", settings.api_password)
        creds = base64.b64encode(f"{u}:{p}".encode()).decode()
        return {"Authorization": f"Basic {creds}"}
    return {}


async def execute_tool(tool: Tool, params: dict[str, Any]) -> dict[str, Any]:
    """
    Execute a tool call. Returns {"success": bool, "data": ..., "error": str}.
    Looks up the integration to get its base URL and auth config.
    """
    from . import integrations as intg_store
    # Find the integration this tool belongs to
    base = settings.api_url.rstrip("/")
    auth_obj = settings  # fallback to global settings
    for intg in intg_store.get_all():
        for t in intg.tools:
            if t.name == tool.name:
                base = intg.url.rstrip("/")
                auth_obj = intg.auth
                break
    headers = await _auth_headers_for(base, auth_obj)
    headers["Accept"] = "application/json"

    # Build URL — fill in path parameters
    path = tool.path
    query_params: dict[str, Any] = {}
    body_params: dict[str, Any] = {}

    for p in tool.params:
        value = params.get(p.name)
        if value is None:
            continue
        if p.location == "path":
            path = path.replace(f"{{{p.name}}}", str(value))
        elif p.location == "query":
            query_params[p.name] = value
        elif p.location == "body":
            body_params[p.name] = value

    url = f"{base}{path}"

    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
            if tool.method == "GET":
                resp = await client.get(url, headers=headers, params=query_params)
            elif tool.method == "POST":
                resp = await client.post(url, headers=headers, json=body_params or None, params=query_params)
            elif tool.method == "PUT":
                resp = await client.put(url, headers=headers, json=body_params, params=query_params)
            elif tool.method == "PATCH":
                resp = await client.patch(url, headers=headers, json=body_params, params=query_params)
            elif tool.method == "DELETE":
                resp = await client.delete(url, headers=headers, params=query_params)
            else:
                return {"success": False, "error": f"Unsupported method: {tool.method}"}

        try:
            data = resp.json()
        except Exception:
            data = resp.text

        return {
            "success": resp.status_code < 400,
            "status_code": resp.status_code,
            "data": data,
            "error": None if resp.status_code < 400 else f"HTTP {resp.status_code}",
        }

    except Exception as exc:
        return {"success": False, "data": None, "error": str(exc)}
