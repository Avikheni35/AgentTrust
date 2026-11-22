"""
Bridge registry — tracks connected bridges per tenant and proxies tool calls.
"""
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.auth.dependencies import UserContext, get_current_user

router = APIRouter(prefix="/bridges", tags=["Bridge"])

# In-memory registry: tenant_id → bridge info
# In production this would be stored in Redis/DB
_registry: dict[str, dict] = {}


# ── Models ────────────────────────────────────────────────────────────────────

class ToolDefinition(BaseModel):
    name: str
    description: str
    method: str
    path: str
    params: list[dict] = []
    category: str = "general"
    sensitivity: str = "internal"
    enabled: bool = True
    is_write: bool = False


class RegisterRequest(BaseModel):
    api_url: str
    api_title: str = ""
    bridge_url: str = ""
    tools: list[ToolDefinition]


class ExecuteRequest(BaseModel):
    tool: str
    params: dict[str, Any] = {}


# ── Internal helpers (used by query.py) ──────────────────────────────────────

def get_enabled_tools(tenant_id: str) -> list[dict]:
    """Return enabled bridge tools for a tenant (no auth needed — internal use)."""
    info = _registry.get(tenant_id)
    if not info:
        return []
    return [t for t in info["tools"].values() if t.get("enabled")]


async def proxy_tool_call(tenant_id: str, tool_name: str, params: dict[str, Any]) -> dict:
    """Call a tool on the bridge. Used by the query agentic loop."""
    info = _registry.get(tenant_id)
    if not info:
        return {"success": False, "error": "No bridge registered for this tenant"}

    tool = info["tools"].get(tool_name)
    if not tool or not tool.get("enabled"):
        return {"success": False, "error": f"Tool '{tool_name}' not found or disabled"}

    bridge_url = info.get("bridge_url", "http://host.docker.internal:3010")
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                f"{bridge_url}/execute",
                json={"tool": tool_name, "params": params},
            )
            result = resp.json()
            result["sensitivity"] = tool.get("sensitivity", "internal")
            return result
    except Exception as exc:
        return {"success": False, "error": str(exc), "data": None}


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register_bridge(
    body: RegisterRequest,
    user: UserContext = Depends(get_current_user),
):
    """Bridge calls this on startup to register itself and its tools."""
    _registry[user.tenant_id] = {
        "tenant_id": user.tenant_id,
        "api_url": body.api_url,
        "api_title": body.api_title,
        "bridge_url": body.bridge_url or "http://host.docker.internal:3010",
        "tools": {t.name: t.model_dump() for t in body.tools},
    }
    enabled = sum(1 for t in body.tools if t.enabled)
    return {
        "registered": True,
        "tenant_id": user.tenant_id,
        "total_tools": len(body.tools),
        "enabled_tools": enabled,
    }


@router.get("/")
async def get_bridge(user: UserContext = Depends(get_current_user)):
    """Get current bridge info for this tenant."""
    info = _registry.get(user.tenant_id)
    if not info:
        return {"registered": False}
    tools = list(info["tools"].values())
    return {
        "registered": True,
        "api_url": info["api_url"],
        "api_title": info["api_title"],
        "total_tools": len(tools),
        "enabled_tools": sum(1 for t in tools if t["enabled"]),
        "tools": tools,
    }


@router.post("/execute")
async def execute_tool(
    body: ExecuteRequest,
    user: UserContext = Depends(get_current_user),
):
    """
    Proxy a tool call to the registered bridge.
    AgentTrust acts as the policy enforcement point —
    the bridge executes the actual API call internally.
    """
    info = _registry.get(user.tenant_id)
    if not info:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No bridge registered for this tenant. Run the AgentTrust Bridge in your network.",
        )

    tool = info["tools"].get(body.tool)
    if not tool:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tool '{body.tool}' not found in bridge registry.",
        )
    if not tool.get("enabled"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Tool '{body.tool}' is disabled. Enable it in the Bridge UI.",
        )

    # Forward to bridge — bridge URL stored in registry
    # For local setup, bridge calls AgentTrust, so bridge_url is accessible from client's side.
    # We use the api_url root to derive the bridge URL.
    bridge_url = info.get("bridge_url", "http://host.docker.internal:3010")

    try:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                f"{bridge_url}/execute",
                json={"tool": body.tool, "params": body.params},
            )
            if resp.status_code == 404:
                raise HTTPException(404, f"Tool not found in bridge")
            if resp.status_code == 403:
                raise HTTPException(403, f"Tool disabled in bridge")
            return resp.json()
    except httpx.ConnectError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Bridge is unreachable. Make sure the AgentTrust Bridge is running in your network.",
        )


@router.get("/tools")
async def list_bridge_tools(user: UserContext = Depends(get_current_user)):
    """List all tools registered by the bridge for this tenant."""
    info = _registry.get(user.tenant_id)
    if not info:
        return {"tools": [], "registered": False}
    tools = list(info["tools"].values())
    by_category: dict[str, list] = {}
    for t in tools:
        by_category.setdefault(t["category"], []).append(t)
    return {
        "registered": True,
        "api_title": info["api_title"],
        "tools": by_category,
        "total": len(tools),
        "enabled": sum(1 for t in tools if t["enabled"]),
    }
