import csv
import io
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import service as audit_service
from app.audit.service import get_receipt, verify_chain
from app.auth.dependencies import UserContext, get_current_user
from app.db.database import get_db
from app.db.models import AuditEvent

router = APIRouter(prefix="/audit", tags=["Audit"])


@router.get("/receipts")
async def list_receipts(
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    event_type: str | None = Query(None),
    workflow: str | None = Query(None),
    agent_id: str | None = Query(None),
    limit: int = Query(50, le=200),
    offset: int = Query(0),
):
    stmt = (
        select(AuditEvent)
        .where(AuditEvent.tenant_id == user.tenant_id)
        .order_by(AuditEvent.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    if event_type:
        stmt = stmt.where(AuditEvent.event_type == event_type)
    if workflow:
        stmt = stmt.where(AuditEvent.workflow == workflow)
    if agent_id:
        stmt = stmt.where(AuditEvent.agent_id == agent_id)

    result = await db.execute(stmt)
    return result.scalars().all()


@router.get("/receipts/{run_id}")
async def get_run_receipt(
    run_id: str,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await get_receipt(db, run_id=run_id, tenant_id=user.tenant_id)


class BatchAuditEvent(BaseModel):
    event_type: str
    payload: dict = {}
    timestamp: str = ""


class BatchAuditRequest(BaseModel):
    events: list[BatchAuditEvent]


@router.post("/batch")
async def receive_batch(
    body: BatchAuditRequest,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Bridge ships audit events here asynchronously (non-blocking path)."""
    for event in body.events:
        await audit_service.write_event(
            db,
            tenant_id=user.tenant_id,
            event_type=f"bridge.{event.event_type}",
            user_id=user.user_id,
            payload=event.payload,
        )
    return {"received": len(body.events)}


@router.get("/verify")
async def verify(
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    valid = await verify_chain(db, tenant_id=user.tenant_id)
    return {"tenant_id": user.tenant_id, "chain_valid": valid}


@router.get("/export")
async def export_audit(
    format: Literal["csv"] = Query("csv"),
    start: datetime | None = Query(None),
    end: datetime | None = Query(None),
    event_type: str | None = Query(None),
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Export audit events as CSV with chain integrity column."""
    stmt = (
        select(AuditEvent)
        .where(AuditEvent.tenant_id == user.tenant_id)
        .order_by(AuditEvent.created_at)
    )
    if start:
        stmt = stmt.where(AuditEvent.created_at >= start)
    if end:
        stmt = stmt.where(AuditEvent.created_at <= end)
    if event_type:
        stmt = stmt.where(AuditEvent.event_type == event_type)

    result = await db.execute(stmt)
    events = result.scalars().all()

    # Verify chain integrity once for the whole export
    chain_valid = await verify_chain(db, tenant_id=user.tenant_id, limit=len(events) + 1)

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "id", "event_type", "user_id", "agent_id", "run_id",
        "workflow", "latency_ms", "created_at", "event_hash", "chain_integrity",
    ])
    for ev in events:
        writer.writerow([
            ev.id,
            ev.event_type,
            ev.user_id or "",
            ev.agent_id or "",
            ev.run_id or "",
            ev.workflow or "",
            ev.latency_ms if ev.latency_ms is not None else "",
            ev.created_at.isoformat() if ev.created_at else "",
            ev.event_hash or "",
            "VALID" if chain_valid else "TAMPERED",
        ])

    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=audit-export.csv"},
    )
