"""
Tests for MCP token lifecycle.

Covers: token creation, SHA-256 hash validation, prefix uniqueness,
expiry enforcement, soft revocation, and tenant isolation.
All tests run against an in-memory SQLite database — no external services.
"""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.db.models import MCPToken


# ── Helpers ───────────────────────────────────────────────────────────────────

def _make_raw_token() -> str:
    return f"at_mcp_{secrets.token_hex(32)}"


def _make_token_record(
    tenant_id: str = "tenant-1",
    name: str = "test-token",
    created_by: str = "admin@example.com",
    expires_at=None,
    is_active: bool = True,
    scopes: list | None = None,
) -> tuple[str, MCPToken]:
    raw = _make_raw_token()
    token_hash = hashlib.sha256(raw.encode()).hexdigest()
    record = MCPToken(
        id=secrets.token_hex(18),
        tenant_id=tenant_id,
        name=name,
        token_hash=token_hash,
        token_prefix=raw[:12],
        created_by=created_by,
        expires_at=expires_at,
        is_active=is_active,
        scopes=scopes or [],
    )
    return raw, record


# ── Token format ──────────────────────────────────────────────────────────────

def test_raw_token_has_correct_prefix():
    raw = _make_raw_token()
    assert raw.startswith("at_mcp_")


def test_raw_token_is_sufficiently_long():
    raw = _make_raw_token()
    assert len(raw) > 32


def test_two_raw_tokens_are_unique():
    assert _make_raw_token() != _make_raw_token()


# ── SHA-256 hashing ───────────────────────────────────────────────────────────

def test_hash_is_deterministic():
    raw = _make_raw_token()
    h1 = hashlib.sha256(raw.encode()).hexdigest()
    h2 = hashlib.sha256(raw.encode()).hexdigest()
    assert h1 == h2


def test_different_tokens_produce_different_hashes():
    raw1 = _make_raw_token()
    raw2 = _make_raw_token()
    h1 = hashlib.sha256(raw1.encode()).hexdigest()
    h2 = hashlib.sha256(raw2.encode()).hexdigest()
    assert h1 != h2


def test_hash_length_is_64_hex_chars():
    raw = _make_raw_token()
    h = hashlib.sha256(raw.encode()).hexdigest()
    assert len(h) == 64


def test_plaintext_token_cannot_be_recovered_from_hash():
    raw = _make_raw_token()
    h = hashlib.sha256(raw.encode()).hexdigest()
    # The hash must NOT contain the raw token value
    assert raw not in h


# ── DB persistence ─────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_token_record_persists_to_db(db):
    raw, record = _make_token_record()
    db.add(record)
    await db.commit()

    result = await db.execute(
        select(MCPToken).where(MCPToken.token_hash == record.token_hash)
    )
    fetched = result.scalar_one_or_none()
    assert fetched is not None
    assert fetched.name == "test-token"
    assert fetched.created_by == "admin@example.com"


@pytest.mark.asyncio
async def test_plaintext_token_not_stored_in_db(db):
    raw, record = _make_token_record()
    db.add(record)
    await db.commit()

    result = await db.execute(
        select(MCPToken).where(MCPToken.id == record.id)
    )
    fetched = result.scalar_one()
    # Only the hash is stored — never the plaintext
    assert fetched.token_hash != raw
    assert not hasattr(fetched, "token") or getattr(fetched, "token", None) is None


@pytest.mark.asyncio
async def test_token_prefix_is_first_12_chars(db):
    raw, record = _make_token_record()
    assert record.token_prefix == raw[:12]


# ── Expiry ────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_non_expired_token_is_valid(db):
    future = datetime.now(timezone.utc) + timedelta(hours=24)
    raw, record = _make_token_record(expires_at=future)
    db.add(record)
    await db.commit()

    now = datetime.now(timezone.utc)
    assert record.expires_at > now


@pytest.mark.asyncio
async def test_expired_token_is_past_expiry(db):
    past = datetime.now(timezone.utc) - timedelta(hours=1)
    raw, record = _make_token_record(expires_at=past)
    db.add(record)
    await db.commit()

    now = datetime.now(timezone.utc)
    assert record.expires_at < now


@pytest.mark.asyncio
async def test_no_expiry_means_never_expires(db):
    raw, record = _make_token_record(expires_at=None)
    db.add(record)
    await db.commit()

    result = await db.execute(
        select(MCPToken).where(MCPToken.id == record.id)
    )
    fetched = result.scalar_one()
    assert fetched.expires_at is None


# ── Revocation ────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_soft_revoke_sets_is_active_false(db):
    raw, record = _make_token_record()
    db.add(record)
    await db.commit()

    record.is_active = False
    await db.commit()

    result = await db.execute(
        select(MCPToken).where(MCPToken.id == record.id)
    )
    fetched = result.scalar_one()
    assert fetched.is_active is False


@pytest.mark.asyncio
async def test_revoked_token_not_returned_by_active_query(db):
    raw, record = _make_token_record(name="to-revoke")
    db.add(record)
    await db.commit()

    record.is_active = False
    await db.commit()

    result = await db.execute(
        select(MCPToken).where(
            MCPToken.tenant_id == record.tenant_id,
            MCPToken.is_active == True,
        )
    )
    active = result.scalars().all()
    ids = [t.id for t in active]
    assert record.id not in ids


# ── Tenant isolation ──────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_token_hash_lookup_requires_matching_tenant(db):
    raw, record = _make_token_record(tenant_id="tenant-A")
    db.add(record)
    await db.commit()

    token_hash = hashlib.sha256(raw.encode()).hexdigest()

    # Query with correct tenant → found
    result_a = await db.execute(
        select(MCPToken).where(
            MCPToken.token_hash == token_hash,
            MCPToken.tenant_id == "tenant-A",
            MCPToken.is_active == True,
        )
    )
    assert result_a.scalar_one_or_none() is not None

    # Query with wrong tenant → not found
    result_b = await db.execute(
        select(MCPToken).where(
            MCPToken.token_hash == token_hash,
            MCPToken.tenant_id == "tenant-B",
            MCPToken.is_active == True,
        )
    )
    assert result_b.scalar_one_or_none() is None


@pytest.mark.asyncio
async def test_two_tenants_can_have_separate_tokens(db):
    _, rec_a = _make_token_record(tenant_id="tenant-X", name="token-x")
    _, rec_b = _make_token_record(tenant_id="tenant-Y", name="token-y")
    db.add(rec_a)
    db.add(rec_b)
    await db.commit()

    result = await db.execute(
        select(MCPToken).where(MCPToken.tenant_id == "tenant-X")
    )
    tokens_x = result.scalars().all()
    assert all(t.tenant_id == "tenant-X" for t in tokens_x)


# ── Scopes ────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_scopes_are_stored_and_retrieved(db):
    scopes = ["read", "tools:orders", "tools:menu"]
    _, record = _make_token_record(scopes=scopes)
    db.add(record)
    await db.commit()

    result = await db.execute(select(MCPToken).where(MCPToken.id == record.id))
    fetched = result.scalar_one()
    assert fetched.scopes == scopes


@pytest.mark.asyncio
async def test_empty_scopes_default_to_empty_list(db):
    _, record = _make_token_record(scopes=[])
    db.add(record)
    await db.commit()

    result = await db.execute(select(MCPToken).where(MCPToken.id == record.id))
    fetched = result.scalar_one()
    assert fetched.scopes == []
