"""
MCP (Model Context Protocol) gateway.
Any MCP-compatible AI — Claude Desktop, Cursor, LangChain, custom agents —
can connect here and call tools in the client's network through the bridge tunnel.
All calls go through the policy engine first.
"""
import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import or_, select

from app.auth.dependencies import UserContext, get_current_user
from app.api.bridge import get_enabled_tools
from app.api.bridge_tunnel import call_via_tunnel, has_tunnel
from app.policies.engine import PolicyDecision, evaluate as policy_evaluate
from app.audit import service as audit_service
from app.db.database import get_db, AsyncSessionLocal
from app.db.models import Agent, MCPToken
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/mcp", tags=["MCP Gateway"])


def _tools_to_mcp(tools: list[dict]) -> list[dict]:
    """Convert bridge tool definitions to MCP tool schema format."""
    mcp_tools = []
    for t in tools:
        props: dict = {}
        required: list[str] = []
        for p in t.get("params", []):
            scalar_map = {"integer": "integer", "number": "number", "boolean": "boolean", "object": "object"}
            param_type = p.get("type", "string")
            if param_type == "array":
                props[p["name"]] = {
                    "type": "array",
                    "items": {"type": p.get("items_type") or "string"},
                    "description": p.get("description") or p["name"],
                }
            else:
                props[p["name"]] = {
                    "type": scalar_map.get(param_type, "string"),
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
    raw_token = authorization.replace("Bearer ", "").strip()
    user: UserContext | None = None

    if raw_token.startswith("at_mcp_"):
        # Opaque MCP token — look up hash in DB
        token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
        now = datetime.now(timezone.utc)
        async with AsyncSessionLocal() as token_db:
            result = await token_db.execute(
                select(MCPToken).where(
                    MCPToken.token_hash == token_hash,
                    MCPToken.tenant_id == tenant_id,
                    MCPToken.is_active == True,
                    or_(MCPToken.expires_at == None, MCPToken.expires_at > now),
                )
            )
            mcp_tok = result.scalar_one_or_none()
            if not mcp_tok:
                return _rpc_error(body.get("id"), -32600, "Unauthorized")
            mcp_tok.last_used_at = now
            await token_db.commit()
            user = UserContext(
                user_id=mcp_tok.id,
                email=mcp_tok.created_by,
                roles=["support_agent"],
                tenant_id=mcp_tok.tenant_id,
                department=None,
                region=None,
            )
    else:
        # Regular JWT path
        try:
            from app.auth.dependencies import _validate_token
            async with AsyncSessionLocal() as jwt_db:
                user = await _validate_token(raw_token, jwt_db)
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
        mcp_tools = _tools_to_mcp(tools)
        # Expose registered agents as callable tools
        agent_tools = await _agents_to_mcp(tenant_id, db)
        return {
            "jsonrpc": "2.0", "id": req_id,
            "result": {"tools": mcp_tools + agent_tools},
        }

    # ── tools/call ────────────────────────────────────────────────────────────
    if method == "tools/call":
        tool_name = params.get("name")
        arguments = params.get("arguments", {})

        # Agent tool call: agent__<slug>
        if tool_name and tool_name.startswith("agent__"):
            return await _run_agent_tool(tool_name, arguments, tenant_id, user, db, req_id)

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

        # Execute via tunnel — pass user context so bridge enforces per-role sensitivity
        result = await call_via_tunnel(
            tenant_id, tool_name, arguments,
            user_context={
                "user_id": user.user_id,
                "role": user.roles[0] if user.roles else "viewer",
                "roles": user.roles,
            },
        )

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
    db: AsyncSession = Depends(get_db),
):
    """SSE connection for MCP protocol (used by Claude Desktop)."""
    token = authorization.removeprefix("Bearer ").strip()
    if not token:
        raise HTTPException(status_code=401, detail="Missing authorization token")
    try:
        from app.auth.dependencies import _validate_token
        user = await _validate_token(token, db)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid token")
    if user.tenant_id != tenant_id:
        raise HTTPException(status_code=403, detail="Token tenant does not match requested tenant")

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


