"""
First-run setup API — called by the web setup wizard on a fresh installation.
Configures the default tenant, seeds industry policies, and marks setup complete.
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.jwt_service import hash_password
from app.db.database import get_db
from app.db.models import Policy, Tenant, User
from app.policies.templates import get_template

router = APIRouter(prefix="/setup", tags=["Setup"])

INDUSTRIES = [
    {"id": "education",  "label": "Education",   "icon": "🎓",
     "description": "Schools, colleges, universities, training institutes"},
    {"id": "healthcare", "label": "Healthcare",  "icon": "🏥",
     "description": "Hospitals, clinics, pharmacies, health management"},
    {"id": "finance",    "label": "Finance",     "icon": "💳",
     "description": "Banks, accounting firms, insurance, fintech"},
    {"id": "retail",     "label": "Retail",      "icon": "🛒",
     "description": "Stores, e-commerce, inventory, supply chain"},
    {"id": "general",    "label": "General",     "icon": "🏢",
     "description": "Any other business or organisation"},
]


@router.get("/status")
async def setup_status(db: AsyncSession = Depends(get_db)):
    """Returns whether the first-run setup has been completed."""
    result = await db.execute(select(Tenant).where(Tenant.id == "default"))
    tenant = result.scalar_one_or_none()
    return {
        "setup_complete": tenant.setup_complete if tenant else False,
        "company_name": tenant.name if tenant else None,
        "industry": tenant.industry if tenant else None,
    }


@router.get("/industries")
async def list_industries():
    """List available industry options for setup wizard."""
    return INDUSTRIES


class SetupRequest(BaseModel):
    company_name: str
    industry: str           # education | healthcare | finance | retail | general
    company_size: str       # small | medium | large
    timezone: str = "UTC"
    admin_email: str
    admin_password: str
    llm_provider: str = "openai"   # openai | anthropic | azure_openai | ollama
    openai_api_key: str | None = None
    anthropic_api_key: str | None = None
    ollama_base_url: str | None = None
    apply_policy_templates: bool = True


@router.post("/complete")
async def complete_setup(body: SetupRequest, db: AsyncSession = Depends(get_db)):
    """
    Complete first-run setup:
    1. Update tenant with company details and industry
    2. Create/update admin user
    3. Seed industry policy templates
    4. Mark setup as complete
    """
    # Validate industry
    valid_industries = {i["id"] for i in INDUSTRIES}
    if body.industry not in valid_industries:
        raise HTTPException(status_code=400, detail=f"Invalid industry. Choose from: {', '.join(valid_industries)}")

    if body.company_size not in ("small", "medium", "large"):
        raise HTTPException(status_code=400, detail="company_size must be small, medium, or large")

    # Update default tenant
    result = await db.execute(select(Tenant).where(Tenant.id == "default"))
    tenant = result.scalar_one_or_none()
    if not tenant:
        raise HTTPException(status_code=500, detail="Default tenant not found — ensure the backend started correctly")

    tenant.name = body.company_name
    tenant.industry = body.industry
    tenant.company_size = body.company_size
    tenant.timezone = body.timezone
    tenant.setup_complete = True

    # Create or update admin user
    user_result = await db.execute(
        select(User).where(User.email == body.admin_email, User.tenant_id == "default")
    )
    admin = user_result.scalar_one_or_none()
    if admin:
        admin.password_hash = hash_password(body.admin_password)
        admin.roles = ["admin"]
    else:
        db.add(User(
            tenant_id="default",
            email=body.admin_email,
            password_hash=hash_password(body.admin_password),
            roles=["admin"],
            department="IT",
            region="global",
        ))

    # Seed industry policy templates
    if body.apply_policy_templates:
        # Remove any default placeholder policies first
        existing = await db.execute(
            select(Policy).where(Policy.tenant_id == "default", Policy.created_by == "__setup__")
        )
        for p in existing.scalars().all():
            await db.delete(p)

        for tpl in get_template(body.industry):
            db.add(Policy(
                tenant_id="default",
                name=tpl["name"],
                description=tpl["description"],
                rules=tpl["rules"],
                decision=tpl["decision"],
                approver_role=tpl.get("approver_role"),
                priority=tpl.get("priority", 50),
                is_active=True,
                created_by="__setup__",
            ))

    await db.commit()

    # Write LLM provider config hints to response (actual .env update is manual or via restart)
    env_hints = {}
    if body.openai_api_key:
        env_hints["OPENAI_API_KEY"] = body.openai_api_key
    if body.anthropic_api_key:
        env_hints["ANTHROPIC_API_KEY"] = body.anthropic_api_key
    if body.ollama_base_url:
        env_hints["OLLAMA_BASE_URL"] = body.ollama_base_url
    if body.llm_provider != "openai":
        env_hints["LLM_PROVIDER"] = body.llm_provider

    return {
        "status": "ok",
        "company_name": body.company_name,
        "industry": body.industry,
        "policies_created": len(get_template(body.industry)) if body.apply_policy_templates else 0,
        "env_hints": env_hints,
        "next_step": "Login with your admin credentials and connect your first data source",
    }


@router.get("/checklist")
async def onboarding_checklist(db: AsyncSession = Depends(get_db)):
    """
    Returns the onboarding checklist status so the dashboard can show progress.
    No auth required — called on dashboard load to show completion state.
    """
    from app.db.models import Connector, Document, ExternalAgent

    tenant_result = await db.execute(select(Tenant).where(Tenant.id == "default"))
    tenant = tenant_result.scalar_one_or_none()

    has_connector = bool((await db.execute(
        select(Connector).where(Connector.tenant_id == "default").limit(1)
    )).scalar_one_or_none())

    has_document = bool((await db.execute(
        select(Document).where(Document.tenant_id == "default").limit(1)
    )).scalar_one_or_none())

    has_policy = bool((await db.execute(
        select(Policy).where(Policy.tenant_id == "default", Policy.is_active == True).limit(1)
    )).scalar_one_or_none())

    has_external_agent = bool((await db.execute(
        select(ExternalAgent).where(ExternalAgent.tenant_id == "default").limit(1)
    )).scalar_one_or_none())

    user_count_result = await db.execute(
        select(User).where(User.tenant_id == "default")
    )
    user_count = len(user_count_result.scalars().all())

    steps = [
        {"id": "setup",          "label": "Complete initial setup",         "done": tenant.setup_complete if tenant else False, "href": "/setup"},
        {"id": "connect_data",   "label": "Connect your first data source", "done": has_connector,     "href": "/connectors"},
        {"id": "index_data",     "label": "Index documents or records",     "done": has_document,      "href": "/documents"},
        {"id": "policies",       "label": "Review AI policies",             "done": has_policy,        "href": "/policies"},
        {"id": "invite_team",    "label": "Invite your team",               "done": user_count > 1,    "href": "/access-control"},
        {"id": "external_agent", "label": "Connect an external AI agent",   "done": has_external_agent,"href": "/external-agents"},
    ]

    completed = sum(1 for s in steps if s["done"])
    return {
        "steps": steps,
        "completed": completed,
        "total": len(steps),
        "percent": int(completed / len(steps) * 100),
        "industry": tenant.industry if tenant else None,
        "company_name": tenant.name if tenant else "AgentTrust",
    }
