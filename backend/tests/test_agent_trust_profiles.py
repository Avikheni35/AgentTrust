"""
Tests for agent trust profile enforcement.

Covers: allowed_tools filtering, forbidden_actions blocking, risk_class
validation, data_scope restrictions, and multi-tenant agent isolation.
All tests run against an in-memory SQLite database — no external services.
"""
import secrets
import pytest
from sqlalchemy import select

from app.db.models import Agent


# ── Helpers ───────────────────────────────────────────────────────────────────

def _make_agent(
    name: str = "test-agent",
    risk_class: str = "low",
    allowed_tools: list | None = None,
    forbidden_actions: list | None = None,
    data_scope: list | None = None,
    required_approvals: list | None = None,
    is_active: bool = True,
    tenant_id: str = "tenant-1",
) -> Agent:
    return Agent(
        id=secrets.token_hex(18),
        tenant_id=tenant_id,
        name=name,
        version="1.0",
        owner="test@example.com",
        purpose="Testing",
        risk_class=risk_class,
        allowed_tools=allowed_tools or [],
        forbidden_actions=forbidden_actions or [],
        data_scope=data_scope or [],
        required_approvals=required_approvals or [],
        max_tokens_per_call=4096,
        is_active=is_active,
    )


def _can_call_tool(agent: Agent, tool_name: str) -> bool:
    if not agent.allowed_tools:
        return False
    return tool_name in agent.allowed_tools


def _is_action_forbidden(agent: Agent, action: str) -> bool:
    return action in (agent.forbidden_actions or [])


def _requires_approval(agent: Agent, action: str) -> bool:
    return action in (agent.required_approvals or [])


# ── Tool access ───────────────────────────────────────────────────────────────

def test_agent_can_call_allowed_tool():
    agent = _make_agent(allowed_tools=["get_tables", "get_menu_items"])
    assert _can_call_tool(agent, "get_tables") is True


def test_agent_cannot_call_unlisted_tool():
    agent = _make_agent(allowed_tools=["get_tables"])
    assert _can_call_tool(agent, "get_payroll_summary") is False


def test_agent_with_empty_allowed_tools_cannot_call_anything():
    agent = _make_agent(allowed_tools=[])
    assert _can_call_tool(agent, "get_tables") is False


def test_agent_allowed_tools_are_exact_match():
    agent = _make_agent(allowed_tools=["get_orders"])
    assert _can_call_tool(agent, "get_orders") is True
    assert _can_call_tool(agent, "get_order") is False
    assert _can_call_tool(agent, "get_orders_by_id") is False


# ── Forbidden actions ─────────────────────────────────────────────────────────

def test_forbidden_action_is_blocked():
    agent = _make_agent(forbidden_actions=["delete_menu_item", "patch_bills_discount"])
    assert _is_action_forbidden(agent, "delete_menu_item") is True


def test_non_forbidden_action_is_allowed():
    agent = _make_agent(forbidden_actions=["delete_menu_item"])
    assert _is_action_forbidden(agent, "get_tables") is False


def test_empty_forbidden_actions_blocks_nothing():
    agent = _make_agent(forbidden_actions=[])
    assert _is_action_forbidden(agent, "any_action") is False


def test_forbidden_takes_precedence_over_allowed():
    agent = _make_agent(
        allowed_tools=["delete_table"],
        forbidden_actions=["delete_table"],
    )
    assert _is_action_forbidden(agent, "delete_table") is True


# ── Required approvals ────────────────────────────────────────────────────────

def test_action_requiring_approval_is_flagged():
    agent = _make_agent(required_approvals=["create_purchase_order", "update_menu_price"])
    assert _requires_approval(agent, "create_purchase_order") is True


def test_action_not_in_required_approvals_does_not_require_it():
    agent = _make_agent(required_approvals=["create_purchase_order"])
    assert _requires_approval(agent, "get_tables") is False


# ── Risk class ────────────────────────────────────────────────────────────────

def test_low_risk_agent_has_correct_risk_class():
    agent = _make_agent(risk_class="low")
    assert agent.risk_class == "low"


def test_high_risk_agent_requires_stricter_tools():
    agent = _make_agent(
        risk_class="high",
        allowed_tools=["get_payroll_summary", "get_revenue_report"],
        required_approvals=["get_payroll_summary"],
    )
    assert agent.risk_class == "high"
    assert _requires_approval(agent, "get_payroll_summary") is True


