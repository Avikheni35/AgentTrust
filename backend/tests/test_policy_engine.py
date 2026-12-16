"""
Unit tests for the policy engine.

All tests run against an in-memory SQLite database — no external services needed.
"""
import pytest
import pytest_asyncio
from sqlalchemy import insert

from app.auth.dependencies import UserContext
from app.db.models import Policy, Tenant
from app.policies.engine import PolicyDecision, evaluate


def _user(roles=None, department=None, region=None, tenant_id="t1"):
    return UserContext(
        user_id="u1",
        tenant_id=tenant_id,
        email="user@example.com",
        roles=roles or ["support_agent"],
        department=department,
        region=region,
    )


def _policy(db_id, name, decision, conditions, priority=10, approver_role=None, tenant_id="t1"):
    return Policy(
        id=db_id,
        tenant_id=tenant_id,
        name=name,
        decision=decision,
        is_active=True,
        priority=priority,
        rules={"action": "test_action", "conditions": conditions},
        approver_role=approver_role,
    )


# Each test that evaluates policies gets its own tenant so committed rows don't bleed across tests.
def _tid(suffix: str) -> str:
    return f"isolated-{suffix}"


# ── Basic allow / deny ─────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_no_policies_returns_allow(db):
    result = await evaluate(db, "any_action", {}, _user())
    assert result.decision == PolicyDecision.ALLOW
    assert result.policy_id is None


@pytest.mark.asyncio
async def test_matching_deny_policy(db):
    db.add(_policy("p1", "Block high amounts", "deny", [
        {"source": "action_data", "field": "amount", "operator": "greater_than", "value": 10000},
    ]))
    await db.commit()

    result = await evaluate(db, "test_action", {"amount": 50000}, _user())
    assert result.decision == PolicyDecision.DENY
    assert result.policy_name == "Block high amounts"


@pytest.mark.asyncio
async def test_non_matching_condition_falls_through_to_allow(db):
    db.add(_policy("p2", "Block high amounts", "deny", [
        {"source": "action_data", "field": "amount", "operator": "greater_than", "value": 10000},
    ]))
    await db.commit()

    result = await evaluate(db, "test_action", {"amount": 100}, _user())
    assert result.decision == PolicyDecision.ALLOW


@pytest.mark.asyncio
async def test_require_approval_decision(db):
    db.add(_policy("p3", "Needs approval", "require_approval", [
        {"source": "action_data", "field": "risk", "operator": "equals", "value": "high"},
    ], approver_role="finance_controller"))
    await db.commit()

    result = await evaluate(db, "test_action", {"risk": "high"}, _user())
    assert result.decision == PolicyDecision.REQUIRE_APPROVAL
    assert result.approver_role == "finance_controller"


# ── User source conditions ──────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_user_role_in_condition(db):
    db.add(_policy("p4", "Block non-admins", "deny", [
        {"source": "user", "field": "role", "operator": "not_in", "value": ["admin"]},
    ]))
    await db.commit()

    # support_agent should be denied
    result = await evaluate(db, "test_action", {}, _user(roles=["support_agent"]))
    assert result.decision == PolicyDecision.DENY

    # admin should pass through (condition not matched → no deny)
    result2 = await evaluate(db, "test_action", {}, _user(roles=["admin"]))
    assert result2.decision == PolicyDecision.ALLOW


@pytest.mark.asyncio
async def test_user_department_condition(db):
    tid = _tid("dept")
    db.add(_policy("p5", "Finance only", "deny", [
        {"source": "user", "field": "department", "operator": "not_equals", "value": "finance"},
    ], tenant_id=tid))
    await db.commit()

    result = await evaluate(db, "test_action", {}, _user(department="engineering", tenant_id=tid))
    assert result.decision == PolicyDecision.DENY

    result2 = await evaluate(db, "test_action", {}, _user(department="finance", tenant_id=tid))
    assert result2.decision == PolicyDecision.ALLOW


# ── Action mismatch ────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_action_mismatch_skips_policy(db):
    db.add(_policy("p6", "Block specific action", "deny", [], priority=10))
    await db.commit()

    # Policy is for "test_action" — a different action should not match
    result = await evaluate(db, "other_action", {}, _user())
    assert result.decision == PolicyDecision.ALLOW


# ── Priority ordering ─────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_higher_priority_wins(db):
    # Low priority: allow
    db.add(_policy("p7a", "Low prio allow", "allow", [], priority=5))
    # High priority: deny
    db.add(_policy("p7b", "High prio deny", "deny", [], priority=20))
    await db.commit()

    result = await evaluate(db, "test_action", {}, _user())
    # Higher priority (deny) should match first
    assert result.decision == PolicyDecision.DENY
    assert result.policy_name == "High prio deny"


# ── Operator coverage ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("operator,field_value,rule_value,expected_match", [
    ("equals",       "foo",  "foo",  True),
    ("equals",       "foo",  "bar",  False),
    ("not_equals",   "foo",  "bar",  True),
    ("greater_than", 100,    50,     True),
    ("greater_than", 10,     50,     False),
    ("less_than",    5,      50,     True),
    ("in",           "x",    ["x", "y"], True),
    ("in",           "z",    ["x", "y"], False),
    ("not_in",       "z",    ["x", "y"], True),
    ("contains",     "hello world", "hello", True),
    ("contains",     "hello world", "xyz",   False),
])
@pytest.mark.asyncio
async def test_operators(db, operator, field_value, rule_value, expected_match):
    import hashlib, json
    tid = _tid(hashlib.md5(f"{operator}{field_value}{rule_value}".encode()).hexdigest()[:8])
    policy_id = f"op_{operator}_{field_value}_{rule_value}"
    db.add(_policy(policy_id, f"op_{operator}", "deny", [
        {"source": "action_data", "field": "val", "operator": operator, "value": rule_value},
    ], tenant_id=tid))
    await db.commit()

    result = await evaluate(db, "test_action", {"val": field_value}, _user(tenant_id=tid))
    if expected_match:
        assert result.decision == PolicyDecision.DENY
    else:
        assert result.decision == PolicyDecision.ALLOW
