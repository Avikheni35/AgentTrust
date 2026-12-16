import asyncio
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AuditEvent

# Per-tenant locks prevent concurrent writes from forking the hash chain.
# This serializes writes within a single process; for multi-process deployments
# a Redis-based distributed lock should replace this.
_chain_locks: dict[str, asyncio.Lock] = {}


def _get_chain_lock(tenant_id: str) -> asyncio.Lock:
    if tenant_id not in _chain_locks:
        _chain_locks[tenant_id] = asyncio.Lock()
    return _chain_locks[tenant_id]


async def write_event(
    db: AsyncSession,
    *,
    tenant_id: str,
    event_type: str,
    payload: dict,
    run_id: str | None = None,
    user_id: str | None = None,
    agent_id: str | None = None,
    workflow: str | None = None,
    latency_ms: int | None = None,
) -> AuditEvent:
    async with _get_chain_lock(tenant_id):
        return await _write_event_locked(
            db, tenant_id=tenant_id, event_type=event_type, payload=payload,
            run_id=run_id, user_id=user_id, agent_id=agent_id, workflow=workflow,
            latency_ms=latency_ms,
        )


async def _write_event_locked(
    db: AsyncSession,
    *,
    tenant_id: str,
    event_type: str,
    payload: dict,
    run_id: str | None = None,
    user_id: str | None = None,
    agent_id: str | None = None,
    workflow: str | None = None,
    latency_ms: int | None = None,
) -> AuditEvent:
    # Get the hash of the most recent event for this tenant (hash chain)
    result = await db.execute(
        select(AuditEvent.event_hash)
        .where(AuditEvent.tenant_id == tenant_id)
        .order_by(AuditEvent.created_at.desc())
        .limit(1)
    )
    previous_hash = result.scalar_one_or_none() or "genesis"

    event = AuditEvent(
        tenant_id=tenant_id,
        run_id=run_id,
        user_id=user_id,
        agent_id=agent_id,
        event_type=event_type,
        workflow=workflow,
        payload=payload,
        latency_ms=latency_ms,
        previous_hash=previous_hash,
        created_at=datetime.now(timezone.utc),
    )
    event.event_hash = event.compute_hash()

    db.add(event)
    await db.commit()
    return event



async def get_receipt(db: AsyncSession, run_id: str, tenant_id: str) -> list[AuditEvent]:
    result = await db.execute(
        select(AuditEvent)
        .where(AuditEvent.run_id == run_id, AuditEvent.tenant_id == tenant_id)
        .order_by(AuditEvent.created_at)
    )
    return result.scalars().all()


async def verify_chain(db: AsyncSession, tenant_id: str, limit: int = 100) -> bool:
    result = await db.execute(
        select(AuditEvent)
        .where(AuditEvent.tenant_id == tenant_id)
        .order_by(AuditEvent.created_at)
        .limit(limit)
    )
    events = result.scalars().all()

    for event in events:
        expected = event.compute_hash()
        if event.event_hash != expected:
            return False
    return True
