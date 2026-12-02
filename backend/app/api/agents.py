import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from slowapi import Limiter
from slowapi.util import get_remote_address
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.orchestrator import run_agent
from app.audit import service as audit_service
from app.auth.dependencies import UserContext, get_current_user
from app.db.database import get_db
from app.db.models import Agent, AgentRun
from app.policies.engine import PolicyDecision, evaluate as policy_evaluate

router = APIRouter(prefix="/agents", tags=["Agents"])
limiter = Limiter(key_func=get_remote_address)


# ── Schemas ───────────────────────────────────────────────────────────────────

class AgentCreate(BaseModel):
    name: str
    version: str = "1.0"
    owner: str
    purpose: str
    allowed_tools: list[str] = []
    forbidden_actions: list[str] = []
    required_approvals: list[str] = []
    data_scope: list[str] = []
    risk_class: str = "medium"
    max_tokens_per_call: int = 4000


class AgentUpdate(BaseModel):
    name: str | None = None
    version: str | None = None
    owner: str | None = None
    purpose: str | None = None
    allowed_tools: list[str] | None = None
    forbidden_actions: list[str] | None = None
    required_approvals: list[str] | None = None
    data_scope: list[str] | None = None
    risk_class: str | None = None
    max_tokens_per_call: int | None = None
    is_active: bool | None = None


class AgentRunRequest(BaseModel):
    request: str
    planned_action: dict | None = None


class AgentRunResponse(BaseModel):
    run_id: str
    status: str
    answer: str | None = None
    citations: list[dict] = []
    approval_task_id: str | None = None


# ── Routes ────────────────────────────────────────────────────────────────────

@router.get("")
async def list_agents(
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Agent).where(Agent.tenant_id == user.tenant_id, Agent.is_active == True)
    )
    return result.scalars().all()


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_agent(
    body: AgentCreate,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    agent = Agent(
        id=str(uuid.uuid4()),
        tenant_id=user.tenant_id,
        **body.model_dump(),
    )
    db.add(agent)
    await db.commit()
    await db.refresh(agent)
    return agent


@router.get("/{agent_id}")
async def get_agent(
    agent_id: str,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Agent).where(Agent.id == agent_id, Agent.tenant_id == user.tenant_id)
    )
    agent = result.scalar_one_or_none()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    return agent


@router.patch("/{agent_id}")
async def update_agent(
    agent_id: str,
    body: AgentUpdate,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Agent).where(Agent.id == agent_id, Agent.tenant_id == user.tenant_id)
    )
    agent = result.scalar_one_or_none()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    for field, value in body.model_dump(exclude_none=True).items():
        setattr(agent, field, value)
    await db.commit()
    await db.refresh(agent)
    return agent


@router.delete("/{agent_id}", status_code=204)
async def delete_agent(
    agent_id: str,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Agent).where(Agent.id == agent_id, Agent.tenant_id == user.tenant_id)
    )
    agent = result.scalar_one_or_none()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    await db.delete(agent)
    await db.commit()


@router.post("/{agent_id}/run", response_model=AgentRunResponse)
@limiter.limit("20/minute")
async def run(
    request: Request,
    agent_id: str,
    body: AgentRunRequest,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Agent).where(Agent.id == agent_id, Agent.tenant_id == user.tenant_id, Agent.is_active == True)
    )
    agent = result.scalar_one_or_none()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    # Policy check: can this user run this agent?
    policy_result = await policy_evaluate(
        db,
        action="agent_run",
        action_data={
            "type": "agent_run",
            "agent_id": agent.id,
            "agent_name": agent.name,
            "risk_class": agent.risk_class,
            "has_write_tools": any(
                t.startswith(("post_", "put_", "patch_", "delete_"))
                for t in (agent.allowed_tools or [])
            ),
        },
        user=user,
    )
    if policy_result.decision == PolicyDecision.DENY:
        await audit_service.write_event(
            db, tenant_id=user.tenant_id, event_type="agent_run_denied",
            user_id=user.user_id,
            payload={"agent_id": agent_id, "policy": policy_result.policy_name, "reason": policy_result.reason},
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Access denied by policy '{policy_result.policy_name}': {policy_result.reason}",
        )
    if policy_result.decision == PolicyDecision.REQUIRE_APPROVAL:
        await audit_service.write_event(
            db, tenant_id=user.tenant_id, event_type="agent_run_pending_approval",
            user_id=user.user_id,
            payload={"agent_id": agent_id, "policy": policy_result.policy_name},
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Running this agent requires approval from a {policy_result.approver_role}.",
        )

    run_id = str(uuid.uuid4())

    # Persist the run record
    agent_run = AgentRun(
        id=run_id,
        tenant_id=user.tenant_id,
        agent_id=agent_id,
        user_id=user.user_id,
        request=body.request,
        status="running",
    )
    db.add(agent_run)
    await db.commit()

    # Execute the LangGraph agent
    state = await run_agent(
        db=db,
        run_id=run_id,
        agent_id=agent_id,
        user=user,
        request=body.request,
        planned_action=body.planned_action,
    )

    # Update run record (LangGraph returns a dict, not an object)
    agent_run.status = state.get("status", "complete")
    agent_run.answer = state.get("answer")
    agent_run.citations = state.get("citations", [])
    agent_run.completed_at = datetime.now(timezone.utc)
    if state.get("error"):
        agent_run.error = state.get("error")
    await db.commit()

    return AgentRunResponse(
        run_id=run_id,
        status=state.get("status", "complete"),
        answer=state.get("answer") or None,
        citations=state.get("citations", []),
        approval_task_id=state.get("approval_task_id"),
    )


@router.get("/{agent_id}/runs")
async def list_runs(
    agent_id: str,
    limit: int = 20,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(AgentRun)
        .where(AgentRun.agent_id == agent_id, AgentRun.tenant_id == user.tenant_id)
        .order_by(AgentRun.created_at.desc())
        .limit(min(limit, 100))
    )
    runs = result.scalars().all()
    return {"runs": [
        {
            "id": r.id,
            "agent_id": r.agent_id,
            "status": r.status,
            "request": r.request,
            "answer": r.answer,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "completed_at": r.completed_at.isoformat() if r.completed_at else None,
        }
        for r in runs
    ]}


@router.get("/{agent_id}/runs/{run_id}")
async def get_run(
    agent_id: str,
    run_id: str,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(AgentRun).where(
            AgentRun.id == run_id,
            AgentRun.agent_id == agent_id,
            AgentRun.tenant_id == user.tenant_id,
        )
    )
    run = result.scalar_one_or_none()
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    return run
