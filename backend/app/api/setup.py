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


@router.get("/bridge-config")
async def bridge_config(db: AsyncSession = Depends(get_db)):
    """
    Returns everything needed to run the bridge sidecar on the company's internal network.
    Called by the setup wizard bridge step.
    """
    import secrets as _secrets
    from app.api.bridge_tunnel import _tunnels

    # Check if any bridge is currently connected
    connected = "default" in _tunnels

    # Try to find or create a bridge MCP token
    from app.db.models import MCPToken
    import hashlib
    result = await db.execute(
        select(MCPToken).where(
            MCPToken.tenant_id == "default",
            MCPToken.name == "Bridge Token",
            MCPToken.is_active == True,
        ).limit(1)
    )
    token_row = result.scalar_one_or_none()

    if not token_row:
        # Create a new bridge token
        raw = "at_mcp_" + _secrets.token_hex(24)
        token_hash = hashlib.sha256(raw.encode()).hexdigest()
        token_row = MCPToken(
            tenant_id="default",
            name="Bridge Token",
            token_hash=token_hash,
            token_prefix=raw[:12],
            created_by="setup",
            is_active=True,
            scopes=["bridge"],
        )
        db.add(token_row)
        await db.commit()
        # Return the plaintext token once — only time it's visible
        bridge_token = raw
    else:
        # Token already exists — can't show plaintext again, show prefix only
        bridge_token = None

    # Get AgentTrust backend URL from settings
    from app.config import settings
    at_url = settings.api_base_url or "http://your-agenttrust-server:8000"

    docker_cmd = f"""docker run -d --name agenttrust-bridge \\
  -e AT_URL={at_url} \\
  -e AT_TOKEN={bridge_token or "<your-bridge-token>"} \\
  -e API_URL=http://your-internal-system \\
  -e API_AUTH_TYPE=api_key \\
  -e API_KEY=your-api-key \\
  -e API_KEY_HEADER=X-API-Key \\
  -e API_SPEC_URL=http://your-internal-system/at-manifest.json \\
  -p 7700:7700 \\
  agenttrust/bridge:latest"""

    return {
        "bridge_connected": connected,
        "bridge_token": bridge_token,
        "bridge_token_prefix": token_row.token_prefix,
        "at_url": at_url,
        "docker_command": docker_cmd,
        "manifest_paths": ["/at-manifest.json", "/api/at-manifest.json"],
        "note": bridge_token and "Save this token — it will not be shown again." or
                "Bridge token already issued. Rotate it via MCP Tokens page if needed.",
    }


@router.get("/bridge-status")
async def bridge_status():
    """Real-time bridge connection status — polled by the setup wizard."""
    from app.api.bridge_tunnel import _tunnels
    return {
        "connected": "default" in _tunnels,
        "connected_tenants": list(_tunnels.keys()),
    }


