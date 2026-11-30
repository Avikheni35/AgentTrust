"""
External agent registry — companies register their existing agents here
so they can call the checkpoint API for pre-action policy enforcement.
"""
import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import UserContext, get_current_user, require_role
from app.db.database import get_db
from app.db.models import ExternalAgent

router = APIRouter(prefix="/external-agents", tags=["External Agents"])


class ExternalAgentCreate(BaseModel):
    name: str
    description: str | None = None
    endpoint_url: str | None = None
    callback_url: str | None = None
    auth_type: str = "bearer"
    auth_config: dict = {}
    risk_class: str = "medium"


class ExternalAgentUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    endpoint_url: str | None = None
    callback_url: str | None = None
    auth_type: str | None = None
    auth_config: dict | None = None
    risk_class: str | None = None
    is_active: bool | None = None


def _serialize(agent: ExternalAgent) -> dict:
    return {
        "id": agent.id,
        "tenant_id": agent.tenant_id,
        "name": agent.name,
        "description": agent.description,
        "endpoint_url": agent.endpoint_url,
        "callback_url": agent.callback_url,
        # Never expose callback_secret or auth_config in list responses
        "has_callback_secret": bool(agent.callback_secret),
        "auth_type": agent.auth_type,
        "risk_class": agent.risk_class,
        "is_active": agent.is_active,
        "created_by": agent.created_by,
        "created_at": agent.created_at.isoformat() if agent.created_at else None,
    }


@router.get("")
async def list_external_agents(
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(ExternalAgent)
        .where(ExternalAgent.tenant_id == user.tenant_id)
        .order_by(ExternalAgent.created_at.desc())
    )
    return [_serialize(a) for a in result.scalars().all()]


@router.post("", status_code=201)
async def create_external_agent(
    body: ExternalAgentCreate,
    user: UserContext = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    # Auto-generate a callback signing secret
    callback_secret = secrets.token_hex(32)
    agent = ExternalAgent(
        tenant_id=user.tenant_id,
        name=body.name,
        description=body.description,
        endpoint_url=body.endpoint_url,
        callback_url=body.callback_url,
        callback_secret=callback_secret,
        auth_type=body.auth_type,
        auth_config=body.auth_config,
        risk_class=body.risk_class,
        created_by=user.email,
    )
    db.add(agent)
    await db.commit()
    await db.refresh(agent)
    result = _serialize(agent)
    # Return secret once on creation so the company can configure their agent
    result["callback_secret"] = callback_secret
    return result


@router.get("/{agent_id}")
async def get_external_agent(
    agent_id: str,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(ExternalAgent).where(
            ExternalAgent.id == agent_id,
            ExternalAgent.tenant_id == user.tenant_id,
        )
    )
    agent = result.scalar_one_or_none()
    if not agent:
        raise HTTPException(status_code=404, detail="External agent not found")
    return _serialize(agent)


@router.patch("/{agent_id}")
async def update_external_agent(
    agent_id: str,
    body: ExternalAgentUpdate,
    user: UserContext = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(ExternalAgent).where(
            ExternalAgent.id == agent_id,
            ExternalAgent.tenant_id == user.tenant_id,
        )
    )
    agent = result.scalar_one_or_none()
    if not agent:
        raise HTTPException(status_code=404, detail="External agent not found")

    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(agent, field, value)

    await db.commit()
    return _serialize(agent)


@router.post("/{agent_id}/rotate-secret")
async def rotate_callback_secret(
    agent_id: str,
    user: UserContext = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    """Generate a new callback signing secret. The old one stops working immediately."""
    result = await db.execute(
        select(ExternalAgent).where(
            ExternalAgent.id == agent_id,
            ExternalAgent.tenant_id == user.tenant_id,
        )
    )
    agent = result.scalar_one_or_none()
    if not agent:
        raise HTTPException(status_code=404, detail="External agent not found")

    new_secret = secrets.token_hex(32)
    agent.callback_secret = new_secret
    await db.commit()
    return {"agent_id": agent_id, "callback_secret": new_secret}


@router.delete("/{agent_id}", status_code=204)
async def delete_external_agent(
    agent_id: str,
    user: UserContext = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(ExternalAgent).where(
            ExternalAgent.id == agent_id,
            ExternalAgent.tenant_id == user.tenant_id,
        )
    )
    agent = result.scalar_one_or_none()
    if not agent:
        raise HTTPException(status_code=404, detail="External agent not found")
    await db.delete(agent)
    await db.commit()
