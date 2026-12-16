import hashlib
import uuid
from datetime import datetime, timezone

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    JSON, Boolean, DateTime, Enum, Float, ForeignKey,
    Integer, String, Text, UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.config import settings
from app.db.crypto import EncryptedJSON
from app.db.database import Base


def utcnow():
    return datetime.now(timezone.utc)


def new_uuid():
    return str(uuid.uuid4())


# ── Tenant ────────────────────────────────────────────────────────────────────

class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    slug: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Per-tenant JWT signing key — auto-generated on creation, stored encrypted at rest
    jwt_secret: Mapped[str | None] = mapped_column(Text, nullable=True)
    # HMAC secret shared with bridge to sign tunnel messages — prevents rogue tool calls if cloud is compromised
    tunnel_hmac_secret: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Policy bundle — persisted so changes survive backend restarts
    policy_bundle: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Industry and setup state
    industry: Mapped[str | None] = mapped_column(String(100), nullable=True)  # education|healthcare|finance|retail|general
    setup_complete: Mapped[bool] = mapped_column(Boolean, default=False)
    company_size: Mapped[str | None] = mapped_column(String(50), nullable=True)  # small|medium|large
    timezone: Mapped[str | None] = mapped_column(String(100), nullable=True, default="UTC")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    users: Mapped[list["User"]] = relationship(back_populates="tenant")
    agents: Mapped[list["Agent"]] = relationship(back_populates="tenant")
    documents: Mapped[list["Document"]] = relationship(back_populates="tenant")
    policies: Mapped[list["Policy"]] = relationship(back_populates="tenant")


# ── User ──────────────────────────────────────────────────────────────────────

class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id"), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=True)
    roles: Mapped[list] = mapped_column(JSON, default=list)
    department: Mapped[str] = mapped_column(String(100), nullable=True)
    region: Mapped[str] = mapped_column(String(50), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    __table_args__ = (UniqueConstraint("tenant_id", "email"),)

    tenant: Mapped["Tenant"] = relationship(back_populates="users")


# ── Agent ─────────────────────────────────────────────────────────────────────

class Agent(Base):
    __tablename__ = "agents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    version: Mapped[str] = mapped_column(String(50), nullable=False, default="1.0")
    owner: Mapped[str] = mapped_column(String(255), nullable=False)
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    allowed_tools: Mapped[list] = mapped_column(JSON, default=list)
    forbidden_actions: Mapped[list] = mapped_column(JSON, default=list)
    required_approvals: Mapped[list] = mapped_column(JSON, default=list)
    data_scope: Mapped[list] = mapped_column(JSON, default=list)
    risk_class: Mapped[str] = mapped_column(
        Enum("low", "medium", "high", name="risk_class_enum"), default="medium"
    )
    max_tokens_per_call: Mapped[int] = mapped_column(Integer, default=4000)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    tenant: Mapped["Tenant"] = relationship(back_populates="agents")
    runs: Mapped[list["AgentRun"]] = relationship(back_populates="agent")


# ── AgentRun ──────────────────────────────────────────────────────────────────

class AgentRun(Base):
    __tablename__ = "agent_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False)
    agent_id: Mapped[str] = mapped_column(String(36), ForeignKey("agents.id"), nullable=False)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    request: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="created")
    answer: Mapped[str] = mapped_column(Text, nullable=True)
    citations: Mapped[list] = mapped_column(JSON, default=list)
    tool_calls: Mapped[list] = mapped_column(JSON, default=list)
    error: Mapped[str] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=True)

    agent: Mapped["Agent"] = relationship(back_populates="runs")


# ── Document ──────────────────────────────────────────────────────────────────

class Document(Base):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id"), nullable=False)
    source_system: Mapped[str] = mapped_column(String(100), nullable=False)
    external_id: Mapped[str] = mapped_column(String(500), nullable=True)
    name: Mapped[str] = mapped_column(String(500), nullable=False)
    file_type: Mapped[str] = mapped_column(String(50), nullable=True)
    owner_email: Mapped[str] = mapped_column(String(255), nullable=True)
    department: Mapped[str] = mapped_column(String(100), nullable=True)
    region: Mapped[str] = mapped_column(String(50), nullable=True)
    sensitivity: Mapped[str] = mapped_column(String(50), default="internal")
    access_roles: Mapped[list] = mapped_column(JSON, default=list)
    effective_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=True)
    expiry_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=True)
    storage_path: Mapped[str] = mapped_column(String(1000), nullable=True)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    indexed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    tenant: Mapped["Tenant"] = relationship(back_populates="documents")
    chunks: Mapped[list["DocumentChunk"]] = relationship(back_populates="document")


