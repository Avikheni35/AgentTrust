import uuid
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.agents.group_orchestrator import run_group_task
from app.auth.dependencies import UserContext, get_current_user
from app.db.database import AsyncSessionLocal, get_db
from app.db.models import Agent, AgentGroup, AgentGroupMember, AgentMessage, GroupRun

router = APIRouter(prefix="/agent-groups", tags=["Agent Groups"])


# ── Schemas ───────────────────────────────────────────────────────────────────

class GroupCreate(BaseModel):
    name: str
    description: str | None = None


class GroupUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    is_active: bool | None = None


class MemberAdd(BaseModel):
    agent_id: str
    role: Literal["coordinator", "specialist"] = "specialist"


class MemberRoleUpdate(BaseModel):
    role: Literal["coordinator", "specialist"]


class GroupRunRequest(BaseModel):
    task: str = Field(..., min_length=1, max_length=4000)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _serialize_group(group: AgentGroup) -> dict:
    return {
        "id": group.id,
        "name": group.name,
        "description": group.description,
        "is_active": group.is_active,
        "created_by": group.created_by,
        "created_at": group.created_at.isoformat() if group.created_at else None,
        "members": [
            {
                "id": m.id,
                "agent_id": m.agent_id,
                "agent_name": m.agent.name if m.agent else None,
                "agent_purpose": m.agent.purpose if m.agent else None,
                "agent_risk_class": m.agent.risk_class if m.agent else None,
                "role": m.role,
                "added_at": m.added_at.isoformat() if m.added_at else None,
            }
            for m in (group.members or [])
        ],
    }


