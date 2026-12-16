"""
Integration-style policy tests using real restaurant domain scenarios.

Tests the policy engine end-to-end against the actual rules deployed on
the restaurant RMS integration: payroll access control, purchase order
thresholds, revenue access, menu governance, and table reassignment.
All tests run against an in-memory SQLite database — no external services.
"""
import pytest

from app.auth.dependencies import UserContext
from app.db.models import Policy
from app.policies.engine import PolicyDecision, evaluate


# ── Helpers ───────────────────────────────────────────────────────────────────

def _user(roles=None, department=None, tenant_id="rms-tenant"):
    return UserContext(
        user_id="staff-001",
        tenant_id=tenant_id,
        email="staff@restaurant.com",
        roles=roles or ["support_agent"],
        department=department,
        region=None,
    )


def _policy(pid, name, decision, action, conditions, priority=10, approver_role=None):
    return Policy(
        id=pid,
        tenant_id="rms-tenant",
        name=name,
        decision=decision,
        is_active=True,
        priority=priority,
        rules={"action": action, "conditions": conditions},
        approver_role=approver_role,
    )


# ── Scenario 1: Payroll access outside business hours ─────────────────────────

@pytest.mark.asyncio
async def test_payroll_blocked_outside_business_hours(db):
    db.add(_policy(
        "pol-payroll-1", "Block payroll access outside business hours",
        "deny", "get_payroll_summary",
        [{"source": "action_data", "field": "hour", "operator": "greater_than", "value": 20}],
        priority=95,
    ))
    await db.commit()

    result = await evaluate(db, "get_payroll_summary", {"hour": 22}, _user())
    assert result.decision == PolicyDecision.DENY
    assert "payroll" in result.policy_name.lower()


@pytest.mark.asyncio
async def test_payroll_allowed_during_business_hours(db):
    db.add(_policy(
        "pol-payroll-2", "Block payroll access outside business hours",
        "deny", "get_payroll_summary",
        [{"source": "action_data", "field": "hour", "operator": "greater_than", "value": 20}],
        priority=95,
    ))
    await db.commit()

    result = await evaluate(db, "get_payroll_summary", {"hour": 14}, _user())
    assert result.decision == PolicyDecision.ALLOW


@pytest.mark.asyncio
async def test_payroll_blocked_for_non_manager_role(db):
    db.add(_policy(
        "pol-payroll-3", "Payroll restricted to managers",
        "deny", "get_payroll_summary",
        [{"source": "user", "field": "role", "operator": "not_in", "value": ["admin", "manager"]}],
        priority=90,
    ))
    await db.commit()

    result = await evaluate(db, "get_payroll_summary", {}, _user(roles=["waiter"]))
    assert result.decision == PolicyDecision.DENY

    result2 = await evaluate(db, "get_payroll_summary", {}, _user(roles=["manager"]))
    assert result2.decision == PolicyDecision.ALLOW


# ── Scenario 2: Purchase order approval threshold ─────────────────────────────

@pytest.mark.asyncio
async def test_large_purchase_order_requires_approval(db):
    db.add(_policy(
        "pol-po-1", "Purchase order above Rs 25000 requires approval",
        "require_approval", "create_purchase_order",
        [{"source": "action_data", "field": "amount", "operator": "greater_than", "value": 25000}],
        priority=90,
        approver_role="admin",
    ))
    await db.commit()

    result = await evaluate(db, "create_purchase_order", {"amount": 30000}, _user())
    assert result.decision == PolicyDecision.REQUIRE_APPROVAL
    assert result.approver_role == "admin"


@pytest.mark.asyncio
async def test_small_purchase_order_is_allowed(db):
    db.add(_policy(
        "pol-po-2", "Purchase order above Rs 25000 requires approval",
        "require_approval", "create_purchase_order",
        [{"source": "action_data", "field": "amount", "operator": "greater_than", "value": 25000}],
        priority=90,
        approver_role="admin",
    ))
    await db.commit()

    result = await evaluate(db, "create_purchase_order", {"amount": 10000}, _user())
    assert result.decision == PolicyDecision.ALLOW


@pytest.mark.asyncio
async def test_purchase_order_at_exact_threshold_is_allowed(db):
    db.add(_policy(
        "pol-po-3", "Purchase order above Rs 25000 requires approval",
        "require_approval", "create_purchase_order",
        [{"source": "action_data", "field": "amount", "operator": "greater_than", "value": 25000}],
        priority=90,
        approver_role="admin",
    ))
    await db.commit()

    # Exactly 25000 — not "greater than" so must be ALLOW
    result = await evaluate(db, "create_purchase_order", {"amount": 25000}, _user())
    assert result.decision == PolicyDecision.ALLOW


# ── Scenario 3: Revenue reports restricted to owner ───────────────────────────

