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


async def _resolve_identity(authorization: str) -> CallerIdentity:
    """Decode a Keycloak JWT or exchange an offline/refresh token to get caller identity."""
    token = authorization.replace("Bearer ", "").strip()
    if not token:
        return _ANONYMOUS

    # Try to decode as a JWT access token first (3 dot-separated parts)
    if token.count(".") == 2:
        try:
            import base64, json as _json
            payload_b64 = token.split(".")[1]
            payload_b64 += "=" * (-len(payload_b64) % 4)
            payload = _json.loads(base64.urlsafe_b64decode(payload_b64))
            # Support both AgentTrust JWT format (roles: [...]) and Keycloak format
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
            pass

    # Try as an offline/refresh token — exchange for access token
    kc_url = settings.at_keycloak_url
    if not kc_url:
        from urllib.parse import urlparse
        p = urlparse(settings.at_url)
        kc_url = f"{p.scheme}://{p.hostname}:8080"

    try:
        async with httpx.AsyncClient(timeout=8) as client:
            resp = await client.post(
                f"{kc_url}/realms/{settings.at_keycloak_realm}/protocol/openid-connect/token",
                data={
                    "client_id": settings.at_keycloak_client_id,
                    "grant_type": "refresh_token",
                    "refresh_token": token,
                },
            )
            if resp.status_code == 200:
                access_token = resp.json()["access_token"]
                # Decode the new access token
                import base64, json as _json
                payload_b64 = access_token.split(".")[1]
                payload_b64 += "=" * (-len(payload_b64) % 4)
                payload = _json.loads(base64.urlsafe_b64decode(payload_b64))
                roles = payload.get("realm_access", {}).get("roles", [])
                return CallerIdentity(
                    user_id=payload.get("sub", "unknown"),
                    email=payload.get("email") or payload.get("preferred_username", "unknown"),
                    roles=roles,
                    authenticated=True,
                )
    except Exception:
        pass

    return _ANONYMOUS


def _tools_to_mcp() -> list[dict]:
    mcp = []
    for _, tool in all_enabled_tools():
        props: dict = {}
        required: list[str] = []
        for p in tool.params:
            type_map = {"integer": "integer", "number": "number", "boolean": "boolean"}
            props[p.name] = {
                "type": type_map.get(p.type, "string"),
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
async def mcp_post(body: dict, authorization: str = Header(default="")):
    """MCP JSON-RPC 2.0. Pass a Keycloak token to identify the caller."""
    caller = await _resolve_identity(authorization)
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
        # Require authentication for tool execution
        if not caller.authenticated:
            return _rpc_error(req_id, -32600,
                "Authentication required. Add your Keycloak token to the Authorization header.")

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
