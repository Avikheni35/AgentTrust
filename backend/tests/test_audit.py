"""
Tests for the audit service — hash chain integrity and append-only semantics.
"""
import pytest

from app.audit import service as audit_service
from app.db.models import AuditEvent, Tenant, User


@pytest.mark.asyncio
async def test_first_event_has_genesis_prev_hash(db):
    await audit_service.write_event(
        db,
        tenant_id="t1",
        event_type="test_event",
        user_id="u1",
        payload={"key": "value"},
    )
    result = await db.execute(
        __import__("sqlalchemy", fromlist=["select"]).select(AuditEvent)
        .where(AuditEvent.tenant_id == "t1")
    )
    events = result.scalars().all()
    assert len(events) == 1
    # First event's previous_hash is the genesis sentinel
    assert events[0].previous_hash == "genesis"


@pytest.mark.asyncio
async def test_hash_chain_links_events(db):
    for i in range(3):
        await audit_service.write_event(
            db,
            tenant_id="t2",
            event_type=f"event_{i}",
            user_id="u1",
            payload={"seq": i},
        )

    from sqlalchemy import select as sa_select
    result = await db.execute(
        sa_select(AuditEvent)
        .where(AuditEvent.tenant_id == "t2")
        .order_by(AuditEvent.created_at)
    )
    events = result.scalars().all()
    assert len(events) == 3

    # Each event's previous_hash must equal the prior event's current_hash
    for idx in range(1, len(events)):
        assert events[idx].previous_hash == events[idx - 1].event_hash, (
            f"Hash chain broken between event {idx-1} and {idx}"
        )


@pytest.mark.asyncio
async def test_latency_ms_stored_on_event(db):
    await audit_service.write_event(
        db,
        tenant_id="t_lat",
        event_type="agent_run",
        user_id="u1",
        payload={"agent": "test-agent"},
        latency_ms=342,
    )
    from sqlalchemy import select as sa_select
    result = await db.execute(
        sa_select(AuditEvent).where(AuditEvent.tenant_id == "t_lat")
    )
    event = result.scalar_one()
    assert event.latency_ms == 342


@pytest.mark.asyncio
async def test_latency_ms_optional(db):
    await audit_service.write_event(
        db,
        tenant_id="t_no_lat",
        event_type="query",
        user_id="u1",
        payload={},
    )
    from sqlalchemy import select as sa_select
    result = await db.execute(
        sa_select(AuditEvent).where(AuditEvent.tenant_id == "t_no_lat")
    )
    event = result.scalar_one()
    assert event.latency_ms is None


@pytest.mark.asyncio
async def test_event_payload_stored_correctly(db):
    await audit_service.write_event(
        db,
        tenant_id="t3",
        event_type="policy_deny",
        user_id="u42",
        payload={"question": "What is 2+2?", "policy": "test-policy"},
    )
    from sqlalchemy import select as sa_select
    result = await db.execute(
        sa_select(AuditEvent).where(AuditEvent.tenant_id == "t3")
    )
    event = result.scalar_one()
    assert event.event_type == "policy_deny"
    assert event.user_id == "u42"
    assert event.payload["question"] == "What is 2+2?"
    assert event.payload["policy"] == "test-policy"
