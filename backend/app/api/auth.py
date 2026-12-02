"""
AgentTrust-native authentication.
Replaces Keycloak — issues and validates its own JWTs.

Login flow:
  1. Try local email/password (password stored in AgentTrust DB)
  2. If no local account or wrong password → try configured Auth Adapters
     (credential delegation — forwards credentials to external system, e.g. ERP)
  3. If an adapter succeeds → auto-provision user in DB and issue JWT
"""
from functools import reduce

import httpx
import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from slowapi import Limiter
from slowapi.util import get_remote_address
from app.config import settings

_EXTERNAL_TOKEN_TTL = 55 * 60  # 55 min — refresh before typical 1h expiry


def _redis() -> aioredis.Redis:
    return aioredis.from_url(settings.redis_url, decode_responses=True)


async def cache_external_token(tenant_id: str, email: str, token: str) -> None:
    """Store a user's external system token so the bridge can use it for tool calls."""
    async with _redis() as r:
        await r.setex(f"ext_token:{tenant_id}:{email}", _EXTERNAL_TOKEN_TTL, token)


async def get_external_token(tenant_id: str, email: str) -> str | None:
    """Retrieve a cached external token for a user."""
    async with _redis() as r:
        return await r.get(f"ext_token:{tenant_id}:{email}")

from app.auth.dependencies import UserContext, get_current_user, require_role
from app.auth.jwt_service import create_access_token, hash_password, verify_password
from app.db.database import get_db
from app.db.models import AuthAdapter, AuthProvider, Tenant, User

limiter = Limiter(key_func=get_remote_address)

router = APIRouter(prefix="/auth", tags=["Auth"])


# ── Schemas ───────────────────────────────────────────────────────────────────

class LoginRequest(BaseModel):
    email: str
    password: str


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    email: str
    roles: list[str]
    tenant_id: str


class CreateUserRequest(BaseModel):
    email: str
    password: str
    roles: list[str] = ["support_agent"]
    department: str | None = None
    region: str | None = None


class UserResponse(BaseModel):
    id: str
    email: str
    roles: list[str]
    department: str | None
    region: str | None
    is_active: bool
    tenant_id: str


class UpdateUserRequest(BaseModel):
    roles: list[str] | None = None
    department: str | None = None
    region: str | None = None
    is_active: bool | None = None
    password: str | None = None


# ── Credential delegation helpers ─────────────────────────────────────────────

def _resolve(data: dict, dotted: str):
    try:
        return reduce(lambda d, k: d[k], dotted.split("."), data)
    except (KeyError, TypeError):
        return None


async def _try_credential_providers(email: str, password: str, db: AsyncSession) -> dict | None:
    """
    Try all active credential_delegation providers (both legacy AuthAdapter and new AuthProvider).
    Returns {email, roles, department, external_token} on first success, None if all fail.
    external_token is the raw token the external system issued — cached so the bridge can use
    it for tool calls instead of the shared service account.
    """
    domain = email.split("@")[-1].lower()

    # New AuthProvider table (credential_delegation type)
    result = await db.execute(
        select(AuthProvider)
        .where(AuthProvider.is_active == True, AuthProvider.provider_type == "credential_delegation")
        .order_by(AuthProvider.priority)
    )
    for p in result.scalars().all():
        domains = [d.lower().lstrip("@") for d in (p.domain_filter or [])]
        if domains and domain not in domains:
            continue
        body = {p.username_field: email, p.password_field: password, **(p.extra_body or {})}
        try:
            async with httpx.AsyncClient(timeout=8) as client:
                resp = await client.post(p.login_url, json=body, headers=p.request_headers or {})
            if resp.status_code not in (p.success_http_codes or [200]):
                continue
            data = resp.json() if resp.content else {}
            resp_email = _resolve(data, p.email_claim or "email") or email
            raw_roles = _resolve(data, p.roles_claim) if p.roles_claim else None
            from app.auth.oidc import map_roles
            resp_roles = map_roles(raw_roles, p.role_mapping or {}, p.default_roles or ["support_agent"])
            resp_dept = _resolve(data, p.department_claim) if p.department_claim else None
            # Capture the external token so bridge can call downstream APIs as this user
            external_token = (
                _resolve(data, p.token_claim) if getattr(p, "token_claim", None)
                else data.get("access_token") or data.get("token") or data.get("jwt")
            )
            return {
                "email": resp_email, "roles": resp_roles, "department": resp_dept,
                "tenant_id": p.tenant_id, "external_token": external_token,
            }
        except Exception as exc:
            print(f"[auth] Provider '{p.name}' failed: {exc}")
            continue

    # Legacy AuthAdapter table (backward compat)
    result = await db.execute(select(AuthAdapter).where(AuthAdapter.is_active == True))
    for adapter in result.scalars().all():
        body = {
            adapter.username_field: email,
            adapter.password_field: password,
            **(adapter.extra_body or {}),
        }
        try:
            async with httpx.AsyncClient(timeout=8) as client:
                resp = await client.post(
                    adapter.login_url, json=body, headers=adapter.request_headers or {}
                )
            if resp.status_code not in (adapter.success_http_codes or [200]):
                continue
            data = resp.json() if resp.content else {}
            resp_email = _resolve(data, adapter.email_response_field or "email") or email
            resp_roles = (
                _resolve(data, adapter.roles_response_field) if adapter.roles_response_field else None
            ) or adapter.default_roles or ["support_agent"]
            resp_dept = (
                _resolve(data, adapter.department_response_field) if adapter.department_response_field else None
            )
            external_token = data.get("access_token") or data.get("token") or data.get("jwt")
            return {
                "email": resp_email, "roles": resp_roles, "department": resp_dept,
                "tenant_id": "default", "external_token": external_token,
            }
        except Exception as exc:
            print(f"[auth] Adapter '{adapter.name}' failed: {exc}")
            continue

    return None


