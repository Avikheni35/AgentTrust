"""
Local MCP server built into the bridge.
Runs on localhost:7700/mcp.

Auth: pass a Keycloak token (or offline token) in the Authorization header.
The token identifies the user — their email and role flow into the audit log
and tool call context. Without a token, calls are attributed to "anonymous".

Offline tokens never expire and are ideal for Claude Desktop config.
Generate one:
  POST http://localhost:8080/realms/agenttrust/protocol/openid-connect/token
  client_id=agenttrust-frontend&grant_type=password&scope=offline_access
  &username=<user>&password=<pass>
  → use refresh_token (the offline token) directly as the Bearer value,
    or exchange it for an access token when needed.
"""
import json
from dataclasses import dataclass
from typing import Any

import httpx
from fastapi import APIRouter, Header
from fastapi.responses import StreamingResponse

from .config import settings
from .integrations import all_enabled_tools, get_all
from .executor import execute_tool

router = APIRouter(prefix="/mcp", tags=["MCP"])


@dataclass
class CallerIdentity:
    user_id: str
    email: str
    roles: list[str]
    authenticated: bool


_ANONYMOUS = CallerIdentity(user_id="anonymous", email="anonymous", roles=[], authenticated=False)

# Cache: (username, password) → (CallerIdentity, expiry_timestamp)
_credential_cache: dict[tuple[str, str], tuple["CallerIdentity", float]] = {}


def _decode_jwt_identity(token: str) -> "CallerIdentity | None":
    """Decode an AgentTrust or Keycloak JWT access token into a CallerIdentity."""
    if token.count(".") != 2:
        return None
    try:
        import base64, json as _json
        payload_b64 = token.split(".")[1]
        payload_b64 += "=" * (-len(payload_b64) % 4)
        payload = _json.loads(base64.urlsafe_b64decode(payload_b64))
        roles = (
            payload.get("roles")
            or payload.get("realm_access", {}).get("roles", [])
        )
        return CallerIdentity(
            user_id=payload.get("sub", "unknown"),
            email=payload.get("email") or payload.get("preferred_username", "unknown"),
            roles=roles if isinstance(roles, list) else [roles],
            authenticated=True,
        )
    except Exception:
        return None


async def _login_with_credentials(username: str, password: str) -> "CallerIdentity | None":
    """Exchange username+password against AgentTrust for a JWT and decode identity. Result is cached 7 hours."""
    import time
    cache_key = (username, password)
    cached = _credential_cache.get(cache_key)
    if cached and cached[1] > time.time():
        return cached[0]

    at_url = settings.at_url
    if not at_url:
        return None
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            resp = await client.post(
                f"{at_url}/v1/auth/login",
                json={"email": username, "password": password},
            )
            if resp.status_code == 200:
                token = resp.json().get("access_token", "")
                identity = _decode_jwt_identity(token)
                if identity:
                    _credential_cache[cache_key] = (identity, time.time() + 7 * 3600)
                    return identity
    except Exception as e:
        print(f"[mcp] credential login failed for {username}: {e}")
    return None


async def _resolve_identity(authorization: str, at_username: str = "", at_password: str = "") -> CallerIdentity:
    """Resolve caller identity from:
    1. X-AT-Username + X-AT-Password headers (employee credentials)
    2. Authorization: Bearer <jwt> header
    Falls back to anonymous if neither is provided or valid.
    """
    # Employee credential headers take priority
    if at_username and at_password:
        identity = await _login_with_credentials(at_username, at_password)
        if identity:
            return identity

    token = authorization.replace("Bearer ", "").strip()
    if not token:
        return _ANONYMOUS

    identity = _decode_jwt_identity(token)
    if identity:
        return identity

    return _ANONYMOUS


def _tools_to_mcp() -> list[dict]:
    mcp = []
    for _, tool in all_enabled_tools():
        props: dict = {}
        required: list[str] = []
        for p in tool.params:
            scalar_map = {"integer": "integer", "number": "number", "boolean": "boolean", "object": "object"}
            if p.type == "array":
                props[p.name] = {
                    "type": "array",
                    "items": {"type": getattr(p, "items_type", "string") or "string"},
                    "description": p.description or p.name,
                }
            else:
                props[p.name] = {
                    "type": scalar_map.get(p.type, "string"),
                    "description": p.description or p.name,
                }
            if p.required:
                required.append(p.name)
        mcp.append({
            "name": tool.name,
            "description": tool.description or f"{tool.method} {tool.path}",
            "inputSchema": {
                "type": "object",
                "properties": props,
                "required": required,
            },
        })
    return mcp


