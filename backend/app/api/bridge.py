"""
Bridge API — connector config endpoint + in-memory tool registry populated by
the bridge tunnel when it registers its enabled tools.
Tools are also cached in Redis so they survive backend restarts.
"""
import json

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import UserContext, get_current_user
from app.db.database import get_db
from app.db.models import Connector, ConnectorEndpointGroup

router = APIRouter(prefix="/bridge", tags=["Bridge"])

# ── In-memory tool registry ───────────────────────────────────────────────────
_registered_tools: dict[str, list[dict]] = {}
_registered_prompts: dict[str, str] = {}


def _redis_tools_key(tenant_id: str) -> str:
    return f"bridge:tools:{tenant_id}"


def _redis_prompt_key(tenant_id: str) -> str:
    return f"bridge:prompt:{tenant_id}"


def register_tools(tenant_id: str, tools: list[dict], custom_prompt: str = ""):
    _registered_tools[tenant_id] = tools
    if custom_prompt:
        _registered_prompts[tenant_id] = custom_prompt
    # Persist to Redis so tools survive backend restarts
    try:
        import redis as redis_lib
        from app.config import settings
        r = redis_lib.from_url(settings.redis_url, decode_responses=True)
        r.set(_redis_tools_key(tenant_id), json.dumps(tools), ex=86400)
        if custom_prompt:
            r.set(_redis_prompt_key(tenant_id), custom_prompt, ex=86400)
    except Exception:
        pass  # Redis unavailable — in-memory only


def get_enabled_tools(tenant_id: str) -> list[dict]:
    # Return from memory if available
    if tenant_id in _registered_tools:
        return _registered_tools[tenant_id]
    # Fall back to Redis (backend restarted but bridge hasn't re-registered yet)
    try:
        import redis as redis_lib
        from app.config import settings
        r = redis_lib.from_url(settings.redis_url, decode_responses=True)
        cached = r.get(_redis_tools_key(tenant_id))
        if cached:
            tools = json.loads(cached)
            _registered_tools[tenant_id] = tools  # warm in-memory cache
            prompt = r.get(_redis_prompt_key(tenant_id))
            if prompt:
                _registered_prompts[tenant_id] = prompt
            return tools
    except Exception:
        pass
    return []


def get_bridge_custom_prompt(tenant_id: str) -> str:
    return _registered_prompts.get(tenant_id, "")


class BridgeRegisterRequest(BaseModel):
    api_url: str = ""
    api_title: str = "Bridge"
    bridge_url: str = ""
    tools: list[dict] = []
    custom_prompt: str = ""  # aggregated developer prompts from bridge integrations


@router.post("/register")
async def register_bridge(
    body: BridgeRegisterRequest,
    user: UserContext = Depends(get_current_user),
):
    """Bridge calls this on startup to publish its enabled tools to the cloud."""
    register_tools(user.tenant_id, body.tools, body.custom_prompt)
    return {"registered": len(body.tools), "tenant_id": user.tenant_id}


@router.get("/status")
async def bridge_status(user: UserContext = Depends(get_current_user)):
    from app.api.bridge_tunnel import has_tunnel
    tools = get_enabled_tools(user.tenant_id)
    return {
        "tenant_id": user.tenant_id,
        "tool_count": len(tools),
        "tools": tools,
        "tunnel_connected": has_tunnel(user.tenant_id),
    }


@router.get("/connectors")
async def get_bridge_connectors(
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Returns all active connectors for this tenant with full auth config.
    The bridge calls this on startup to self-configure without needing API_URL env vars.
    """
    result = await db.execute(
        select(Connector).where(
            Connector.tenant_id == user.tenant_id,
            Connector.status != "disabled",
        )
    )
    connectors = result.scalars().all()

    out = []
    for c in connectors:
        # Map ConnectorEndpointGroups → sensitivity config for the bridge
        groups_result = await db.execute(
            select(ConnectorEndpointGroup).where(
                ConnectorEndpointGroup.connector_id == c.id
            )
        )
        groups = groups_result.scalars().all()
        sensitivity_map = {
            ep["path"]: g.sensitivity
            for g in groups
            for ep in (g.endpoints or [])
            if ep.get("path")
        }

        out.append({
            "id": c.id,
            "name": c.name,
            "base_url": c.base_url,
            "auth_type": c.auth_type,
            "auth_config": c.auth_config or {},
            "spec_url": c.spec_url,
            "sensitivity_map": sensitivity_map,
        })

    return {"connectors": out}
