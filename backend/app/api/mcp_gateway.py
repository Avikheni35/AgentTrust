"""
MCP (Model Context Protocol) gateway.
Any MCP-compatible AI — Claude Desktop, Cursor, LangChain, custom agents —
can connect here and call tools in the client's network through the bridge tunnel.
All calls go through the policy engine first.
"""
import json
import uuid
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import StreamingResponse

from app.auth.dependencies import UserContext, get_current_user
from app.api.bridge import get_enabled_tools
from app.api.bridge_tunnel import call_via_tunnel, has_tunnel
from app.policies.engine import PolicyDecision, evaluate as policy_evaluate
from app.audit import service as audit_service
from app.db.database import get_db
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/mcp", tags=["MCP Gateway"])


def _tools_to_mcp(tools: list[dict]) -> list[dict]:
    """Convert bridge tool definitions to MCP tool schema format."""
    mcp_tools = []
    for t in tools:
        props: dict = {}
        required: list[str] = []
        for p in t.get("params", []):
            type_map = {"integer": "integer", "number": "number", "boolean": "boolean"}
            props[p["name"]] = {
                "type": type_map.get(p.get("type", "string"), "string"),
                "description": p.get("description") or p["name"],
            }
            if p.get("required"):
                required.append(p["name"])
        mcp_tools.append({
            "name": t["name"],
            "description": t.get("description", f"Call {t['name']}"),
            "inputSchema": {
                "type": "object",
                "properties": props,
                "required": required,
            },
        })
    return mcp_tools


# ── MCP over HTTP POST (JSON-RPC 2.0) ────────────────────────────────────────

@router.post("/{tenant_id}")
async def mcp_endpoint(
    tenant_id: str,
    body: dict,
    authorization: str = Header(default=""),
    db: AsyncSession = Depends(get_db),
):
    """
    MCP JSON-RPC 2.0 endpoint.

    Claude Desktop config:
    {
      "mcpServers": {
        "mycompany": {
          "url": "https://api.agenttrust.io/v1/mcp/<tenant_id>",
          "headers": { "Authorization": "Bearer <mcp_token>" }
        }
      }
    }
    """
    # Authenticate MCP token
    token = authorization.replace("Bearer ", "").strip()
    try:
        from app.auth.dependencies import _validate_token
        from app.db.database import AsyncSessionLocal
        async with AsyncSessionLocal() as db:
            user = await _validate_token(token, db)
    except Exception:
        return _rpc_error(body.get("id"), -32600, "Unauthorized")

    if user.tenant_id != tenant_id:
        return _rpc_error(body.get("id"), -32600, "Tenant mismatch")

    method = body.get("method")
    req_id = body.get("id")
    params = body.get("params", {})

    # ── initialize ────────────────────────────────────────────────────────────
    if method == "initialize":
        return {
            "jsonrpc": "2.0", "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {
                    "name": "agenttrust-gateway",
                    "version": "1.0.0",
                    "description": f"AgentTrust policy-enforced tools for tenant {tenant_id}",
                },
            },
        }

    # ── tools/list ────────────────────────────────────────────────────────────
    if method == "tools/list":
        tools = get_enabled_tools(tenant_id)
        return {
            "jsonrpc": "2.0", "id": req_id,
            "result": {"tools": _tools_to_mcp(tools)},
        }

    # ── tools/call ────────────────────────────────────────────────────────────
    if method == "tools/call":
        tool_name = params.get("name")
        arguments = params.get("arguments", {})

        if not tool_name:
            return _rpc_error(req_id, -32602, "Missing tool name")

        # Find tool
        tools = get_enabled_tools(tenant_id)
        tool = next((t for t in tools if t["name"] == tool_name), None)
        if not tool:
            return _rpc_error(req_id, -32602, f"Tool '{tool_name}' not found or disabled")

        # Policy check
        action_data = {
            "type": "tool_call",
            "tool_name": tool_name,
            "max_sensitivity": tool.get("sensitivity", "internal"),
            "is_write": tool.get("is_write", False),
        }
        policy_result = await policy_evaluate(db, action="tool_call", action_data=action_data, user=user)

        if policy_result and policy_result.decision == PolicyDecision.DENY:
            await audit_service.write_event(db, tenant_id=tenant_id, event_type="mcp_tool_denied",
                user_id=user.user_id, payload={"tool": tool_name, "policy": policy_result.policy_name})
            return _rpc_error(req_id, -32603,
                f"Blocked by policy '{policy_result.policy_name}': {policy_result.reason}")

        if policy_result and policy_result.decision == PolicyDecision.REQUIRE_APPROVAL:
            await audit_service.write_event(db, tenant_id=tenant_id, event_type="mcp_tool_pending_approval",
                user_id=user.user_id, payload={"tool": tool_name})
            return _rpc_error(req_id, -32603,
                f"This tool requires approval from {policy_result.approver_role}.")

        # Check bridge tunnel is available
        if not has_tunnel(tenant_id):
            return _rpc_error(req_id, -32603,
                "Bridge is not connected. Start the AgentTrust Bridge in your network.")

        # Execute via tunnel
        result = await call_via_tunnel(tenant_id, tool_name, arguments)

        await audit_service.write_event(db, tenant_id=tenant_id, event_type="mcp_tool_called",
            user_id=user.user_id,
            payload={"tool": tool_name, "success": result.get("success"),
                     "sensitivity": tool.get("sensitivity")})

        content = json.dumps(result.get("data") or {"error": result.get("error")}, default=str)
        return {
            "jsonrpc": "2.0", "id": req_id,
            "result": {
                "content": [{"type": "text", "text": content}],
                "isError": not result.get("success", True),
            },
        }

    # ── resources/list (optional MCP capability) ──────────────────────────────
    if method == "resources/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"resources": []}}

    return _rpc_error(req_id, -32601, f"Method not found: {method}")


# ── SSE endpoint for streaming MCP (Claude Desktop uses this) ────────────────

@router.get("/{tenant_id}/sse")
async def mcp_sse(
    tenant_id: str,
    authorization: str = Header(default=""),
):
    """SSE connection for MCP protocol (used by Claude Desktop)."""
    async def event_stream():
        # Send server info
        yield f"data: {json.dumps({'type': 'endpoint', 'endpoint': f'/v1/mcp/{tenant_id}'})}\n\n"
        # Keep alive
        import asyncio
        while True:
            await asyncio.sleep(15)
            yield "data: {\"type\": \"ping\"}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def _rpc_error(req_id: Any, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}
