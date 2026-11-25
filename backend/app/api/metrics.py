"""
Tenant-scoped metrics aggregated from audit events, approvals, and documents.
Used by the dashboard page to show usage trends and system health.
"""
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import UserContext, get_current_user
from app.db.database import get_db
from app.db.models import ApprovalTask, AuditEvent, Document

router = APIRouter(prefix="/metrics", tags=["Metrics"])


@router.get("")
async def get_metrics(
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    tid = user.tenant_id
    now = datetime.now(timezone.utc)
    since_24h = now - timedelta(hours=24)
    since_7d = now - timedelta(days=7)

    # ── Queries today ─────────────────────────────────────────────────────────
    q_count = await db.execute(
        select(func.count()).where(
            AuditEvent.tenant_id == tid,
            AuditEvent.event_type == "query",
            AuditEvent.created_at >= since_24h,
        )
    )
    queries_today: int = q_count.scalar() or 0

    # ── Denied today ──────────────────────────────────────────────────────────
    d_count = await db.execute(
        select(func.count()).where(
            AuditEvent.tenant_id == tid,
            AuditEvent.event_type == "query_denied",
            AuditEvent.created_at >= since_24h,
        )
    )
    denied_today: int = d_count.scalar() or 0

    # ── Approval-required today ───────────────────────────────────────────────
    pa_count = await db.execute(
        select(func.count()).where(
            AuditEvent.tenant_id == tid,
            AuditEvent.event_type == "query_pending_approval",
            AuditEvent.created_at >= since_24h,
        )
    )
    approval_required_today: int = pa_count.scalar() or 0

    # ── Average latency today (from query event payload) ─────────────────────
    # payload stores {"latency_ms": <int>, ...}; cast to int for average
    avg_lat = await db.execute(
        text(
            "SELECT AVG((payload->>'latency_ms')::int) "
            "FROM audit_events "
            "WHERE tenant_id = :tid AND event_type = 'query' "
            "AND created_at >= :since"
        ).bindparams(tid=tid, since=since_24h)
    )
    avg_latency_ms: int = int(avg_lat.scalar() or 0)

    # ── Pending approvals ─────────────────────────────────────────────────────
    pend = await db.execute(
        select(func.count()).where(
            ApprovalTask.tenant_id == tid,
            ApprovalTask.status == "pending",
        )
    )
    approvals_pending: int = pend.scalar() or 0

    # ── Indexed documents ─────────────────────────────────────────────────────
    doc_count = await db.execute(
        select(func.count()).where(Document.tenant_id == tid)
    )
    indexed_documents: int = doc_count.scalar() or 0

    # ── Queries by hour (last 24 h, one row per hour) ─────────────────────────
    # Build a 24-slot array; fill with DB counts where available
    rows = await db.execute(
        text(
            "SELECT date_trunc('hour', created_at) AS hour, COUNT(*) AS cnt "
            "FROM audit_events "
            "WHERE tenant_id = :tid AND event_type = 'query' "
            "AND created_at >= :since "
            "GROUP BY hour ORDER BY hour"
        ).bindparams(tid=tid, since=since_24h)
    )
    db_hours: dict[str, int] = {
        r.hour.strftime("%H:00"): int(r.cnt) for r in rows
    }
    queries_by_hour = []
    for h in range(24):
        slot_time = (since_24h + timedelta(hours=h + 1)).strftime("%H:00")
        queries_by_hour.append({"hour": slot_time, "count": db_hours.get(slot_time, 0)})

    # ── 7-day query volume (one row per day) ──────────────────────────────────
    rows7 = await db.execute(
        text(
            "SELECT date_trunc('day', created_at) AS day, COUNT(*) AS cnt "
            "FROM audit_events "
            "WHERE tenant_id = :tid AND event_type = 'query' "
            "AND created_at >= :since "
            "GROUP BY day ORDER BY day"
        ).bindparams(tid=tid, since=since_7d)
    )
    db_days: dict[str, int] = {
        r.day.strftime("%a"): int(r.cnt) for r in rows7
    }
    queries_by_day = []
    for d in range(7):
        slot = (since_7d + timedelta(days=d + 1))
        label = slot.strftime("%a")
        queries_by_day.append({"day": label, "count": db_days.get(label, 0)})

    # ── Policy breakdown (allow vs deny vs require_approval, last 24h) ────────
    total_decisions = queries_today + denied_today + approval_required_today
    if total_decisions > 0:
        policy_breakdown = {
            "allow": round(queries_today / total_decisions * 100),
            "deny": round(denied_today / total_decisions * 100),
            "require_approval": round(approval_required_today / total_decisions * 100),
        }
    else:
        policy_breakdown = {"allow": 100, "deny": 0, "require_approval": 0}

    # ── Recent activity (last 10 events) ─────────────────────────────────────
    recent_rows = await db.execute(
        select(AuditEvent)
        .where(AuditEvent.tenant_id == tid)
        .order_by(AuditEvent.created_at.desc())
        .limit(10)
    )
    recent_events = [
        {
            "event_type": e.event_type,
            "user_id": e.user_id,
            "payload_summary": _summarise(e.event_type, e.payload),
            "created_at": e.created_at.isoformat(),
        }
        for e in recent_rows.scalars().all()
    ]

    return {
        "queries_today": queries_today,
        "denied_today": denied_today,
        "approval_required_today": approval_required_today,
        "avg_latency_ms": avg_latency_ms,
        "approvals_pending": approvals_pending,
        "indexed_documents": indexed_documents,
        "queries_by_hour": queries_by_hour,
        "queries_by_day": queries_by_day,
        "policy_breakdown": policy_breakdown,
        "recent_events": recent_events,
    }


def _summarise(event_type: str, payload: dict) -> str:
    q = payload.get("question", "")
    if q:
        return str(q)[:80]
    policy = payload.get("policy", "")
    if event_type == "query_denied" and policy:
        return f"Blocked by policy: {policy}"
    if event_type == "query_pending_approval":
        tid = payload.get("approval_task_id", "")
        return f"Approval requested (task {tid[:8]}…)" if tid else "Approval requested"
    if event_type.startswith("approval_"):
        return f"Task {str(payload.get('task_id', ''))[:8]}… — {payload.get('decision', '')}"
    return event_type.replace("_", " ")
