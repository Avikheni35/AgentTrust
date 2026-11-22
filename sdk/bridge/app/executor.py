"""
Executes a tool call against the client's API.
Builds the HTTP request from tool definition + params, applies auth.
Raw data never leaves this process.
"""
from typing import Any

import httpx

from .config import settings
from .models import Tool


async def _get_jwt_token() -> str:
    login_url = settings.api_login_path
    if not login_url.startswith("http"):
        from urllib.parse import urlparse
        p = urlparse(settings.api_url)
        login_url = f"{p.scheme}://{p.netloc}{login_url}"
    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.post(login_url, json={
            "username": settings.api_username,
            "password": settings.api_password,
        })
        resp.raise_for_status()
        return resp.json()[settings.api_token_field]


async def _auth_headers() -> dict:
    t = settings.api_auth_type
    if t == "api_key":
        return {settings.api_key_header: settings.api_key}
    if t == "bearer":
        return {"Authorization": f"Bearer {settings.api_bearer_token}"}
    if t == "jwt_login":
        token = await _get_jwt_token()
        return {"Authorization": f"Bearer {token}"}
    if t == "basic":
        import base64
        creds = base64.b64encode(
            f"{settings.api_username}:{settings.api_password}".encode()
        ).decode()
        return {"Authorization": f"Basic {creds}"}
    return {}


async def execute_tool(tool: Tool, params: dict[str, Any]) -> dict[str, Any]:
    """
    Execute a tool call. Returns {"success": bool, "data": ..., "error": str}.
    """
    base = settings.api_url.rstrip("/")
    headers = await _auth_headers()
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