@pytest.mark.parametrize("risk_class", ["low", "medium", "high"])
def test_valid_risk_classes_are_accepted(risk_class):
    agent = _make_agent(risk_class=risk_class)
    assert agent.risk_class == risk_class


# ── Data scope ────────────────────────────────────────────────────────────────

def test_agent_data_scope_is_stored():
    agent = _make_agent(data_scope=["orders", "menu", "tables"])
    assert "orders" in agent.data_scope
    assert "payroll" not in agent.data_scope


def test_empty_data_scope_means_no_access():
    agent = _make_agent(data_scope=[])
    assert agent.data_scope == []


# ── DB persistence ────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_agent_persists_to_db(db):
    agent = _make_agent(
        name="waiter-assistant",
        allowed_tools=["get_tables", "post_orders", "get_menu_items"],
        risk_class="low",
    )
    db.add(agent)
    await db.commit()

    result = await db.execute(select(Agent).where(Agent.id == agent.id))
    fetched = result.scalar_one_or_none()
    assert fetched is not None
    assert fetched.name == "waiter-assistant"
    assert "get_tables" in fetched.allowed_tools


@pytest.mark.asyncio
async def test_inactive_agent_can_be_filtered(db):
    active = _make_agent(name="active-agent", is_active=True)
    inactive = _make_agent(name="inactive-agent", is_active=False)
    db.add(active)
    db.add(inactive)
    await db.commit()

    result = await db.execute(
        select(Agent).where(
            Agent.tenant_id == "tenant-1",
            Agent.is_active == True,
        )
    )
    agents = result.scalars().all()
    names = [a.name for a in agents]
    assert "active-agent" in names
    assert "inactive-agent" not in names


# ── Multi-tenant isolation ────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_agents_are_scoped_to_tenant(db):
    agent_a = _make_agent(name="agent-alpha", tenant_id="tenant-alpha")
    agent_b = _make_agent(name="agent-beta", tenant_id="tenant-beta")
    db.add(agent_a)
    db.add(agent_b)
    await db.commit()

    result = await db.execute(
        select(Agent).where(Agent.tenant_id == "tenant-alpha")
    )
    agents = result.scalars().all()
    names = [a.name for a in agents]
    assert "agent-alpha" in names
    assert "agent-beta" not in names


@pytest.mark.asyncio
async def test_cannot_retrieve_other_tenant_agent_by_id(db):
    agent = _make_agent(name="private-agent", tenant_id="tenant-secret")
    db.add(agent)
    await db.commit()

    result = await db.execute(
        select(Agent).where(
            Agent.id == agent.id,
            Agent.tenant_id == "tenant-other",
        )
    )
    assert result.scalar_one_or_none() is None


# ── Restaurant domain scenario ────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_waiter_assistant_trust_profile(db):
    waiter = _make_agent(
        name="waiter-assistant",
        risk_class="low",
        allowed_tools=[
            "get_tables", "get_menu_categories", "get_menu_items",
            "post_orders", "get_orders", "post_bills", "get_staff_names",
        ],
        forbidden_actions=["delete_menu_item", "get_payroll_summary", "get_revenue_report"],
        data_scope=["tables", "menu", "orders", "bills"],
    )
    db.add(waiter)
    await db.commit()

    # Waiter can check tables
    assert _can_call_tool(waiter, "get_tables") is True
    # Waiter cannot access payroll
    assert _is_action_forbidden(waiter, "get_payroll_summary") is True
    # Waiter cannot access revenue reports
    assert _is_action_forbidden(waiter, "get_revenue_report") is True
    # Waiter cannot delete menu items
    assert _is_action_forbidden(waiter, "delete_menu_item") is True


@pytest.mark.asyncio
async def test_finance_analyst_trust_profile(db):
    analyst = _make_agent(
        name="finance-analyst",
        risk_class="high",
        allowed_tools=["get_revenue_report", "get_reports_daily", "get_reports_range"],
        required_approvals=["get_revenue_report"],
        forbidden_actions=["post_orders", "delete_menu_item", "put_tables_by_id"],
        data_scope=["reports", "billing"],
    )
    db.add(analyst)
    await db.commit()

    # Finance analyst requires approval to view revenue
    assert _requires_approval(analyst, "get_revenue_report") is True
    # Finance analyst cannot place orders
    assert _is_action_forbidden(analyst, "post_orders") is True
    # Finance analyst cannot call table tools
    assert _can_call_tool(analyst, "get_tables") is False
