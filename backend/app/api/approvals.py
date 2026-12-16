import asyncio
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import service as audit_service
from app.auth.dependencies import UserContext, get_current_user
from app.db.database import get_db
from app.db.models import ApprovalTask, Checkpoint, ExternalAgent
from app.db.models import User
from app.notifications.email import notify_approval_decided_email
from app.notifications.webhook import notify_approval_decided

router = APIRouter(prefix="/approvals", tags=["Approvals"])


class DecideRequest(BaseModel):
    decision: str   # approve | reject | escalate
    comment: str | None = None


@router.get("")
async def list_approvals(
    task_status: str | None = None,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(ApprovalTask).where(ApprovalTask.tenant_id == user.tenant_id)

    # Non-admins only see tasks they can approve based on their roles
    if "admin" not in user.roles:
        stmt = stmt.where(ApprovalTask.approver_role.in_(user.roles))

    if task_status:
        stmt = stmt.where(ApprovalTask.status == task_status)

    stmt = stmt.order_by(ApprovalTask.created_at.desc())
    result = await db.execute(stmt)
    tasks = result.scalars().all()

    return [
        {
            "id": t.id,
            "tenant_id": t.tenant_id,
            "policy_id": t.policy_id,
            "approver_role": t.approver_role,
            "proposed_action": t.proposed_action,
            "evidence": t.evidence,
            "risk_class": t.risk_class,
            "status": t.status,
            "decision": t.decision,
            "decided_by": t.decided_by,
            "comment": t.comment,
            "sla_deadline": t.sla_deadline.isoformat() if t.sla_deadline else None,
            "created_at": t.created_at.isoformat(),
            "decided_at": t.decided_at.isoformat() if t.decided_at else None,
        }
        for t in tasks
    ]


@router.get("/mine")
async def my_requests(
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Tasks submitted by the current user — so they can track their own request status."""
    result = await db.execute(
        select(ApprovalTask)
        .where(
            ApprovalTask.tenant_id == user.tenant_id,
            ApprovalTask.requested_by == user.email,
        )
        .order_by(ApprovalTask.created_at.desc())
    )
    tasks = result.scalars().all()
    return [
        {
            "id": t.id,
            "approver_role": t.approver_role,
            "proposed_action": t.proposed_action,
            "risk_class": t.risk_class,
            "status": t.status,
            "decision": t.decision,
            "decided_by": t.decided_by,
            "comment": t.comment,
            "sla_deadline": t.sla_deadline.isoformat() if t.sla_deadline else None,
            "created_at": t.created_at.isoformat(),
            "decided_at": t.decided_at.isoformat() if t.decided_at else None,
        }
        for t in tasks
    ]


@router.get("/{task_id}")
async def get_approval(
    task_id: str,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(ApprovalTask).where(
            ApprovalTask.id == task_id,
            ApprovalTask.tenant_id == user.tenant_id,
        )
    )
    task = result.scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=404, detail="Approval task not found")
    return task


@router.post("/{task_id}/decide")
async def decide(
    task_id: str,
    body: DecideRequest,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # Normalise to verb form regardless of whether frontend sends past/present tense
    _decision_map = {
        "approve": "approve", "approved": "approve",
        "reject": "reject", "rejected": "reject",
        "escalate": "escalate", "escalated": "escalate",
    }
    decision = _decision_map.get(body.decision.lower())
    if decision is None:
        raise HTTPException(status_code=400, detail="decision must be approve, reject, or escalate")

    result = await db.execute(
        select(ApprovalTask).where(
            ApprovalTask.id == task_id,
            ApprovalTask.tenant_id == user.tenant_id,
        )
    )
    task = result.scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=404, detail="Approval task not found")

    if task.status != "pending":
        raise HTTPException(status_code=409, detail=f"Task already in status '{task.status}'")

    # Role check: only the designated approver role (or admin) may decide
    if "admin" not in user.roles and task.approver_role not in user.roles:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{task.approver_role}' required to decide this task",
        )

    task.status = "decided"
    task.decision = decision
    task.decided_by = user.email
    task.comment = body.comment
    task.decided_at = datetime.now(timezone.utc)

    await audit_service.write_event(
        db,
        tenant_id=user.tenant_id,
        event_type=f"approval_{decision}d",
        user_id=user.user_id,
        payload={
            "task_id": task_id,
            "decision": body.decision,
            "comment": body.comment,
            "proposed_action": task.proposed_action,
        },
    )
    await db.commit()
    from app.api.webhooks import fire_event
    asyncio.ensure_future(fire_event(
        user.tenant_id, "approval_decided",
        {"task_id": task_id, "decision": decision, "decided_by": user.email,
         "proposed_action": str(task.proposed_action)[:200]},
    ))
    await notify_approval_decided(
        task_id=task_id,
        tenant_id=user.tenant_id,
        decision=body.decision,
        decided_by=user.email,
        requested_by=task.requested_by,
        comment=body.comment,
    )
    # Notify linked checkpoint's external agent callback (if any)
    cp_res = await db.execute(
        select(Checkpoint).where(
            Checkpoint.approval_task_id == task_id,
            Checkpoint.tenant_id == user.tenant_id,
        )
    )
    cp = cp_res.scalar_one_or_none()
    if cp and not cp.callback_sent and cp.external_agent_id:
        agent_res = await db.execute(
            select(ExternalAgent).where(ExternalAgent.id == cp.external_agent_id)
        )
        ext_agent = agent_res.scalar_one_or_none()
        if ext_agent:
            from app.api.checkpoint import _send_callback
            cp.decision = "allow" if decision == "approve" else "deny"
            cp.decided_at = datetime.now(timezone.utc)
            if cp.decision == "deny":
                cp.deny_reason = body.comment or "Request rejected"
            sent = await _send_callback(
                ext_agent, cp.id, cp.decision, task_id, body.comment
            )
            cp.callback_sent = sent
            await db.commit()

    # Email the original requester
    requester_res = await db.execute(
        select(User).where(User.email == task.requested_by, User.tenant_id == user.tenant_id)
    )
    requester = requester_res.scalar_one_or_none()
    if requester:
        action_label = task.proposed_action.get("type", "agent action") if isinstance(task.proposed_action, dict) else str(task.proposed_action)
        await notify_approval_decided_email(
            to_email=requester.email,
            task_id=task_id,
            proposed_action=action_label,
            decision=decision,
            decided_by=user.email,
            comment=body.comment,
        )
    return {"task_id": task_id, "decision": body.decision, "status": "decided"}


@router.post("/expire-overdue", status_code=200)
async def expire_overdue_approvals(
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Mark all pending approval tasks past their SLA deadline as 'expired'.
    Can be called manually or by a cron job."""
    if "admin" not in user.roles:
        raise HTTPException(status_code=403, detail="Admin role required")

    now = datetime.now(timezone.utc)
    result = await db.execute(
        select(ApprovalTask).where(
            ApprovalTask.tenant_id == user.tenant_id,
            ApprovalTask.status == "pending",
            ApprovalTask.sla_deadline.isnot(None),
            ApprovalTask.sla_deadline < now,
        )
    )
    expired_tasks = result.scalars().all()
    for task in expired_tasks:
        task.status = "expired"
        task.decided_at = now
        await audit_service.write_event(
            db,
            tenant_id=user.tenant_id,
            event_type="approval_expired",
            user_id=user.user_id,
            payload={"task_id": task.id, "sla_deadline": task.sla_deadline.isoformat()},
        )
    await db.commit()
    return {"expired": len(expired_tasks)}