@router.get("/tool-manifest/{industry}")
async def download_tool_manifest(industry: str):
    """
    Download a starter AgentTrust tool manifest for the given industry.
    Companies fill this in and serve it at /at-manifest.json on their system.
    """
    templates = {
        "education": {
            "agenttrust_manifest": "1.0",
            "description": "School Management System — AgentTrust Tool Manifest",
            "tools": [
                {"name": "list_students", "description": "List all students with grade and section", "method": "GET", "path": "/api/students.php", "category": "students", "params": [{"name": "grade", "location": "query", "type": "string", "required": False}]},
                {"name": "get_student", "description": "Get a single student by ID", "method": "GET", "path": "/api/students.php", "category": "students", "params": [{"name": "id", "location": "query", "type": "integer", "required": True}]},
                {"name": "list_fee_defaulters", "description": "List students with unpaid fees", "method": "GET", "path": "/api/fees.php", "category": "fees", "params": [{"name": "paid", "location": "query", "type": "boolean", "required": False}]},
                {"name": "get_attendance", "description": "Get attendance records for a class or student", "method": "GET", "path": "/api/attendance.php", "category": "attendance", "params": [{"name": "student_id", "location": "query", "type": "integer", "required": False}, {"name": "month", "location": "query", "type": "string", "required": False}]},
                {"name": "list_exams", "description": "List upcoming exams and results", "method": "GET", "path": "/api/exams.php", "category": "exams", "params": []},
                {"name": "send_notice", "description": "Send a notice to students or parents", "method": "POST", "path": "/api/notices.php", "category": "communication", "params": [{"name": "recipient_type", "location": "body", "type": "string", "required": True}, {"name": "message", "location": "body", "type": "string", "required": True}]},
            ],
        },
        "healthcare": {
            "agenttrust_manifest": "1.0",
            "description": "Hospital Management System — AgentTrust Tool Manifest",
            "tools": [
                {"name": "search_patients", "description": "Search patients by name or ID", "method": "GET", "path": "/api/patients.php", "category": "patients", "params": [{"name": "query", "location": "query", "type": "string", "required": False}]},
                {"name": "get_appointments", "description": "Get upcoming appointments", "method": "GET", "path": "/api/appointments.php", "category": "appointments", "params": [{"name": "date", "location": "query", "type": "string", "required": False}, {"name": "doctor_id", "location": "query", "type": "integer", "required": False}]},
                {"name": "get_lab_reports", "description": "Get lab test reports for a patient", "method": "GET", "path": "/api/lab.php", "category": "lab", "params": [{"name": "patient_id", "location": "query", "type": "integer", "required": True}]},
                {"name": "get_billing", "description": "Get billing records", "method": "GET", "path": "/api/billing.php", "category": "billing", "params": [{"name": "patient_id", "location": "query", "type": "integer", "required": False}]},
                {"name": "book_appointment", "description": "Book a new appointment", "method": "POST", "path": "/api/appointments.php", "category": "appointments", "params": [{"name": "patient_id", "location": "body", "type": "integer", "required": True}, {"name": "doctor_id", "location": "body", "type": "integer", "required": True}, {"name": "date", "location": "body", "type": "string", "required": True}]},
            ],
        },
        "finance": {
            "agenttrust_manifest": "1.0",
            "description": "Finance System — AgentTrust Tool Manifest",
            "tools": [
                {"name": "list_invoices", "description": "List invoices with status", "method": "GET", "path": "/api/invoices.php", "category": "invoices", "params": [{"name": "status", "location": "query", "type": "string", "required": False}]},
                {"name": "list_payments", "description": "List recent payments", "method": "GET", "path": "/api/payments.php", "category": "payments", "params": [{"name": "from_date", "location": "query", "type": "string", "required": False}]},
                {"name": "get_ledger", "description": "Get ledger entries for an account", "method": "GET", "path": "/api/ledger.php", "category": "accounting", "params": [{"name": "account_id", "location": "query", "type": "string", "required": True}]},
                {"name": "approve_invoice", "description": "Approve an invoice for payment", "method": "POST", "path": "/api/invoices.php", "category": "invoices", "params": [{"name": "invoice_id", "location": "body", "type": "string", "required": True}, {"name": "action", "location": "body", "type": "string", "required": True}]},
            ],
        },
        "retail": {
            "agenttrust_manifest": "1.0",
            "description": "Retail/ERP System — AgentTrust Tool Manifest",
            "tools": [
                {"name": "list_products", "description": "List products with stock levels", "method": "GET", "path": "/api/products.php", "category": "inventory", "params": [{"name": "category", "location": "query", "type": "string", "required": False}]},
                {"name": "get_orders", "description": "Get recent customer orders", "method": "GET", "path": "/api/orders.php", "category": "orders", "params": [{"name": "status", "location": "query", "type": "string", "required": False}]},
                {"name": "get_customers", "description": "Get customer list", "method": "GET", "path": "/api/customers.php", "category": "customers", "params": []},
                {"name": "process_refund", "description": "Process a customer refund", "method": "POST", "path": "/api/refunds.php", "category": "orders", "params": [{"name": "order_id", "location": "body", "type": "string", "required": True}, {"name": "amount", "location": "body", "type": "number", "required": True}]},
            ],
        },
        "general": {
            "agenttrust_manifest": "1.0",
            "description": "My System — AgentTrust Tool Manifest",
            "tools": [
                {"name": "list_records", "description": "List records from the main data source", "method": "GET", "path": "/api/records.php", "category": "data", "params": [{"name": "limit", "location": "query", "type": "integer", "required": False}]},
                {"name": "get_record", "description": "Get a single record by ID", "method": "GET", "path": "/api/records.php", "category": "data", "params": [{"name": "id", "location": "query", "type": "string", "required": True}]},
                {"name": "create_record", "description": "Create a new record", "method": "POST", "path": "/api/records.php", "category": "data", "params": [{"name": "data", "location": "body", "type": "object", "required": True}]},
            ],
        },
    }
    manifest = templates.get(industry, templates["general"])
    from fastapi.responses import JSONResponse
    return JSONResponse(
        content=manifest,
        headers={"Content-Disposition": f"attachment; filename=at-manifest-{industry}.json"},
    )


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

    from app.api.bridge_tunnel import _tunnels
    bridge_connected = bool(_tunnels)

    steps = [
        {"id": "setup",          "label": "Complete initial setup",         "done": tenant.setup_complete if tenant else False, "href": "/setup"},
        {"id": "connect_data",   "label": "Connect your first data source", "done": has_connector,     "href": "/connectors"},
        {"id": "index_data",     "label": "Index documents or records",     "done": has_document,      "href": "/documents"},
        {"id": "policies",       "label": "Review AI policies",             "done": has_policy,        "href": "/policies"},
        {"id": "bridge",         "label": "Connect the bridge",             "done": bridge_connected,  "href": "/setup"},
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
        "bridge_connected": bridge_connected,
    }
