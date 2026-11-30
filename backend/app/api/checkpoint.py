"""
Checkpoint API — pre-action policy gate for external AI agents.

Flow:
  1. External agent POSTs to /checkpoint with the action it's about to take
  2. AgentTrust evaluates the action against tenant policies
  3. ALLOW  → returns {decision: "allow"} immediately
     DENY   → returns {decision: "deny", reason: "..."}
     PENDING→ creates an ApprovalTask, returns {decision: "pending", task_id, poll_url}
  4. When a human decides the approval, AgentTrust POSTs to the agent's callback_url
  5. The external agent can also poll GET /checkpoint/{id} at any time
"""
import hashlib
import hmac
import json
from datetime import datetime, timezone

import httpx
import structlog
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import service as audit_service
from app.auth.dependencies import UserContext, get_current_user
from app.db.database import get_db
from app.db.models import ApprovalTask, Checkpoint, ExternalAgent
from app.policies.engine import PolicyDecision, evaluate

log = structlog.get_logger()

router = APIRouter(prefix="/checkpoint", tags=["Checkpoint"])


class CheckpointRequest(BaseModel):
    agent_id: str                   # ExternalAgent.id
    action: str                     # e.g. "approve_invoice"
    action_data: dict = {}          # e.g. {"amount": 50000, "vendor": "ACME"}
    # User context from the external agent's side
    user_email: str | None = None
    user_role: str | None = None
    user_department: str | None = None


def _build_user_context_from_checkpoint(
    base_user: UserContext,
    req: CheckpointRequest,
) -> UserContext:
    """Overlay external agent's user context onto the AT token's context."""
    from dataclasses import replace
    roles = [req.user_role] if req.user_role else base_user.roles
    return UserContext(
        user_id=base_user.user_id,
        email=req.user_email or base_user.email,
        roles=roles,
        tenant_id=base_user.tenant_id,
        department=req.user_department or base_user.department,
        region=base_user.region,
    )


