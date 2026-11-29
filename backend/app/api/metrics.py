"""
Tenant-scoped metrics aggregated from audit events, approvals, and documents.
Used by the dashboard page to show usage trends and system health.
Also exposes a Prometheus text-format scrape endpoint at /metrics/prometheus.
"""
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import Response
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import UserContext, get_current_user
from app.config import settings
from app.db.database import get_db
from app.db.models import ApprovalTask, AuditEvent, Document, Tenant

router = APIRouter(prefix="/metrics", tags=["Metrics"])


async def _fetch_raw_metrics(tid: str, db: AsyncSession) -> dict:
    """Compute all dashboard metrics for a single tenant."""
    now = datetime.now(timezone.utc)
    since_24h = now - timedelta(hours=24)
    since_7d = now - timedelta(days=7)

    q_count = await db.execute(
        select(func.count()).where(
            AuditEvent.tenant_id == tid,
            AuditEvent.event_type == "query",
            AuditEvent.created_at >= since_24h,
        )
    )
    queries_today: int = q_count.scalar() or 0

    d_count = await db.execute(
        select(func.count()).where(
            AuditEvent.tenant_id == tid,
            AuditEvent.event_type == "query_denied",
            AuditEvent.created_at >= since_24h,
        )
    )
    denied_today: int = d_count.scalar() or 0

    pa_count = await db.execute(
        select(func.count()).where(
            AuditEvent.tenant_id == tid,
            AuditEvent.event_type == "query_pending_approval",
            AuditEvent.created_at >= since_24h,
        )
    )
    approval_required_today: int = pa_count.scalar() or 0

    avg_lat = await db.execute(
        text(
            "SELECT AVG((payload->>'latency_ms')::int) "
            "FROM audit_events "
            "WHERE tenant_id = :tid AND event_type = 'query' "
            "AND created_at >= :since"
        ).bindparams(tid=tid, since=since_24h)
    )
    avg_latency_ms: int = int(avg_lat.scalar() or 0)

    pend = await db.execute(
        select(func.count()).where(
            ApprovalTask.tenant_id == tid,
            ApprovalTask.status == "pending",
        )
    )
    approvals_pending: int = pend.scalar() or 0

    doc_count = await db.execute(
        select(func.count()).where(Document.tenant_id == tid)
    )
    indexed_documents: int = doc_count.scalar() or 0

    rows = await db.execute(
        text(
            "SELECT date_trunc('hour', created_at) AS hour, COUNT(*) AS cnt "
            "FROM audit_events "
            "WHERE tenant_id = :tid AND event_type = 'query' "
            "AND created_at >= :since "
            "GROUP BY hour ORDER BY hour"
        ).bindparams(tid=tid, since=since_24h)
    )
    db_hours: dict[str, int] = {r.hour.strftime("%H:00"): int(r.cnt) for r in rows}
    queries_by_hour = []
    for h in range(24):
        slot_time = (since_24h + timedelta(hours=h + 1)).strftime("%H:00")
        queries_by_hour.append({"hour": slot_time, "count": db_hours.get(slot_time, 0)})

    rows7 = await db.execute(
        text(
            "SELECT date_trunc('day', created_at) AS day, COUNT(*) AS cnt "
            "FROM audit_events "
            "WHERE tenant_id = :tid AND event_type = 'query' "
            "AND created_at >= :since "
            "GROUP BY day ORDER BY day"
        ).bindparams(tid=tid, since=since_7d)
    )
    db_days: dict[str, int] = {r.day.strftime("%a"): int(r.cnt) for r in rows7}
    queries_by_day = []
    for d in range(7):
        slot = since_7d + timedelta(days=d + 1)
        label = slot.strftime("%a")
        queries_by_day.append({"day": label, "count": db_days.get(label, 0)})

    total_decisions = queries_today + denied_today + approval_required_today
    if total_decisions > 0:
        policy_breakdown = {
            "allow": round(queries_today / total_decisions * 100),
            "deny": round(denied_today / total_decisions * 100),
            "require_approval": round(approval_required_today / total_decisions * 100),
        }
    else:
        policy_breakdown = {"allow": 100, "deny": 0, "require_approval": 0}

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


@router.get("")
async def get_metrics(
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await _fetch_raw_metrics(user.tenant_id, db)


@router.get("/prometheus", include_in_schema=False)
async def prometheus_metrics(
    authorization: str = Header(default=""),
    db: AsyncSession = Depends(get_db),
):
    """
    Prometheus text-format scrape endpoint.
    Requires: Authorization: Bearer <PROMETHEUS_SCRAPE_TOKEN>
    Set PROMETHEUS_SCRAPE_TOKEN in .env to enable.

    Example Prometheus config:
      scrape_configs:
        - job_name: agenttrust
          bearer_token: <token>
          static_configs:
            - targets: ['api.agenttrust.io']
          metrics_path: /api/metrics/prometheus
    """
    if not settings.prometheus_scrape_token:
        raise HTTPException(status_code=404)
    if authorization != f"Bearer {settings.prometheus_scrape_token}":
        raise HTTPException(status_code=403, detail="Invalid scrape token")

    result = await db.execute(select(Tenant).where(Tenant.is_active == True))
    tenants = result.scalars().all()

    lines: list[str] = [
        "# HELP agenttrust_queries_total Queries in the last 24 hours",
        "# TYPE agenttrust_queries_total gauge",
        "# HELP agenttrust_denied_total Denied queries in the last 24 hours",
        "# TYPE agenttrust_denied_total gauge",
        "# HELP agenttrust_approvals_pending Currently pending approval tasks",
        "# TYPE agenttrust_approvals_pending gauge",
        "# HELP agenttrust_indexed_documents Total indexed documents",
        "# TYPE agenttrust_indexed_documents gauge",
        "# HELP agenttrust_avg_latency_ms Average query latency (ms) over last 24h",
        "# TYPE agenttrust_avg_latency_ms gauge",
    ]

    for t in tenants:
        m = await _fetch_raw_metrics(t.id, db)
        slug = t.slug
        lines += [
            f'agenttrust_queries_total{{tenant="{slug}"}} {m["queries_today"]}',
            f'agenttrust_denied_total{{tenant="{slug}"}} {m["denied_today"]}',
            f'agenttrust_approvals_pending{{tenant="{slug}"}} {m["approvals_pending"]}',
            f'agenttrust_indexed_documents{{tenant="{slug}"}} {m["indexed_documents"]}',
            f'agenttrust_avg_latency_ms{{tenant="{slug}"}} {m["avg_latency_ms"]}',
        ]

    return Response("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")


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
