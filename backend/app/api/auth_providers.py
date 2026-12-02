"""
Universal Authentication Providers — CRUD + OIDC flow endpoints.

provider_type options:
  "credential_delegation" — POST credentials to external login endpoint (ERP, HR system)
  "oidc"                  — OAuth2/OIDC redirect (Azure AD, Okta, Google, Auth0, Ping, etc.)

Domain filtering:  domain_filter = ["acme.com"] routes @acme.com users to this provider.
Priority:          lower number = tried first when multiple providers match a domain.
"""
import json
import secrets
from urllib.parse import urlencode

import httpx
import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import UserContext, require_role
from app.auth.jwt_service import create_access_token
from app.auth.oidc import (
    build_authorization_url, decode_id_token, discover,
    exchange_code, fetch_userinfo, map_roles, resolve_claim,
)
from app.config import settings
from app.db.database import get_db
from app.db.models import AuthProvider, Tenant, User

router = APIRouter(prefix="/auth/providers", tags=["Auth Providers"])


# ── Redis connection ───────────────────────────────────────────────────────────

def get_redis():
    return aioredis.from_url(settings.redis_url, decode_responses=True)


# ── Schemas ───────────────────────────────────────────────────────────────────

class ProviderCreate(BaseModel):
    name: str
    provider_type: str = "credential_delegation"
    is_active: bool = True
    priority: int = 0
    domain_filter: list[str] = []

    # Credential delegation
    login_url: str | None = None
    username_field: str = "email"
    password_field: str = "password"
    extra_body: dict = {}
    request_headers: dict = {}
    success_http_codes: list[int] = [200]

    # OIDC
    issuer_url: str | None = None
    client_id: str | None = None
    client_secret: str | None = None
    scopes: list[str] = ["openid", "email", "profile"]
    extra_params: dict = {}

    # Claim mapping
    email_claim: str = "email"
    roles_claim: str | None = None
    department_claim: str | None = None
    role_mapping: dict = {}
    default_roles: list[str] = ["support_agent"]


class ProviderUpdate(BaseModel):
    name: str | None = None
    is_active: bool | None = None
    priority: int | None = None
    domain_filter: list[str] | None = None
    login_url: str | None = None
    username_field: str | None = None
    password_field: str | None = None
    extra_body: dict | None = None
    request_headers: dict | None = None
    success_http_codes: list[int] | None = None
    issuer_url: str | None = None
    client_id: str | None = None
    client_secret: str | None = None
    scopes: list[str] | None = None
    extra_params: dict | None = None
    email_claim: str | None = None
    roles_claim: str | None = None
    department_claim: str | None = None
    role_mapping: dict | None = None
    default_roles: list[str] | None = None


def _to_dict(p: AuthProvider, include_secret: bool = False) -> dict:
    return {
        "id": p.id,
        "name": p.name,
        "provider_type": p.provider_type,
        "is_active": p.is_active,
        "priority": p.priority,
        "domain_filter": p.domain_filter,
        "login_url": p.login_url,
        "username_field": p.username_field,
        "password_field": p.password_field,
        "extra_body": p.extra_body,
        "request_headers": {k: "***" for k in (p.request_headers or {})},
        "success_http_codes": p.success_http_codes,
        "issuer_url": p.issuer_url,
        "client_id": p.client_id,
        "client_secret": "***" if p.client_secret else None,
        "scopes": p.scopes,
        "extra_params": p.extra_params,
        "email_claim": p.email_claim,
        "roles_claim": p.roles_claim,
        "department_claim": p.department_claim,
        "role_mapping": p.role_mapping,
        "default_roles": p.default_roles,
        "callback_url": f"{settings.api_base_url}/v1/auth/providers/{p.id}/oauth2/callback" if p.provider_type == "oidc" else None,
        "created_at": p.created_at.isoformat() if p.created_at else None,
    }


# ── CRUD ──────────────────────────────────────────────────────────────────────