def _agent_slug(name: str) -> str:
    """Convert agent name to a safe MCP tool name: agent__<slug>"""
    import re
    return "agent__" + re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


async def _agents_to_mcp(tenant_id: str, db: AsyncSession) -> list[dict]:
    """Return active agents as MCP tools named agent__<slug>."""
    result = await db.execute(
        select(Agent).where(Agent.tenant_id == tenant_id, Agent.is_active == True)
    )
    agents = result.scalars().all()
    tools = []
    for a in agents:
        tools.append({
            "name": _agent_slug(a.name),
            "description": f"{a.purpose} (AgentTrust agent · risk: {a.risk_class})",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "request": {
                        "type": "string",
                        "description": "Natural-language instruction for the agent",
                    },
                    "planned_action": {
                        "type": "string",
                        "description": "Optional JSON string with action_data for policy evaluation",
                    },
                },
                "required": ["request"],
            },
        })
    return tools


async def _run_agent_tool(
    tool_name: str, arguments: dict, tenant_id: str,
    user: UserContext, db: AsyncSession, req_id: Any,
) -> dict:
    """Execute an agent tool call through the LangGraph orchestrator."""
    import re
    from app.agents.orchestrator import run_agent as _run_agent

    # Resolve agent by slug
    result = await db.execute(
        select(Agent).where(Agent.tenant_id == tenant_id, Agent.is_active == True)
    )
    agents = result.scalars().all()
    agent = next((a for a in agents if _agent_slug(a.name) == tool_name), None)
    if not agent:
        return _rpc_error(req_id, -32602, f"Agent '{tool_name}' not found or inactive")

    # Policy check: can this user run this agent?
    policy_result = await policy_evaluate(db, action="agent_run", action_data={
        "type": "agent_run",
        "agent_id": agent.id,
        "agent_name": agent.name,
        "risk_class": agent.risk_class,
        "has_write_tools": any(
            t.startswith(("post_", "put_", "patch_", "delete_"))
            for t in (agent.allowed_tools or [])
        ),
    }, user=user)
    if policy_result.decision == PolicyDecision.DENY:
        await audit_service.write_event(db, tenant_id=tenant_id, event_type="agent_run_denied",
            user_id=user.user_id,
            payload={"agent": tool_name, "policy": policy_result.policy_name, "reason": policy_result.reason})
        return _rpc_error(req_id, -32603,
            f"Access denied by policy '{policy_result.policy_name}': {policy_result.reason}")
    if policy_result.decision == PolicyDecision.REQUIRE_APPROVAL:
        return _rpc_error(req_id, -32603,
            f"Running this agent requires approval from a {policy_result.approver_role}.")

    request_text = arguments.get("request", "")
    planned_action_raw = arguments.get("planned_action")
    planned_action = None
    if planned_action_raw:
        try:
            planned_action = json.loads(planned_action_raw) if isinstance(planned_action_raw, str) else planned_action_raw
        except Exception:
            pass

    try:
        state = await _run_agent(
            db=db,
            run_id=str(uuid.uuid4()),
            agent_id=agent.id,
            user=user,
            request=request_text,
            planned_action=planned_action,
        )
        answer = state.get("answer") or ""
        citations = state.get("citations", [])
        status = state.get("status", "complete")
        content = json.dumps({"answer": answer, "status": status, "citations": citations}, default=str)
        return {
            "jsonrpc": "2.0", "id": req_id,
            "result": {
                "content": [{"type": "text", "text": content}],
                "isError": status not in ("complete", "await_approval"),
            },
        }
    except Exception as e:
        return _rpc_error(req_id, -32603, f"Agent execution failed: {e}")


def _rpc_error(req_id: Any, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}