async def _send_callback(
    agent: ExternalAgent,
    checkpoint_id: str,
    decision: str,
    task_id: str | None,
    comment: str | None,
) -> bool:
    """POST the approval decision to the external agent's callback_url. Returns True on success."""
    if not agent.callback_url:
        return False

    payload = {
        "checkpoint_id": checkpoint_id,
        "decision": decision,
        "task_id": task_id,
        "comment": comment,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    body = json.dumps(payload, sort_keys=True)

    headers = {"Content-Type": "application/json"}
    if agent.callback_secret:
        sig = hmac.new(
            agent.callback_secret.encode(), body.encode(), hashlib.sha256
        ).hexdigest()
        headers["X-AgentTrust-Signature"] = f"sha256={sig}"

    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(agent.callback_url, content=body, headers=headers)
            if resp.status_code >= 400:
                log.warning(
                    "checkpoint_callback_non_2xx",
                    status=resp.status_code,
                    agent_id=agent.id,
                )
                return False
        return True
    except Exception as exc:
        log.warning("checkpoint_callback_failed", agent_id=agent.id, error=str(exc))
        return False


@router.post("")
async def submit_checkpoint(
    body: CheckpointRequest,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Submit an action for policy evaluation.
    Returns immediately for ALLOW/DENY; returns a task_id for PENDING (require_approval).
    """
    # Verify the external agent belongs to this tenant
    agent_result = await db.execute(
        select(ExternalAgent).where(
            ExternalAgent.id == body.agent_id,
            ExternalAgent.tenant_id == user.tenant_id,
            ExternalAgent.is_active == True,
        )
    )
    agent = agent_result.scalar_one_or_none()
    if not agent:
        raise HTTPException(status_code=404, detail="External agent not found or inactive")

    # Overlay user context from external agent onto the AT auth context
    eval_user = _build_user_context_from_checkpoint(user, body)

    # Run policy evaluation (same engine used by the internal orchestrator)
    policy_result = await evaluate(db, body.action, body.action_data, eval_user)

    now = datetime.now(timezone.utc)

    # Create checkpoint record
    cp = Checkpoint(
        tenant_id=user.tenant_id,
        external_agent_id=body.agent_id,
        action=body.action,
        action_data=body.action_data,
        user_email=body.user_email,
        user_role=body.user_role,
        user_department=body.user_department,
        policy_id=policy_result.policy_id,
        policy_name=policy_result.policy_name,
        approver_role=policy_result.approver_role,
    )

    if policy_result.decision == PolicyDecision.ALLOW:
        cp.decision = "allow"
        cp.decided_at = now
        db.add(cp)
        await db.commit()
        await db.refresh(cp)

        await audit_service.write_event(
            db,
            tenant_id=user.tenant_id,
            event_type="checkpoint_allowed",
            payload={
                "checkpoint_id": cp.id,
                "agent_id": body.agent_id,
                "action": body.action,
                "policy": policy_result.policy_name,
            },
        )
        return {"checkpoint_id": cp.id, "decision": "allow"}

    if policy_result.decision == PolicyDecision.DENY:
        cp.decision = "deny"
        cp.deny_reason = policy_result.reason
        cp.decided_at = now
        db.add(cp)
        await db.commit()
        await db.refresh(cp)

        await audit_service.write_event(
            db,
            tenant_id=user.tenant_id,
            event_type="checkpoint_denied",
            payload={
                "checkpoint_id": cp.id,
                "agent_id": body.agent_id,
                "action": body.action,
                "reason": policy_result.reason,
            },
        )
        return {
            "checkpoint_id": cp.id,
            "decision": "deny",
            "reason": policy_result.reason,
        }

    # REQUIRE_APPROVAL — create an ApprovalTask linked to this checkpoint
    task = ApprovalTask(
        tenant_id=user.tenant_id,
        policy_id=policy_result.policy_id,
        approver_role=policy_result.approver_role or "admin",
        proposed_action={"type": body.action, **body.action_data},
        evidence=[],
        risk_class=agent.risk_class,
        requested_by=body.user_email or user.email,
    )
    db.add(task)
    await db.flush()  # get task.id before linking

    cp.decision = "pending"
    cp.approval_task_id = task.id
    db.add(cp)
    await db.commit()
    await db.refresh(cp)

    await audit_service.write_event(
        db,
        tenant_id=user.tenant_id,
        event_type="checkpoint_pending",
        payload={
            "checkpoint_id": cp.id,
            "task_id": task.id,
            "agent_id": body.agent_id,
            "action": body.action,
        },
    )

    # Notify via existing approval webhook
    from app.notifications.webhook import notify_approval_required
    await notify_approval_required(
        task_id=task.id,
        tenant_id=user.tenant_id,
        approver_role=task.approver_role,
        proposed_action=task.proposed_action,
        requested_by=task.requested_by,
    )

    return {
        "checkpoint_id": cp.id,
        "decision": "pending",
        "task_id": task.id,
        "poll_url": f"/v1/checkpoint/{cp.id}",
        "message": f"Approval required from role '{task.approver_role}'",
    }


@router.get("/{checkpoint_id}")
async def get_checkpoint(
    checkpoint_id: str,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Poll for checkpoint decision. External agents use this while waiting for approval."""
    result = await db.execute(
        select(Checkpoint).where(
            Checkpoint.id == checkpoint_id,
            Checkpoint.tenant_id == user.tenant_id,
        )
    )
    cp = result.scalar_one_or_none()
    if not cp:
        raise HTTPException(status_code=404, detail="Checkpoint not found")

    # If pending, check whether the linked ApprovalTask has been decided
    if cp.decision == "pending" and cp.approval_task_id:
        task_result = await db.execute(
            select(ApprovalTask).where(ApprovalTask.id == cp.approval_task_id)
        )
        task = task_result.scalar_one_or_none()
        if task and task.status == "decided":
            cp.decision = "allow" if task.decision == "approve" else "deny"
            cp.decided_at = task.decided_at
            if cp.decision == "deny":
                cp.deny_reason = task.comment or "Request rejected by approver"
            await db.commit()

            # Send callback to external agent if not yet sent
            if not cp.callback_sent and cp.external_agent_id:
                agent_res = await db.execute(
                    select(ExternalAgent).where(ExternalAgent.id == cp.external_agent_id)
                )
                agent = agent_res.scalar_one_or_none()
                if agent:
                    sent = await _send_callback(
                        agent, cp.id, cp.decision, task.id, task.comment
                    )
                    cp.callback_sent = sent
                    await db.commit()

    return {
        "checkpoint_id": cp.id,
        "action": cp.action,
        "decision": cp.decision,
        "deny_reason": cp.deny_reason,
        "task_id": cp.approval_task_id,
        "created_at": cp.created_at.isoformat() if cp.created_at else None,
        "decided_at": cp.decided_at.isoformat() if cp.decided_at else None,
    }


@router.get("")
async def list_checkpoints(
    agent_id: str | None = None,
    decision: str | None = None,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List checkpoints for the tenant, optionally filtered by agent or decision."""
    stmt = (
        select(Checkpoint)
        .where(Checkpoint.tenant_id == user.tenant_id)
        .order_by(Checkpoint.created_at.desc())
        .limit(200)
    )
    if agent_id:
        stmt = stmt.where(Checkpoint.external_agent_id == agent_id)
    if decision:
        stmt = stmt.where(Checkpoint.decision == decision)

    result = await db.execute(stmt)
    checkpoints = result.scalars().all()
    return [
        {
            "checkpoint_id": cp.id,
            "external_agent_id": cp.external_agent_id,
            "action": cp.action,
            "decision": cp.decision,
            "task_id": cp.approval_task_id,
            "user_email": cp.user_email,
            "created_at": cp.created_at.isoformat() if cp.created_at else None,
            "decided_at": cp.decided_at.isoformat() if cp.decided_at else None,
        }
        for cp in checkpoints
    ]