# ── DocumentChunk ─────────────────────────────────────────────────────────────

class DocumentChunk(Base):
    __tablename__ = "document_chunks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False)
    document_id: Mapped[str] = mapped_column(String(36), ForeignKey("documents.id"), nullable=False)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    embedding: Mapped[list] = mapped_column(
        Vector(settings.openai_embedding_dimensions), nullable=True
    )
    # Metadata mirrored from document for fast filtering at retrieval time
    sensitivity: Mapped[str] = mapped_column(String(50), default="internal")
    access_roles: Mapped[list] = mapped_column(JSON, default=list)
    department: Mapped[str] = mapped_column(String(100), nullable=True)
    region: Mapped[str] = mapped_column(String(50), nullable=True)
    source_authority: Mapped[float] = mapped_column(Float, default=1.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    document: Mapped["Document"] = relationship(back_populates="chunks")


# ── Policy ────────────────────────────────────────────────────────────────────

class Policy(Base):
    __tablename__ = "policies"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=True)
    rules: Mapped[dict] = mapped_column(JSON, nullable=False)
    decision: Mapped[str] = mapped_column(String(50), nullable=False)
    approver_role: Mapped[str] = mapped_column(String(100), nullable=True)
    priority: Mapped[int] = mapped_column(Integer, default=10)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[str] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    tenant: Mapped["Tenant"] = relationship(back_populates="policies")


# ── ApprovalTask ──────────────────────────────────────────────────────────────

class ApprovalTask(Base):
    __tablename__ = "approval_tasks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False)
    run_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("agent_runs.id"), nullable=True)
    policy_id: Mapped[str] = mapped_column(String(36), nullable=True)
    approver_role: Mapped[str] = mapped_column(String(100), nullable=False)
    proposed_action: Mapped[dict] = mapped_column(JSON, nullable=False)
    evidence: Mapped[list] = mapped_column(JSON, default=list)
    risk_class: Mapped[str] = mapped_column(String(50), default="medium")
    status: Mapped[str] = mapped_column(String(50), default="pending")
    decision: Mapped[str] = mapped_column(String(50), nullable=True)
    decided_by: Mapped[str] = mapped_column(String(255), nullable=True)
    comment: Mapped[str] = mapped_column(Text, nullable=True)
    requested_by: Mapped[str] = mapped_column(String(255), nullable=True)
    sla_deadline: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=True)


# ── AuditEvent ────────────────────────────────────────────────────────────────

class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False)
    run_id: Mapped[str] = mapped_column(String(36), nullable=True)
    user_id: Mapped[str] = mapped_column(String(36), nullable=True)
    agent_id: Mapped[str] = mapped_column(String(36), nullable=True)
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    workflow: Mapped[str] = mapped_column(String(100), nullable=True)
    payload: Mapped[dict] = mapped_column(EncryptedJSON, default=dict)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    previous_hash: Mapped[str] = mapped_column(String(64), nullable=True)
    event_hash: Mapped[str] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    def compute_hash(self) -> str:
        data = f"{self.id}{self.tenant_id}{self.event_type}{self.created_at}{self.previous_hash}"
        return hashlib.sha256(data.encode()).hexdigest()


# ── AuthProvider (Universal) ──────────────────────────────────────────────────

