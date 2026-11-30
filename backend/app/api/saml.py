"""
SAML 2.0 SSO endpoints for AgentTrust.

Three routes per AuthProvider (provider_type="saml"):
  GET  /v1/auth/saml/{provider_id}/login     → redirect to IdP
  POST /v1/auth/saml/{provider_id}/acs       → ACS (receive SAMLResponse, issue JWT)
  GET  /v1/auth/saml/{provider_id}/metadata  → SP metadata XML for IdP registration
"""
import logging
from urllib.parse import urljoin

from fastapi import APIRouter, Depends, Form, HTTPException, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.jwt_service import create_access_token
from app.auth.saml import (
    build_authn_request,
    extract_claims,
    get_idp_metadata,
    parse_saml_response,
    validate_response_conditions,
)
from app.config import settings
from app.db.database import get_db
from app.db.models import AuthProvider, Tenant, User

log = logging.getLogger(__name__)

router = APIRouter(prefix="/auth/saml", tags=["SAML SSO"])


def _acs_url(provider_id: str) -> str:
    return f"{settings.api_base_url}/v1/auth/saml/{provider_id}/acs"


def _sp_entity_id(provider_id: str) -> str:
    return f"{settings.api_base_url}/v1/auth/saml/{provider_id}/metadata"


async def _get_saml_provider(provider_id: str, db: AsyncSession) -> AuthProvider:
    result = await db.execute(
        select(AuthProvider).where(
            AuthProvider.id == provider_id,
            AuthProvider.provider_type == "saml",
            AuthProvider.is_active == True,  # noqa: E712
        )
    )
    provider = result.scalar_one_or_none()
    if not provider:
        raise HTTPException(status_code=404, detail="SAML provider not found or inactive")
    return provider


# ── 1. Login — redirect to IdP ────────────────────────────────────────────────

@router.get("/{provider_id}/login")
async def saml_login(provider_id: str, db: AsyncSession = Depends(get_db)):
    provider = await _get_saml_provider(provider_id, db)

    metadata_url = (provider.extra_params or {}).get("metadata_url")
    if not metadata_url:
        raise HTTPException(
            status_code=400,
            detail="SAML provider missing 'metadata_url' in extra_params",
        )

    idp_meta = await get_idp_metadata(provider_id, metadata_url)
    if not idp_meta.get("sso_url"):
        raise HTTPException(status_code=502, detail="Could not determine IdP SSO URL from metadata")

    redirect_url = build_authn_request(
        sp_entity_id=_sp_entity_id(provider_id),
        acs_url=_acs_url(provider_id),
        sso_url=idp_meta["sso_url"],
    )
    return RedirectResponse(url=redirect_url, status_code=302)


# ── 2. ACS — receive SAMLResponse, validate, issue JWT ───────────────────────

@router.post("/{provider_id}/acs")
async def saml_acs(
    provider_id: str,
    SAMLResponse: str = Form(...),
    RelayState: str = Form(default=""),
    db: AsyncSession = Depends(get_db),
):
    provider = await _get_saml_provider(provider_id, db)

    try:
        root = parse_saml_response(SAMLResponse)
        validate_response_conditions(root)
        claims = extract_claims(
            root,
            email_claim=provider.email_claim or "email",
            roles_claim=provider.roles_claim,
            department_claim=provider.department_claim,
            role_mapping=provider.role_mapping or {},
            default_roles=provider.default_roles or ["support_agent"],
        )
    except Exception as exc:
        log.warning("SAML response validation failed for provider %s: %s", provider_id, exc)
        raise HTTPException(status_code=400, detail=f"Invalid SAML response: {exc}")

    email: str = claims["email"]
    roles: list = claims["roles"]
    department: str | None = claims["department"]

    # Look up or provision user
    tenant_res = await db.execute(select(Tenant).where(Tenant.id == provider.tenant_id))
    tenant = tenant_res.scalar_one_or_none()
    if not tenant:
        raise HTTPException(status_code=500, detail="Provider tenant not found")

    user_res = await db.execute(
        select(User).where(User.email == email, User.tenant_id == provider.tenant_id)
    )
    user = user_res.scalar_one_or_none()

    if user is None:
        user = User(
            tenant_id=provider.tenant_id,
            email=email,
            roles=roles,
            department=department,
            is_active=True,
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)
    else:
        # Update roles/department from IdP on each login
        user.roles = roles
        if department:
            user.department = department
        await db.commit()

    t_res = await db.execute(select(Tenant).where(Tenant.id == user.tenant_id))
    tenant = t_res.scalar_one_or_none()
    token = create_access_token(
        user_id=user.id,
        email=user.email,
        roles=user.roles,
        tenant_id=user.tenant_id,
        department=user.department,
        region=user.region,
        tenant_jwt_secret=tenant.jwt_secret if tenant else None,
    )

    # Redirect to frontend with token in hash fragment (never in query string)
    redirect_url = f"{settings.frontend_url}/oauth-callback#access_token={token}"
    return RedirectResponse(url=redirect_url, status_code=302)


# ── 3. SP Metadata — expose XML for IdP registration ─────────────────────────

@router.get("/{provider_id}/metadata")
async def saml_metadata(provider_id: str, db: AsyncSession = Depends(get_db)):
    provider = await _get_saml_provider(provider_id, db)

    entity_id = _sp_entity_id(provider_id)
    acs_url = _acs_url(provider_id)

    metadata_xml = f"""<?xml version="1.0"?>
<md:EntityDescriptor
    xmlns:md="urn:oasis:names:tc:SAML:2.0:metadata"
    entityID="{entity_id}">
  <md:SPSSODescriptor
      AuthnRequestsSigned="false"
      WantAssertionsSigned="true"
      protocolSupportEnumeration="urn:oasis:names:tc:SAML:2.0:protocol">
    <md:AssertionConsumerService
        Binding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST"
        Location="{acs_url}"
        index="1"/>
    <md:NameIDFormat>
      urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress
    </md:NameIDFormat>
  </md:SPSSODescriptor>
</md:EntityDescriptor>"""

    return Response(content=metadata_xml, media_type="application/xml")
