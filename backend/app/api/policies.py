import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Any

from app.auth.dependencies import UserContext, get_current_user
from app.db.database import get_db
from app.db.models import Policy
from app.policies.engine import PolicyDecision, evaluate as policy_evaluate, simulate_policy

router = APIRouter(prefix="/policies", tags=["Policies"])

POLICY_ADMIN_ROLES = {"admin"}


def _require_admin(user: UserContext):
    if not any(r in POLICY_ADMIN_ROLES for r in user.roles):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required.")


# ── Schemas ───────────────────────────────────────────────────────────────────

class ConditionIn(BaseModel):
    source: str = "action_data"
    field: str
    operator: str
    value: Any


class PolicyRulesIn(BaseModel):
    action: str = ""
    conditions: list[ConditionIn] = []


class PolicyCreate(BaseModel):
    name: str
    description: str | None = None
    rules: PolicyRulesIn
    decision: str
    approver_role: str | None = None
    priority: int = 10


class PolicyUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    rules: PolicyRulesIn | None = None
    decision: str | None = None
    approver_role: str | None = None
    priority: int | None = None
    is_active: bool | None = None


# ── Routes ────────────────────────────────────────────────────────────────────

@router.get("")
async def list_policies(
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _require_admin(user)
    result = await db.execute(
        select(Policy)
        .where(Policy.tenant_id == user.tenant_id)
        .order_by(Policy.priority.desc(), Policy.created_at)
    )
    return [_serialize(p) for p in result.scalars().all()]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_policy(
    body: PolicyCreate,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _require_admin(user)
    policy = Policy(
        id=str(uuid.uuid4()),
        tenant_id=user.tenant_id,
        name=body.name,
        description=body.description,
        rules=body.rules.model_dump(),
        decision=body.decision,
        approver_role=body.approver_role,
        priority=body.priority,
        is_active=False,
        created_by=user.email,
    )
    db.add(policy)
    await db.commit()
    await db.refresh(policy)
    return _serialize(policy)


@router.patch("/{policy_id}")
async def update_policy(
    policy_id: str,
    body: PolicyUpdate,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _require_admin(user)
    result = await db.execute(
        select(Policy).where(Policy.id == policy_id, Policy.tenant_id == user.tenant_id)
    )
    policy = result.scalar_one_or_none()
    if not policy:
        raise HTTPException(status_code=404, detail="Policy not found")

    if body.name is not None:
        policy.name = body.name
    if body.description is not None:
        policy.description = body.description
    if body.rules is not None:
        policy.rules = body.rules.model_dump()
        policy.version = (policy.version or 1) + 1
    if body.decision is not None:
        policy.decision = body.decision
    if body.approver_role is not None:
        policy.approver_role = body.approver_role
    if body.priority is not None:
        policy.priority = body.priority
    if body.is_active is not None:
        policy.is_active = body.is_active

    await db.commit()
    await db.refresh(policy)
    return _serialize(policy)


@router.delete("/{policy_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_policy(
    policy_id: str,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _require_admin(user)
    result = await db.execute(
        select(Policy).where(Policy.id == policy_id, Policy.tenant_id == user.tenant_id)
    )
    policy = result.scalar_one_or_none()
    if not policy:
        raise HTTPException(status_code=404, detail="Policy not found")
    await db.delete(policy)
    await db.commit()


class EvaluateRequest(BaseModel):
    action: str
    action_data: dict[str, Any] = {}
    # Optional: bridge passes the real caller's role so policies evaluate against them
    user_override: dict[str, Any] | None = None


@router.post("/evaluate")
async def evaluate_policy(
    body: EvaluateRequest,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Evaluate policies for an action on behalf of an arbitrary caller identity.
    Called by the bridge before executing a tool on behalf of a user.
    The bridge authenticates with its own service token; user_override carries
    the real caller's role/department so conditions evaluate against them.
    """
    caller = user
    if body.user_override:
        # Build an effective UserContext for the actual end-user
        from copy import copy
        caller = copy(user)
        if "role" in body.user_override:
            caller.roles = [body.user_override["role"]]
        if "department" in body.user_override:
            caller.department = body.user_override["department"]
        if "region" in body.user_override:
            caller.region = body.user_override["region"]

    result = await policy_evaluate(db, action=body.action, action_data=body.action_data, user=caller)
    if result is None:
        return {"decision": "allow", "policy_name": None, "reason": "No matching policy — default allow"}
    return {
        "decision": result.decision.value,
        "policy_name": result.policy_name,
        "reason": result.reason,
        "approver_role": result.approver_role,
    }


class SimulateRequest(BaseModel):
    action: str
    action_data: dict[str, Any] = {}
    user_roles: list[str] = []
    user_department: str | None = None
    user_region: str | None = None


@router.post("/{policy_id}/simulate")
async def simulate_policy_route(
    policy_id: str,
    body: SimulateRequest,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Dry-run a policy against sample inputs without activating it or writing audit events."""
    _require_admin(user)
    result = await db.execute(
        select(Policy).where(Policy.id == policy_id, Policy.tenant_id == user.tenant_id)
    )
    policy = result.scalar_one_or_none()
    if not policy:
        raise HTTPException(status_code=404, detail="Policy not found")
    return simulate_policy(policy, body.action, body.action_data, body.user_roles, body.user_department, body.user_region)


def _serialize(p: Policy) -> dict:
    return {
        "id": p.id,
        "name": p.name,
        "description": p.description,
        "rules": p.rules,
        "decision": p.decision,
        "approver_role": p.approver_role,
        "priority": p.priority,
        "is_active": p.is_active,
        "version": p.version,
        "created_by": p.created_by,
        "created_at": p.created_at,
    }