class AuthProvider(Base):
    """
    Universal authentication provider.

    provider_type:
      "local"                — email/password stored in AgentTrust (always tried first)
      "credential_delegation"— forward credentials to external login endpoint (ERP, HR, etc.)
      "oidc"                 — OAuth2 / OIDC redirect flow (Azure AD, Okta, Google, Auth0, etc.)

    domain_filter: list of email domains this provider handles, e.g. ["acme.com"].
                   Empty list = applies to ALL users.

    priority: lower number = tried first when multiple providers match.
    """
    __tablename__ = "auth_providers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    provider_type: Mapped[str] = mapped_column(String(50), nullable=False, default="credential_delegation")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    priority: Mapped[int] = mapped_column(Integer, default=0)

    # Which email domains this provider handles (empty = all)
    domain_filter: Mapped[list] = mapped_column(JSON, default=list)

    # ── Credential delegation ─────────────────────────────────────────────────
    login_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    username_field: Mapped[str] = mapped_column(String(100), default="email")
    password_field: Mapped[str] = mapped_column(String(100), default="password")
    extra_body: Mapped[dict] = mapped_column(EncryptedJSON, default=dict)
    request_headers: Mapped[dict] = mapped_column(EncryptedJSON, default=dict)
    success_http_codes: Mapped[list] = mapped_column(JSON, default=lambda: [200])

    # ── OIDC / OAuth2 ─────────────────────────────────────────────────────────
    issuer_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    client_id: Mapped[str | None] = mapped_column(String(500), nullable=True)
    client_secret: Mapped[str | None] = mapped_column(EncryptedJSON, nullable=True)
    scopes: Mapped[list] = mapped_column(JSON, default=lambda: ["openid", "email", "profile"])
    extra_params: Mapped[dict] = mapped_column(EncryptedJSON, default=dict)

    # ── Claim mapping (all types) ─────────────────────────────────────────────
    # Dot-notation path into the response / ID token claims
    email_claim: Mapped[str] = mapped_column(String(255), default="email")
    roles_claim: Mapped[str | None] = mapped_column(String(255), nullable=True)
    department_claim: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # Map external role names → AgentTrust roles
    # e.g. {"Finance Manager": "finance_controller", "IT Admin": "admin"}
    role_mapping: Mapped[dict] = mapped_column(JSON, default=dict)
    default_roles: Mapped[list] = mapped_column(JSON, default=lambda: ["support_agent"])

    created_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    tenant: Mapped["Tenant"] = relationship()


# ── AuthAdapter ───────────────────────────────────────────────────────────────

class AuthAdapter(Base):
    """
    Credential delegation — forwards a user's email+password to an external
    system to validate them. If the external system accepts the credentials,
    AgentTrust auto-provisions the user and issues its own JWT.

    Example: ERP users log in at AgentTrust with their ERP password.
    AgentTrust calls the ERP login endpoint, gets user claims back, issues JWT.
    The ERP password is never stored.

    login_url:            POST https://erp.company.com/api/auth/login
    username_field:       "email"      → {"email": "user@co.com", "password": "..."}
    password_field:       "password"
    extra_body:           {"tenantCode": "acme"}  (merged into every request)
    email_response_field: "user.email" (dot path into response JSON)
    roles_response_field: "user.roles"
    """
    __tablename__ = "auth_adapters"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    login_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    username_field: Mapped[str] = mapped_column(String(100), default="email")
    password_field: Mapped[str] = mapped_column(String(100), default="password")
    extra_body: Mapped[dict] = mapped_column(EncryptedJSON, default=dict)
    request_headers: Mapped[dict] = mapped_column(EncryptedJSON, default=dict)
    success_http_codes: Mapped[list] = mapped_column(JSON, default=lambda: [200])

    # Where to find user claims in the response (dot-notation)
    email_response_field: Mapped[str] = mapped_column(String(255), default="email")
    roles_response_field: Mapped[str] = mapped_column(String(255), nullable=True)
    department_response_field: Mapped[str] = mapped_column(String(255), nullable=True)

    # Default roles assigned when the external system doesn't return any
    default_roles: Mapped[list] = mapped_column(JSON, default=lambda: ["support_agent"])

    created_by: Mapped[str] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    tenant: Mapped["Tenant"] = relationship()


# ── IdentityProvider ──────────────────────────────────────────────────────────

class IdentityProvider(Base):
    """
    Configures an external system to verify user identity at login.
    Supports any HTTP API — Workday, SAP, LDAP gateway, custom HR systems, etc.

    check_url supports {email} substitution:
        GET  http://hr.company.com/api/v2/users/{email}
        GET  http://system/employees?email={email}
        POST http://directory/lookup  (body: {"email": "{email}"})

    active_field uses dot notation into the response JSON:
        "status"          → response["status"]
        "data.user.active" → response["data"]["user"]["active"]
    If active_field is blank, any success_http_code response means the user exists.
    """
    __tablename__ = "identity_providers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    # Request
    check_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    http_method: Mapped[str] = mapped_column(String(10), default="GET")
    request_headers: Mapped[dict] = mapped_column(EncryptedJSON, default=dict)
    request_body: Mapped[dict] = mapped_column(EncryptedJSON, default=dict)

    # Response matching
    success_http_codes: Mapped[list] = mapped_column(JSON, default=lambda: [200])
    active_field: Mapped[str] = mapped_column(String(255), nullable=True)
    active_value: Mapped[str] = mapped_column(String(255), nullable=True)

    # If True, provider being unreachable lets the user through (fail open)
    fail_open: Mapped[bool] = mapped_column(Boolean, default=True)

    created_by: Mapped[str] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    tenant: Mapped["Tenant"] = relationship()