async def _get_or_provision_user(
    email: str, roles: list, department: str | None, db: AsyncSession, tenant_id: str = "default"
) -> User:
    """Get existing user or create one (auto-provisioning from external system)."""
    result = await db.execute(
        select(User).where(User.email == email, User.tenant_id == tenant_id)
    )
    user = result.scalar_one_or_none()
    if user:
        # Update roles/dept in case they changed in the external system
        user.roles = roles
        if department:
            user.department = department
        await db.commit()
        await db.refresh(user)
        return user

    # First login — auto-provision
    user = User(
        tenant_id=tenant_id,
        email=email,
        roles=roles,
        department=department,
        # No password_hash — always authenticated via external system
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    print(f"[auth] Auto-provisioned user: {email} with roles {roles}")
    return user


# ── Login ─────────────────────────────────────────────────────────────────────

@router.post("/login", response_model=LoginResponse)
@limiter.limit("10/minute")
async def login(request: Request, body: LoginRequest, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(User).where(User.email == body.email, User.is_active == True)
    )
    user = result.scalar_one_or_none()

    # 1. Try local password
    if user and user.password_hash and verify_password(body.password, user.password_hash):
        pass  # local auth succeeded

    # 2. No local account or wrong password → try credential providers (ERP, HR system, etc.)
    else:
        claims = await _try_credential_providers(body.email, body.password, db)
        if not claims:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password.",
            )
        user = await _get_or_provision_user(
            email=claims["email"],
            roles=claims["roles"],
            department=claims.get("department"),
            db=db,
            tenant_id=claims.get("tenant_id", "default"),
        )
        # Cache the external system token so the bridge uses it for this user's tool calls
        if claims.get("external_token"):
            await cache_external_token(user.tenant_id, user.email, claims["external_token"])

    t_result = await db.execute(select(Tenant).where(Tenant.id == user.tenant_id))
    tenant = t_result.scalar_one_or_none()
    token = create_access_token(
        user_id=user.id,
        email=user.email,
        roles=user.roles,
        tenant_id=user.tenant_id,
        department=user.department,
        region=user.region,
        tenant_jwt_secret=tenant.jwt_secret if tenant else None,
    )
    return LoginResponse(
        access_token=token,
        email=user.email,
        roles=user.roles,
        tenant_id=user.tenant_id,
    )


# ── Current user ──────────────────────────────────────────────────────────────

@router.get("/me")
async def me(user: UserContext = Depends(get_current_user)):
    return {
        "user_id": user.user_id,
        "email": user.email,
        "roles": user.roles,
        "tenant_id": user.tenant_id,
        "department": user.department,
        "region": user.region,
    }


@router.post("/refresh", response_model=LoginResponse)
async def refresh_token(
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Re-issue a fresh JWT for the caller — existing token must still be valid."""
    t_result = await db.execute(select(Tenant).where(Tenant.id == user.tenant_id))
    tenant = t_result.scalar_one_or_none()
    new_token = create_access_token(
        user_id=user.user_id,
        email=user.email,
        roles=user.roles,
        tenant_id=user.tenant_id,
        department=user.department,
        region=user.region,
        tenant_jwt_secret=tenant.jwt_secret if tenant else None,
    )
    return LoginResponse(
        access_token=new_token,
        email=user.email,
        roles=user.roles,
        tenant_id=user.tenant_id,
    )


# ── User management (admin only) ──────────────────────────────────────────────

@router.get("/users")
async def list_users(
    user: UserContext = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(User).where(User.tenant_id == user.tenant_id).order_by(User.created_at)
    )
    users = result.scalars().all()
    return {"users": [_user_dict(u) for u in users]}


@router.post("/users", status_code=status.HTTP_201_CREATED)
async def create_user(
    body: CreateUserRequest,
    current_user: UserContext = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    existing = await db.execute(
        select(User).where(User.email == body.email, User.tenant_id == current_user.tenant_id)
    )
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="A user with that email already exists.")

    new_user = User(
        tenant_id=current_user.tenant_id,
        email=body.email,
        password_hash=hash_password(body.password),
        roles=body.roles,
        department=body.department,
        region=body.region,
    )
    db.add(new_user)
    await db.commit()
    await db.refresh(new_user)
    return _user_dict(new_user)


@router.put("/users/{user_id}")
async def update_user(
    user_id: str,
    body: UpdateUserRequest,
    current_user: UserContext = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(User).where(User.id == user_id, User.tenant_id == current_user.tenant_id)
    )
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")

    if body.roles is not None:
        user.roles = body.roles
    if body.department is not None:
        user.department = body.department
    if body.region is not None:
        user.region = body.region
    if body.is_active is not None:
        user.is_active = body.is_active
    if body.password:
        user.password_hash = hash_password(body.password)

    await db.commit()
    await db.refresh(user)
    return _user_dict(user)


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(
    user_id: str,
    current_user: UserContext = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(User).where(User.id == user_id, User.tenant_id == current_user.tenant_id)
    )
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")
    if user.email == current_user.email:
        raise HTTPException(status_code=400, detail="Cannot delete your own account.")
    await db.delete(user)
    await db.commit()


def _user_dict(u: User) -> dict:
    return {
        "id": u.id,
        "email": u.email,
        "roles": u.roles,
        "department": u.department,
        "region": u.region,
        "is_active": u.is_active,
        "tenant_id": u.tenant_id,
        "created_at": u.created_at.isoformat() if u.created_at else None,
    }