@router.get("")
async def list_providers(
    user: UserContext = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(AuthProvider)
        .where(AuthProvider.tenant_id == user.tenant_id)
        .order_by(AuthProvider.priority)
    )
    return {"providers": [_to_dict(p) for p in result.scalars().all()]}


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_provider(
    body: ProviderCreate,
    user: UserContext = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    provider = AuthProvider(tenant_id=user.tenant_id, created_by=user.email, **body.model_dump())
    db.add(provider)
    await db.commit()
    await db.refresh(provider)
    return _to_dict(provider)


@router.put("/{provider_id}")
async def update_provider(
    provider_id: str,
    body: ProviderUpdate,
    user: UserContext = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(AuthProvider).where(AuthProvider.id == provider_id, AuthProvider.tenant_id == user.tenant_id)
    )
    provider = result.scalar_one_or_none()
    if not provider:
        raise HTTPException(404, "Provider not found.")
    from sqlalchemy import update as sa_update, type_coerce
    from sqlalchemy.dialects.postgresql import JSON as PG_JSON
    _json_fields = {"extra_body", "request_headers", "role_mapping", "extra_params",
                    "domain_filter", "success_http_codes", "default_roles"}
    updates = {}
    for field, value in body.model_dump(exclude_unset=True).items():
        updates[field] = type_coerce(value, PG_JSON) if field in _json_fields else value
    await db.execute(
        sa_update(AuthProvider)
        .where(AuthProvider.id == provider_id, AuthProvider.tenant_id == user.tenant_id)
        .values(**updates)
    )
    await db.commit()
    await db.refresh(provider)
    return _to_dict(provider)


@router.delete("/{provider_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_provider(
    provider_id: str,
    user: UserContext = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(AuthProvider).where(AuthProvider.id == provider_id, AuthProvider.tenant_id == user.tenant_id)
    )
    provider = result.scalar_one_or_none()
    if not provider:
        raise HTTPException(404, "Provider not found.")
    await db.delete(provider)
    await db.commit()


# ── Public: for-domain (login screen uses this) ───────────────────────────────

@router.get("/for-domain")
async def providers_for_domain(
    domain: str = Query(..., description="Email domain, e.g. acme.com"),
    db: AsyncSession = Depends(get_db),
):
    """
    Public endpoint — returns active providers that handle the given email domain.
    The login screen calls this after the user types their email to decide
    whether to show a password field or an SSO button.
    """
    result = await db.execute(
        select(AuthProvider)
        .where(AuthProvider.is_active == True)
        .order_by(AuthProvider.priority)
    )
    all_providers = result.scalars().all()

    matched = []
    for p in all_providers:
        domains = p.domain_filter or []
        if not domains or domain.lower() in [d.lower().lstrip("@") for d in domains]:
            matched.append({
                "id": p.id,
                "name": p.name,
                "provider_type": p.provider_type,
            })

    return {"providers": matched, "domain": domain}


# ── OIDC Flow ─────────────────────────────────────────────────────────────────

@router.get("/{provider_id}/oauth2/start")
async def oauth2_start(
    provider_id: str,
    db: AsyncSession = Depends(get_db),
):
    """
    Initiate an OIDC authorization code flow.
    Returns {redirect_url} — the frontend redirects the browser there.
    """
    result = await db.execute(
        select(AuthProvider).where(AuthProvider.id == provider_id, AuthProvider.is_active == True)
    )
    provider = result.scalar_one_or_none()
    if not provider or provider.provider_type != "oidc":
        raise HTTPException(404, "OIDC provider not found.")

    try:
        metadata = await discover(provider.issuer_url)
    except Exception as exc:
        raise HTTPException(502, f"Failed to reach OIDC provider: {exc}")

    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)

    redis = get_redis()
    await redis.setex(
        f"oauth_state:{state}", 600,
        json.dumps({"provider_id": provider_id, "nonce": nonce})
    )
    await redis.aclose()

    redirect_uri = f"{settings.api_base_url}/v1/auth/providers/{provider_id}/oauth2/callback"
    auth_url = build_authorization_url(
        metadata, provider.client_id, redirect_uri,
        provider.scopes or ["openid", "email", "profile"],
        state, nonce, provider.extra_params,
    )
    return {"redirect_url": auth_url, "provider": provider.name}