# ── Connector ─────────────────────────────────────────────────────────────────

class Connector(Base):
    __tablename__ = "connectors"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    base_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    auth_type: Mapped[str] = mapped_column(
        Enum("api_key", "bearer", "basic", "oauth2", "jwt_login", name="auth_type_enum"), nullable=False
    )
    auth_config: Mapped[dict] = mapped_column(JSON, default=dict)  # {header, key} or {username, password} etc.
    spec_url: Mapped[str] = mapped_column(String(1000), nullable=True)
    status: Mapped[str] = mapped_column(String(50), default="idle")  # idle | syncing | error | active
    sync_schedule: Mapped[str] = mapped_column(String(50), default="0 */6 * * *")  # cron
    last_synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=True)
    custom_prompt: Mapped[str] = mapped_column(Text, nullable=True)  # appended to LLM system prompt
    created_by: Mapped[str] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    endpoint_groups: Mapped[list["ConnectorEndpointGroup"]] = relationship(
        back_populates="connector", cascade="all, delete-orphan"
    )
    sync_logs: Mapped[list["ConnectorSyncLog"]] = relationship(
        back_populates="connector", cascade="all, delete-orphan"
    )


class ConnectorEndpointGroup(Base):
    __tablename__ = "connector_endpoint_groups"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    connector_id: Mapped[str] = mapped_column(String(36), ForeignKey("connectors.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)   # "Finance", "Procurement"
    category: Mapped[str] = mapped_column(String(100), nullable=True) # "finance", "procurement"
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    sensitivity: Mapped[str] = mapped_column(String(50), default="internal")
    department: Mapped[str] = mapped_column(String(100), nullable=True)
    endpoints: Mapped[list] = mapped_column(JSON, default=list)
    # [{path, method, name_field, content_fields, filters}]
    record_count: Mapped[int] = mapped_column(Integer, default=0)

    connector: Mapped["Connector"] = relationship(back_populates="endpoint_groups")


class ConnectorSyncLog(Base):
    __tablename__ = "connector_sync_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    connector_id: Mapped[str] = mapped_column(String(36), ForeignKey("connectors.id"), nullable=False)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=True)
    records_synced: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(50), default="running")  # running | success | failed
    error: Mapped[str] = mapped_column(Text, nullable=True)

    connector: Mapped["Connector"] = relationship(back_populates="sync_logs")


# ── MCPToken ──────────────────────────────────────────────────────────────────

class MCPToken(Base):
    """Long-lived opaque token for MCP gateway access (Claude Desktop, CI agents, etc.)."""
    __tablename__ = "mcp_tokens"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)   # SHA-256 hex of plaintext
    token_prefix: Mapped[str] = mapped_column(String(16), nullable=False) # first ~12 chars for display
    created_by: Mapped[str] = mapped_column(String(255), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    scopes: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    tenant: Mapped["Tenant"] = relationship()


# ── AgentGroup ────────────────────────────────────────────────────────────────

class AgentGroup(Base):
    """A named team of agents that collaborate on tasks."""
    __tablename__ = "agent_groups"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    members: Mapped[list["AgentGroupMember"]] = relationship(
        back_populates="group", cascade="all, delete-orphan"
    )
    runs: Mapped[list["GroupRun"]] = relationship(
        back_populates="group", cascade="all, delete-orphan"
    )


class AgentGroupMember(Base):
    """Membership of an agent in a group, with a role."""
    __tablename__ = "agent_group_members"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    group_id: Mapped[str] = mapped_column(String(36), ForeignKey("agent_groups.id"), nullable=False)
    agent_id: Mapped[str] = mapped_column(String(36), ForeignKey("agents.id"), nullable=False)
    # coordinator = plans and synthesizes; specialist = executes delegated subtasks
    role: Mapped[str] = mapped_column(
        Enum("coordinator", "specialist", name="group_member_role_enum"), default="specialist"
    )
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    __table_args__ = (UniqueConstraint("group_id", "agent_id"),)

    group: Mapped["AgentGroup"] = relationship(back_populates="members")
    agent: Mapped["Agent"] = relationship()


class GroupRun(Base):
    """A single execution of a task across an agent group."""
    __tablename__ = "group_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False)
    group_id: Mapped[str] = mapped_column(String(36), ForeignKey("agent_groups.id"), nullable=False)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    task: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="running")  # running|completed|failed
    final_answer: Mapped[str] = mapped_column(Text, nullable=True)
    subtask_runs: Mapped[list] = mapped_column(JSON, default=list)  # [{agent_id, run_id, task, status}]
    error: Mapped[str] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=True)

    group: Mapped["AgentGroup"] = relationship(back_populates="runs")
    messages: Mapped[list["AgentMessage"]] = relationship(
        back_populates="group_run", cascade="all, delete-orphan", order_by="AgentMessage.sequence"
    )