def _rpc_error(req_id: Any, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


async def _check_policy(caller: CallerIdentity, tool) -> str | None:
    """
    Ask AgentTrust cloud whether this caller may execute this tool.
    Returns an error string if denied, None if allowed.
    Falls back to allow if AgentTrust is unreachable (bridge is local-first).
    """
    at_url = settings.at_url
    if not at_url:
        return None  # no cloud configured, allow

    try:
        bridge_token = await get_token()
        async with httpx.AsyncClient(timeout=5) as client:
            resp = await client.post(
                f"{at_url}/v1/policies/evaluate",
                headers={"Authorization": f"Bearer {bridge_token}"},
                json={
                    "action": "tool_call",
                    "action_data": {
                        "type": "tool_call",
                        "tool_name": tool.name,
                        "max_sensitivity": getattr(tool, "sensitivity", "internal"),
                        "is_write": getattr(tool, "is_write", False),
                        # Caller context forwarded so policy conditions on user.role work
                        "caller_email": caller.email,
                        "caller_roles": caller.roles,
                    },
                    # Pass caller's role/dept so ABAC conditions evaluate against them
                    "user_override": {
                        "role": caller.roles[0] if caller.roles else "viewer",
                        "department": "unknown",
                        "region": "unknown",
                    },
                },
            )
            if resp.status_code == 200:
                data = resp.json()
                decision = data.get("decision", "allow").lower()
                if decision == "deny":
                    return f"Blocked by policy '{data.get('policy_name', 'unknown')}': {data.get('reason', 'access denied')}"
                if decision == "require_approval":
                    return f"This tool requires approval from {data.get('approver_role', 'an admin')}."
    except Exception as e:
        # If AgentTrust is unreachable, log and allow (bridge is local-first)
        print(f"[mcp] policy check skipped (AgentTrust unreachable): {e}")

    return None


@router.post("")
async def mcp_post(
    body: dict,
    authorization: str = Header(default=""),
    x_at_username: str = Header(default="", alias="X-AT-Username"),
    x_at_password: str = Header(default="", alias="X-AT-Password"),
):
    """MCP JSON-RPC 2.0. Identify caller via X-AT-Username/X-AT-Password or Bearer JWT."""
    caller = await _resolve_identity(authorization, x_at_username, x_at_password)
    method = body.get("method")
    req_id = body.get("id")
    params = body.get("params", {})

    if method == "initialize":
        integrations = get_all()
        api_name = integrations[0].name if integrations else "Bridge"
        return {
            "jsonrpc": "2.0", "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {
                    "name": "agenttrust-bridge",
                    "version": "1.0.0",
                    "description": f"AgentTrust Bridge — live tools from {api_name}",
                },
                # Caller identity sent back so the LLM can include it in context
                "_caller": {
                    "email": caller.email,
                    "roles": caller.roles,
                    "authenticated": caller.authenticated,
                },
            },
        }

    if method == "notifications/initialized":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}

    if method == "tools/list":
        return {
            "jsonrpc": "2.0", "id": req_id,
            "result": {"tools": _tools_to_mcp()},
        }

    if method == "tools/call":
        # Auth is optional for local MCP clients — anonymous callers still go through policy check

        tool_name = params.get("name")
        arguments = params.get("arguments", {})

        tool_obj = None
        for _, t in all_enabled_tools():
            if t.name == tool_name:
                tool_obj = t
                break

        if not tool_obj:
            return _rpc_error(req_id, -32602, f"Tool '{tool_name}' not found or disabled")

        # Policy check via AgentTrust cloud
        policy_result = await _check_policy(caller, tool_obj)
        if policy_result:
            return _rpc_error(req_id, -32603, policy_result)

        print(f"[mcp] {caller.email} ({'/'.join(caller.roles)}) → {tool_name}")
        result = await execute_tool(tool_obj, arguments)
        content = json.dumps(result.get("data") or {"error": result.get("error")}, default=str)
        return {
            "jsonrpc": "2.0", "id": req_id,
            "result": {
                "content": [{"type": "text", "text": content}],
                "isError": not result.get("success", True),
            },
        }

    if method == "resources/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"resources": []}}

    return _rpc_error(req_id, -32601, f"Method not found: {method}")


@router.get("/sse")
async def mcp_sse():
    """SSE endpoint for Claude Desktop streaming MCP."""
    async def stream():
        yield f"data: {json.dumps({'type': 'endpoint', 'endpoint': '/mcp'})}\n\n"
        import asyncio
        while True:
            await asyncio.sleep(15)
            yield "data: {\"type\": \"ping\"}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