@pytest.mark.asyncio
async def test_revenue_report_blocked_for_non_owner(db):
    db.add(_policy(
        "pol-rev-1", "Revenue reports restricted to owner only",
        "deny", "get_revenue_report",
        [{"source": "user", "field": "role", "operator": "not_in", "value": ["owner", "admin"]}],
        priority=85,
    ))
    await db.commit()

    result = await evaluate(db, "get_revenue_report", {}, _user(roles=["waiter"]))
    assert result.decision == PolicyDecision.DENY

    result2 = await evaluate(db, "get_revenue_report", {}, _user(roles=["manager"]))
    assert result2.decision == PolicyDecision.DENY


@pytest.mark.asyncio
async def test_revenue_report_allowed_for_owner(db):
    db.add(_policy(
        "pol-rev-2", "Revenue reports restricted to owner only",
        "deny", "get_revenue_report",
        [{"source": "user", "field": "role", "operator": "not_in", "value": ["owner", "admin"]}],
        priority=85,
    ))
    await db.commit()

    result = await evaluate(db, "get_revenue_report", {}, _user(roles=["owner"]))
    assert result.decision == PolicyDecision.ALLOW


# ── Scenario 4: Menu price change governance ──────────────────────────────────

@pytest.mark.asyncio
async def test_menu_price_change_requires_approval(db):
    db.add(_policy(
        "pol-menu-1", "Menu price change requires manager approval",
        "require_approval", "update_menu_price",
        [],  # applies to all update_menu_price calls unconditionally
        priority=80,
        approver_role="admin",
    ))
    await db.commit()

    result = await evaluate(db, "update_menu_price", {"item_id": "item-5", "new_price": 350}, _user())
    assert result.decision == PolicyDecision.REQUIRE_APPROVAL
    assert result.approver_role == "admin"


@pytest.mark.asyncio
async def test_read_only_menu_action_not_affected_by_price_policy(db):
    db.add(_policy(
        "pol-menu-2", "Menu price change requires manager approval",
        "require_approval", "update_menu_price",
        [],
        priority=80,
        approver_role="admin",
    ))
    await db.commit()

    # get_menu_items is a different action — policy must not interfere
    result = await evaluate(db, "get_menu_items", {}, _user())
    assert result.decision == PolicyDecision.ALLOW


# ── Scenario 5: Table reassignment during peak hours ─────────────────────────

@pytest.mark.asyncio
async def test_table_reassignment_blocked_during_lunch_rush(db):
    db.add(_policy(
        "pol-table-1", "Block table reassignment during peak service hours",
        "deny", "reassign_table",
        [
            {"source": "action_data", "field": "hour", "operator": "greater_than", "value": 11},
            {"source": "action_data", "field": "hour", "operator": "less_than", "value": 15},
        ],
        priority=75,
    ))
    await db.commit()

    # 13:00 — lunch rush
    result = await evaluate(db, "reassign_table", {"hour": 13}, _user())
    assert result.decision == PolicyDecision.DENY


@pytest.mark.asyncio
async def test_table_reassignment_allowed_outside_peak_hours(db):
    db.add(_policy(
        "pol-table-2", "Block table reassignment during peak service hours",
        "deny", "reassign_table",
        [
            {"source": "action_data", "field": "hour", "operator": "greater_than", "value": 11},
            {"source": "action_data", "field": "hour", "operator": "less_than", "value": 15},
        ],
        priority=75,
    ))
    await db.commit()

    # 10:00 — before lunch, should be allowed
    result = await evaluate(db, "reassign_table", {"hour": 10}, _user())
    assert result.decision == PolicyDecision.ALLOW


# ── Cross-policy priority resolution ─────────────────────────────────────────

@pytest.mark.asyncio
async def test_higher_priority_policy_wins_over_lower(db):
    # Low priority: approve purchase orders
    db.add(_policy(
        "pol-cross-1", "Default approve purchase orders",
        "require_approval", "create_purchase_order",
        [],
        priority=10,
        approver_role="manager",
    ))
    # High priority: deny all purchase orders from certain department
    db.add(_policy(
        "pol-cross-2", "Block purchase orders from unauthorized department",
        "deny", "create_purchase_order",
        [{"source": "user", "field": "department", "operator": "equals", "value": "kitchen"}],
        priority=99,
    ))
    await db.commit()

    # Kitchen staff — high priority deny fires first
    result = await evaluate(
        db, "create_purchase_order", {"amount": 5000},
        _user(department="kitchen")
    )
    assert result.decision == PolicyDecision.DENY
    assert result.policy_name == "Block purchase orders from unauthorized department"


@pytest.mark.asyncio
async def test_unrelated_action_skips_all_policies(db):
    db.add(_policy(
        "pol-cross-3", "Block payroll", "deny", "get_payroll_summary", [], priority=95
    ))
    db.add(_policy(
        "pol-cross-4", "Block revenue", "deny", "get_revenue_report", [], priority=85
    ))
    await db.commit()

    # get_tables is not targeted by any policy — must ALLOW
    result = await evaluate(db, "get_tables", {}, _user())
    assert result.decision == PolicyDecision.ALLOW