class AgentMessage(Base):
    """An inter-agent message within a GroupRun (coordinator <-> specialists)."""
    __tablename__ = "agent_messages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    group_run_id: Mapped[str] = mapped_column(String(36), ForeignKey("group_runs.id"), nullable=False)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False)
    from_agent_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    from_agent_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    to_agent_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    to_agent_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # task_plan | subtask_request | subtask_result | synthesis
    message_type: Mapped[str] = mapped_column(String(50), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    group_run: Mapped["GroupRun"] = relationship(back_populates="messages")


# ── ExternalAgent ─────────────────────────────────────────────────────────────

class ExternalAgent(Base):
    """Registry of external AI agents that connect to AgentTrust as a policy checkpoint."""
    __tablename__ = "external_agents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=True)
    # AgentTrust can call this URL to trigger the agent (optional)
    endpoint_url: Mapped[str] = mapped_column(String(1000), nullable=True)
    # AgentTrust POSTs approval decisions here (optional)
    callback_url: Mapped[str] = mapped_column(String(1000), nullable=True)
    # HMAC-SHA256 signing secret for outbound callbacks so the agent can verify us
    callback_secret: Mapped[str] = mapped_column(String(64), nullable=True)
    # Auth config for calling the agent's endpoint
    auth_type: Mapped[str] = mapped_column(String(50), default="bearer")  # bearer | api_key | none
    auth_config: Mapped[dict] = mapped_column(EncryptedJSON, default=dict)
    # Trust profile
    risk_class: Mapped[str] = mapped_column(String(50), default="medium")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    checkpoints: Mapped[list["Checkpoint"]] = relationship(
        back_populates="external_agent", cascade="all, delete-orphan"
    )


# ── Checkpoint ────────────────────────────────────────────────────────────────

class Checkpoint(Base):
    """Pre-action policy gate raised by an external agent before executing an action."""
    __tablename__ = "checkpoints"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id"), nullable=False)
    external_agent_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("external_agents.id"), nullable=True
    )
    # Action being checked
    action: Mapped[str] = mapped_column(String(255), nullable=False)
    action_data: Mapped[dict] = mapped_column(EncryptedJSON, default=dict)
    # User context supplied by the external agent
    user_email: Mapped[str] = mapped_column(String(255), nullable=True)
    user_role: Mapped[str] = mapped_column(String(100), nullable=True)
    user_department: Mapped[str] = mapped_column(String(100), nullable=True)
    # Policy outcome
    decision: Mapped[str] = mapped_column(String(50), default="pending")  # allow | deny | pending
    policy_id: Mapped[str] = mapped_column(String(36), nullable=True)
    policy_name: Mapped[str] = mapped_column(String(255), nullable=True)
    approver_role: Mapped[str] = mapped_column(String(100), nullable=True)
    deny_reason: Mapped[str] = mapped_column(Text, nullable=True)
    # Links to approval workflow when REQUIRE_APPROVAL
    approval_task_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("approval_tasks.id"), nullable=True
    )
    # Whether the callback to the external agent has been sent
    callback_sent: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=True)

    external_agent: Mapped["ExternalAgent"] = relationship(back_populates="checkpoints")


# ── WebhookConfig ─────────────────────────────────────────────────────────────

class WebhookConfig(Base):
    """Outbound webhook destinations for audit/approval events."""
    __tablename__ = "webhook_configs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    # generic | slack | teams | pagerduty
    provider: Mapped[str] = mapped_column(String(50), default="generic", nullable=False)
    # List of event types to forward, e.g. ["approval_required", "approval_decided", "query_denied"]
    events: Mapped[list] = mapped_column(JSON, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # url and optional signing secret stored encrypted
    secrets: Mapped[dict] = mapped_column(EncryptedJSON, default=dict)
    created_by: Mapped[str] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    delivery_logs: Mapped[list["WebhookDeliveryLog"]] = relationship(
        back_populates="webhook", cascade="all, delete-orphan"
    )


class WebhookDeliveryLog(Base):
    """Delivery attempt record for every outbound webhook dispatch."""
    __tablename__ = "webhook_delivery_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    webhook_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("webhook_configs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    success: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    error_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload_preview: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    webhook: Mapped["WebhookConfig"] = relationship(back_populates="delivery_logs")