@router.get("/{provider_id}/oauth2/callback")
async def oauth2_callback(
    provider_id: str,
    code: str = Query(...),
    state: str = Query(...),
    db: AsyncSession = Depends(get_db),
):
    """
    OIDC callback — the identity provider redirects here after the user authenticates.
    Exchanges the code for tokens, provisions the user, issues an AgentTrust JWT,
    then redirects the browser to the frontend with the token.
    """
    frontend = settings.frontend_url.rstrip("/")

    # Validate state (CSRF protection)
    redis = get_redis()
    stored_raw = await redis.get(f"oauth_state:{state}")
    await redis.delete(f"oauth_state:{state}")
    await redis.aclose()

    if not stored_raw:
        return RedirectResponse(f"{frontend}/oauth-callback?error=Invalid+or+expired+login+session")

    state_data = json.loads(stored_raw)
    if state_data.get("provider_id") != provider_id:
        return RedirectResponse(f"{frontend}/oauth-callback?error=State+mismatch")

    result = await db.execute(
        select(AuthProvider).where(AuthProvider.id == provider_id)
    )
    provider = result.scalar_one_or_none()
    if not provider:
        return RedirectResponse(f"{frontend}/oauth-callback?error=Provider+not+found")

    try:
        metadata = await discover(provider.issuer_url)
        redirect_uri = f"{settings.api_base_url}/v1/auth/providers/{provider_id}/oauth2/callback"

        tokens = await exchange_code(metadata, code, redirect_uri, provider.client_id, provider.client_secret)
        id_token = tokens.get("id_token")
        access_token_ext = tokens.get("access_token", "")

        if not id_token:
            return RedirectResponse(f"{frontend}/oauth-callback?error=No+ID+token+returned")

        # Decode and validate ID token
        claims = await decode_id_token(id_token, metadata, provider.client_id)

        # Optionally enrich with userinfo endpoint
        userinfo = await fetch_userinfo(metadata, access_token_ext)
        merged = {**claims, **userinfo}

        # Extract user fields
        email = resolve_claim(merged, provider.email_claim or "email")
        if not email:
            return RedirectResponse(f"{frontend}/oauth-callback?error=No+email+in+token")

        raw_roles = resolve_claim(merged, provider.roles_claim) if provider.roles_claim else None
        dept = resolve_claim(merged, provider.department_claim) if provider.department_claim else None
        roles = map_roles(raw_roles, provider.role_mapping or {}, provider.default_roles or ["support_agent"])

    except Exception as exc:
        print(f"[oidc] Callback error for provider {provider_id}: {exc}")
        return RedirectResponse(f"{frontend}/oauth-callback?error=Authentication+failed")

    # Provision / update user
    user = await _get_or_provision(email, roles, dept, provider.tenant_id, db)

    t_res = await db.execute(select(Tenant).where(Tenant.id == user.tenant_id))
    tenant = t_res.scalar_one_or_none()
    at_token = create_access_token(
        user_id=user.id, email=user.email, roles=user.roles,
        tenant_id=user.tenant_id, department=user.department, region=user.region,
        tenant_jwt_secret=tenant.jwt_secret if tenant else None,
    )
    return RedirectResponse(f"{frontend}/oauth-callback?token={at_token}")


# ── Test endpoint (admin) ──────────────────────────────────────────────────────

@router.post("/{provider_id}/test")
async def test_provider(
    provider_id: str,
    email: str = Query(...),
    password: str = Query(None),
    user: UserContext = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    """
    Test a credential_delegation provider with real credentials.
    For OIDC providers, verifies discovery endpoint is reachable.
    """
    result = await db.execute(
        select(AuthProvider).where(AuthProvider.id == provider_id, AuthProvider.tenant_id == user.tenant_id)
    )
    provider = result.scalar_one_or_none()
    if not provider:
        raise HTTPException(404, "Provider not found.")

    if provider.provider_type == "oidc":
        try:
            metadata = await discover(provider.issuer_url)
            return {
                "provider": provider.name,
                "type": "oidc",
                "reachable": True,
                "authorization_endpoint": metadata.get("authorization_endpoint"),
                "token_endpoint": metadata.get("token_endpoint"),
                "callback_url": f"{settings.api_base_url}/v1/auth/providers/{provider_id}/oauth2/callback",
            }
        except Exception as exc:
            return {"provider": provider.name, "type": "oidc", "reachable": False, "error": str(exc)}

    # credential_delegation test
    if not password:
        raise HTTPException(400, "password query param required for credential_delegation test")

    body_payload = {
        provider.username_field: email,
        provider.password_field: password,
        **(provider.extra_body or {}),
    }
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            resp = await client.post(
                provider.login_url, json=body_payload, headers=provider.request_headers or {}
            )
        accepted = resp.status_code in (provider.success_http_codes or [200])
        preview = resp.json() if resp.content else {}
        for k in list(preview.keys()):
            if any(w in k.lower() for w in ["password", "token", "secret"]):
                preview[k] = "***"
        return {"provider": provider.name, "type": "credential_delegation",
                "accepted": accepted, "http_status": resp.status_code, "response_preview": preview}
    except Exception as exc:
        return {"provider": provider.name, "type": "credential_delegation", "accepted": False, "error": str(exc)}


# ── Helper ────────────────────────────────────────────────────────────────────

async def _get_or_provision(email: str, roles: list, dept: str | None,
                            tenant_id: str, db: AsyncSession) -> User:
    result = await db.execute(select(User).where(User.email == email, User.tenant_id == tenant_id))
    user = result.scalar_one_or_none()
    if user:
        user.roles = roles
        if dept:
            user.department = dept
        await db.commit()
        await db.refresh(user)
        return user

    user = User(tenant_id=tenant_id, email=email, roles=roles, department=dept)
    db.add(user)
    await db.commit()
    await db.refresh(user)
    print(f"[auth] Auto-provisioned via OIDC: {email} roles={roles}")
    return user
