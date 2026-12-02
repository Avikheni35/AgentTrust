"""
Executes a tool call against the client's API.
Builds the HTTP request from tool definition + params, applies auth.
Raw data never leaves this process.
"""
import json
import time
from typing import Any

import httpx

from .config import settings
from .models import Tool

# JWT cache: base_url → (token, expiry_timestamp)
_jwt_cache: dict[str, tuple[str, float]] = {}
_JWT_TTL = 55 * 60  # 55 minutes (refresh before typical 1h expiry)
_JWT_DISK_FILE = "/data/jwt_tokens.json"


def _load_jwt_cache():
    """Load persisted tokens from disk on startup."""
    import json
    from pathlib import Path
    p = Path(_JWT_DISK_FILE)
    if p.exists():
        try:
            data = json.loads(p.read_text())
            now = time.time()
            for key, (token, expiry) in data.items():
                if expiry > now:  # only load non-expired tokens
                    _jwt_cache[key] = (token, expiry)
        except Exception:
            pass


def _save_jwt_cache():
    """Persist current token cache to disk."""
    import json
    from pathlib import Path
    try:
        Path(_JWT_DISK_FILE).write_text(json.dumps(_jwt_cache))
    except Exception:
        pass


_load_jwt_cache()


async def _get_jwt_token_for(base_url: str, auth) -> str:
    """Caches the JWT in memory + disk for 55 min to avoid rate-limiting login endpoints."""
    cache_key = f"{base_url}:{getattr(auth, 'username', '')}"
    cached = _jwt_cache.get(cache_key)
    if cached and time.time() < cached[1]:
        return cached[0]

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

    if not login_extra and settings.api_login_tenant_code:
        login_extra = {"tenantCode": settings.api_login_tenant_code}

    body: dict = {username_field: username, "password": password, **login_extra}

    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.post(login_url, json=body)
        resp.raise_for_status()
        token = resp.json()[token_field]

    _jwt_cache[cache_key] = (token, time.time() + _JWT_TTL)
    _save_jwt_cache()
    return token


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


async def execute_tool(tool: Tool, params: dict[str, Any], user_context: dict | None = None) -> dict[str, Any]:
    """
    Execute a tool call. Returns {"success": bool, "data": ..., "error": str}.

    Auth priority:
      1. user_context["external_token"] — the user's own token from credential delegation login.
         The downstream system sees the real user and can enforce its own RBAC/audit.
      2. Service account from integration auth_config — fallback for users who logged in locally
         (not via credential delegation) or when no external token is cached.

    Service account is still used for tool discovery and initial setup (see _pull_connectors_from_cloud).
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

    # Use the user's own external token when available — service account is fallback only
    external_token = (user_context or {}).get("external_token")
    if external_token:
        headers = {
            "Authorization": f"Bearer {external_token}",
            "Accept": "application/json",
        }
        user_email = (user_context or {}).get("email", "")
        user_role = (user_context or {}).get("role", "")
        if user_email:
            headers["X-AT-User-Email"] = user_email
        if user_role:
            headers["X-AT-User-Role"] = user_role
    else:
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
            # Coerce string → list when the param is typed as array (Claude may pass JSON string)
            if p.type == "array" and isinstance(value, str):
                try:
                    value = json.loads(value)
                except (json.JSONDecodeError, ValueError):
                    pass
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