def _serialize_run(run: GroupRun, messages: list | None = None) -> dict:
    d = {
        "id": run.id,
        "group_id": run.group_id,
        "task": run.task,
        "status": run.status,
        "final_answer": run.final_answer,
        "subtask_runs": run.subtask_runs or [],
        "error": run.error,
        "created_at": run.created_at.isoformat() if run.created_at else None,
        "completed_at": run.completed_at.isoformat() if run.completed_at else None,
    }
    if messages is not None:
        d["messages"] = [
            {
                "id": m.id,
                "from_agent_id": m.from_agent_id,
                "from_agent_name": m.from_agent_name,
                "to_agent_id": m.to_agent_id,
                "to_agent_name": m.to_agent_name,
                "message_type": m.message_type,
                "content": m.content,
                "sequence": m.sequence,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in messages
        ]
    return d


# ── Background runner (owns its own DB session) ───────────────────────────────

async def _execute_group_run(
    run_id: str,
    group_id: str,
    user: UserContext,
    task: str,
) -> None:
    async with AsyncSessionLocal() as db:
        try:
            await run_group_task(db=db, group_run_id=run_id, group_id=group_id, user=user, task=task)
        except Exception:
            pass  # run_group_task writes its own failed status


# ── CRUD ──────────────────────────────────────────────────────────────────────

@router.get("")
async def list_groups(
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(AgentGroup)
        .where(AgentGroup.tenant_id == user.tenant_id, AgentGroup.is_active == True)
        .options(selectinload(AgentGroup.members).selectinload(AgentGroupMember.agent))
        .order_by(AgentGroup.created_at.desc())
    )
    return [_serialize_group(g) for g in result.scalars().all()]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_group(
    body: GroupCreate,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    group = AgentGroup(
        id=str(uuid.uuid4()),
        tenant_id=user.tenant_id,
        name=body.name,
        description=body.description,
        created_by=user.email,
    )
    db.add(group)
    await db.commit()
    await db.refresh(group)

    result = await db.execute(
        select(AgentGroup)
        .where(AgentGroup.id == group.id, AgentGroup.tenant_id == user.tenant_id)
        .options(selectinload(AgentGroup.members).selectinload(AgentGroupMember.agent))
    )
    return _serialize_group(result.scalar_one())


@router.get("/{group_id}")
async def get_group(
    group_id: str,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(AgentGroup)
        .where(AgentGroup.id == group_id, AgentGroup.tenant_id == user.tenant_id)
        .options(selectinload(AgentGroup.members).selectinload(AgentGroupMember.agent))
    )
    group = result.scalar_one_or_none()
    if not group:
        raise HTTPException(status_code=404, detail="Group not found")
    return _serialize_group(group)


@router.patch("/{group_id}")
async def update_group(
    group_id: str,
    body: GroupUpdate,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(AgentGroup).where(AgentGroup.id == group_id, AgentGroup.tenant_id == user.tenant_id)
    )
    group = result.scalar_one_or_none()
    if not group:
        raise HTTPException(status_code=404, detail="Group not found")
    for field, value in body.model_dump(exclude_none=True).items():
        setattr(group, field, value)
    await db.commit()

    result2 = await db.execute(
        select(AgentGroup)
        .where(AgentGroup.id == group_id, AgentGroup.tenant_id == user.tenant_id)
        .options(selectinload(AgentGroup.members).selectinload(AgentGroupMember.agent))
    )
    return _serialize_group(result2.scalar_one())


@router.delete("/{group_id}", status_code=204)
async def delete_group(
    group_id: str,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(AgentGroup).where(AgentGroup.id == group_id, AgentGroup.tenant_id == user.tenant_id)
    )
    group = result.scalar_one_or_none()
    if not group:
        raise HTTPException(status_code=404, detail="Group not found")
    await db.delete(group)
    await db.commit()


# ── Members ───────────────────────────────────────────────────────────────────

@router.post("/{group_id}/members", status_code=status.HTTP_201_CREATED)
async def add_member(
    group_id: str,
    body: MemberAdd,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # Verify group belongs to tenant
    grp = await db.execute(
        select(AgentGroup).where(AgentGroup.id == group_id, AgentGroup.tenant_id == user.tenant_id)
    )
    if not grp.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Group not found")

    # Verify agent belongs to tenant
    ag = await db.execute(
        select(Agent).where(Agent.id == body.agent_id, Agent.tenant_id == user.tenant_id, Agent.is_active == True)
    )
    if not ag.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Agent not found")

    # Prevent duplicate member
    existing = await db.execute(
        select(AgentGroupMember).where(
            AgentGroupMember.group_id == group_id,
            AgentGroupMember.agent_id == body.agent_id,
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Agent already in group")

    # Enforce one coordinator per group
    if body.role == "coordinator":
        existing_coord = await db.execute(
            select(AgentGroupMember).where(
                AgentGroupMember.group_id == group_id,
                AgentGroupMember.role == "coordinator",
            )
        )
        if existing_coord.scalar_one_or_none():
            raise HTTPException(status_code=409, detail="Group already has a coordinator")

    member = AgentGroupMember(
        id=str(uuid.uuid4()),
        group_id=group_id,
        agent_id=body.agent_id,
        role=body.role,
    )
    db.add(member)
    await db.commit()

    result = await db.execute(
        select(AgentGroup)
        .where(AgentGroup.id == group_id, AgentGroup.tenant_id == user.tenant_id)
        .options(selectinload(AgentGroup.members).selectinload(AgentGroupMember.agent))
    )
    return _serialize_group(result.scalar_one())


@router.delete("/{group_id}/members/{agent_id}", status_code=204)
async def remove_member(
    group_id: str,
    agent_id: str,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # Verify group belongs to tenant
    grp = await db.execute(
        select(AgentGroup).where(AgentGroup.id == group_id, AgentGroup.tenant_id == user.tenant_id)
    )
    if not grp.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Group not found")

    result = await db.execute(
        select(AgentGroupMember).where(
            AgentGroupMember.group_id == group_id,
            AgentGroupMember.agent_id == agent_id,
        )
    )
    member = result.scalar_one_or_none()
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")
    await db.delete(member)
    await db.commit()


@router.patch("/{group_id}/members/{agent_id}")
async def update_member_role(
    group_id: str,
    agent_id: str,
    body: MemberRoleUpdate,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    grp = await db.execute(
        select(AgentGroup).where(AgentGroup.id == group_id, AgentGroup.tenant_id == user.tenant_id)
    )
    if not grp.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Group not found")

    result = await db.execute(
        select(AgentGroupMember).where(
            AgentGroupMember.group_id == group_id,
            AgentGroupMember.agent_id == agent_id,
        )
    )
    member = result.scalar_one_or_none()
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")

    # Enforce one coordinator per group
    if body.role == "coordinator" and member.role != "coordinator":
        existing_coord = await db.execute(
            select(AgentGroupMember).where(
                AgentGroupMember.group_id == group_id,
                AgentGroupMember.role == "coordinator",
                AgentGroupMember.agent_id != agent_id,
            )
        )
        if existing_coord.scalar_one_or_none():
            raise HTTPException(status_code=409, detail="Group already has a coordinator")

    member.role = body.role
    await db.commit()
    return {"agent_id": agent_id, "role": body.role}


# ── Runs ──────────────────────────────────────────────────────────────────────

@router.post("/{group_id}/run", status_code=status.HTTP_202_ACCEPTED)
async def run_group(
    group_id: str,
    body: GroupRunRequest,
    background_tasks: BackgroundTasks,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # Verify group
    result = await db.execute(
        select(AgentGroup).where(
            AgentGroup.id == group_id,
            AgentGroup.tenant_id == user.tenant_id,
            AgentGroup.is_active == True,
        )
    )
    group = result.scalar_one_or_none()
    if not group:
        raise HTTPException(status_code=404, detail="Group not found")

    # Create run record immediately so the client can poll it
    run_id = str(uuid.uuid4())
    group_run = GroupRun(
        id=run_id,
        tenant_id=user.tenant_id,
        group_id=group_id,
        user_id=user.user_id,
        task=body.task,
        status="running",
    )
    db.add(group_run)
    await db.commit()

    # Enqueue the multi-agent workflow — returns 202 immediately
    background_tasks.add_task(_execute_group_run, run_id, group_id, user, body.task)

    return {"id": run_id, "status": "running", "group_id": group_id}


@router.get("/{group_id}/runs")
async def list_runs(
    group_id: str,
    limit: int = 20,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(GroupRun)
        .where(GroupRun.group_id == group_id, GroupRun.tenant_id == user.tenant_id)
        .order_by(GroupRun.created_at.desc())
        .limit(min(limit, 100))
    )
    return [_serialize_run(r) for r in result.scalars().all()]


@router.get("/{group_id}/runs/{run_id}")
async def get_run(
    group_id: str,
    run_id: str,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(GroupRun).where(
            GroupRun.id == run_id,
            GroupRun.group_id == group_id,
            GroupRun.tenant_id == user.tenant_id,
        )
    )
    run = result.scalar_one_or_none()
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")

    msg_result = await db.execute(
        select(AgentMessage)
        .where(AgentMessage.group_run_id == run_id)
        .order_by(AgentMessage.sequence)
    )
    messages = msg_result.scalars().all()
    return _serialize_run(run, messages)
