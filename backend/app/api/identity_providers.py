"""
CRUD API for Identity Provider configurations.
Admins configure any external system (HR, LDAP gateway, Workday, SAP, etc.)
to verify that a Keycloak-authenticated user is a known employee / active account.
"""
import json

import httpx
import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import UserContext, get_current_user
from app.auth.user_verification import _check_one
from app.config import settings
from app.db.database import get_db
from app.db.models import IdentityProvider

router = APIRouter(prefix="/identity-providers", tags=["Identity Providers"])


def _require_admin(user: UserContext):
    if "admin" not in user.roles:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required.")


# ── Schemas ───────────────────────────────────────────────────────────────────

class IdentityProviderCreate(BaseModel):
    name: str
    is_active: bool = True
    check_url: str
    http_method: str = "GET"
    request_headers: dict = {}
    request_body: dict = {}
    success_http_codes: list[int] = [200]
    active_field: str | None = None
    active_value: str | None = None
    fail_open: bool = True


class IdentityProviderUpdate(BaseModel):
    name: str | None = None
    is_active: bool | None = None
    check_url: str | None = None
    http_method: str | None = None
    request_headers: dict | None = None
    request_body: dict | None = None
    success_http_codes: list[int] | None = None
    active_field: str | None = None
    active_value: str | None = None
    fail_open: bool | None = None


def _to_dict(p: IdentityProvider) -> dict:
    return {
        "id": p.id,
        "name": p.name,
        "is_active": p.is_active,
        "check_url": p.check_url,
        "http_method": p.http_method,
        "request_headers": p.request_headers,
        "request_body": p.request_body,
        "success_http_codes": p.success_http_codes,
        "active_field": p.active_field,
        "active_value": p.active_value,
        "fail_open": p.fail_open,
        "created_at": p.created_at.isoformat() if p.created_at else None,
    }


# ── Routes ────────────────────────────────────────────────────────────────────

@router.get("")
async def list_providers(
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _require_admin(user)
    result = await db.execute(
        select(IdentityProvider).where(IdentityProvider.tenant_id == user.tenant_id)
    )
    return {"providers": [_to_dict(p) for p in result.scalars().all()]}


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_provider(
    body: IdentityProviderCreate,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _require_admin(user)
    provider = IdentityProvider(
        tenant_id=user.tenant_id,
        created_by=user.email,
        **body.model_dump(),
    )
    db.add(provider)
    await db.commit()
    await db.refresh(provider)
    return _to_dict(provider)


@router.put("/{provider_id}")
async def update_provider(
    provider_id: str,
    body: IdentityProviderUpdate,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _require_admin(user)
    result = await db.execute(
        select(IdentityProvider).where(
            IdentityProvider.id == provider_id,
            IdentityProvider.tenant_id == user.tenant_id,
        )
    )
    provider = result.scalar_one_or_none()
    if not provider:
        raise HTTPException(status_code=404, detail="Identity provider not found.")

    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(provider, field, value)

    # Invalidate cache for this provider
    await _invalidate_provider_cache(provider_id)
    await db.commit()
    await db.refresh(provider)
    return _to_dict(provider)


@router.delete("/{provider_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_provider(
    provider_id: str,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _require_admin(user)
    result = await db.execute(
        select(IdentityProvider).where(
            IdentityProvider.id == provider_id,
            IdentityProvider.tenant_id == user.tenant_id,
        )
    )
    provider = result.scalar_one_or_none()
    if not provider:
        raise HTTPException(status_code=404, detail="Identity provider not found.")

    await _invalidate_provider_cache(provider_id)
    await db.delete(provider)
    await db.commit()


@router.post("/{provider_id}/test")
async def test_provider(
    provider_id: str,
    email: str = Query(..., description="Email address to test against the provider"),
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Test whether a given email would pass this identity provider check."""
    _require_admin(user)
    result = await db.execute(
        select(IdentityProvider).where(
            IdentityProvider.id == provider_id,
            IdentityProvider.tenant_id == user.tenant_id,
        )
    )
    provider = result.scalar_one_or_none()
    if not provider:
        raise HTTPException(status_code=404, detail="Identity provider not found.")

    found, response_data = await _check_one(provider, email)
    return {
        "email": email,
        "provider": provider.name,
        "found": found,
        "response_preview": response_data,
    }


async def _invalidate_provider_cache(provider_id: str):
    """Remove all cached results for a provider so changes take effect immediately."""
    try:
        async with aioredis.from_url(settings.redis_url, decode_responses=True) as r:
            keys = await r.keys(f"idp:{provider_id}:*")
            if keys:
                await r.delete(*keys)
    except Exception:
        pass
