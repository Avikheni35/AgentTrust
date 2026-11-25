"""
CRUD API for Auth Adapters — credential delegation to external systems.
Admins configure any external login endpoint (ERP, HR system, LDAP gateway, etc.)
so their users can log in to AgentTrust with their existing credentials.
"""
import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import UserContext, require_role
from app.db.database import get_db
from app.db.models import AuthAdapter

router = APIRouter(prefix="/auth-adapters", tags=["Auth Adapters"])


class AuthAdapterCreate(BaseModel):
    name: str
    is_active: bool = True
    login_url: str
    username_field: str = "email"
    password_field: str = "password"
    extra_body: dict = {}
    request_headers: dict = {}
    success_http_codes: list[int] = [200]
    email_response_field: str = "email"
    roles_response_field: str | None = None
    department_response_field: str | None = None
    default_roles: list[str] = ["support_agent"]


class AuthAdapterUpdate(BaseModel):
    name: str | None = None
    is_active: bool | None = None
    login_url: str | None = None
    username_field: str | None = None
    password_field: str | None = None
    extra_body: dict | None = None
    request_headers: dict | None = None
    success_http_codes: list[int] | None = None
    email_response_field: str | None = None
    roles_response_field: str | None = None
    department_response_field: str | None = None
    default_roles: list[str] | None = None


def _to_dict(a: AuthAdapter) -> dict:
    return {
        "id": a.id,
        "name": a.name,
        "is_active": a.is_active,
        "login_url": a.login_url,
        "username_field": a.username_field,
        "password_field": a.password_field,
        "extra_body": a.extra_body,
        "request_headers": {k: "***" for k in (a.request_headers or {})},  # mask header values
        "success_http_codes": a.success_http_codes,
        "email_response_field": a.email_response_field,
        "roles_response_field": a.roles_response_field,
        "department_response_field": a.department_response_field,
        "default_roles": a.default_roles,
        "created_at": a.created_at.isoformat() if a.created_at else None,
    }


@router.get("")
async def list_adapters(
    user: UserContext = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(AuthAdapter).where(AuthAdapter.tenant_id == user.tenant_id)
    )
    return {"adapters": [_to_dict(a) for a in result.scalars().all()]}


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_adapter(
    body: AuthAdapterCreate,
    user: UserContext = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    adapter = AuthAdapter(tenant_id=user.tenant_id, created_by=user.email, **body.model_dump())
    db.add(adapter)
    await db.commit()
    await db.refresh(adapter)
    return _to_dict(adapter)


@router.put("/{adapter_id}")
async def update_adapter(
    adapter_id: str,
    body: AuthAdapterUpdate,
    user: UserContext = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(AuthAdapter).where(AuthAdapter.id == adapter_id, AuthAdapter.tenant_id == user.tenant_id)
    )
    adapter = result.scalar_one_or_none()
    if not adapter:
        raise HTTPException(404, "Auth adapter not found.")
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(adapter, field, value)
    await db.commit()
    await db.refresh(adapter)
    return _to_dict(adapter)


@router.delete("/{adapter_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_adapter(
    adapter_id: str,
    user: UserContext = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(AuthAdapter).where(AuthAdapter.id == adapter_id, AuthAdapter.tenant_id == user.tenant_id)
    )
    adapter = result.scalar_one_or_none()
    if not adapter:
        raise HTTPException(404, "Auth adapter not found.")
    await db.delete(adapter)
    await db.commit()


@router.post("/{adapter_id}/test")
async def test_adapter(
    adapter_id: str,
    email: str = Query(...),
    password: str = Query(...),
    user: UserContext = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    """Test whether given credentials are accepted by this adapter."""
    result = await db.execute(
        select(AuthAdapter).where(AuthAdapter.id == adapter_id, AuthAdapter.tenant_id == user.tenant_id)
    )
    adapter = result.scalar_one_or_none()
    if not adapter:
        raise HTTPException(404, "Auth adapter not found.")

    body_payload = {
        adapter.username_field: email,
        adapter.password_field: password,
        **(adapter.extra_body or {}),
    }
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            resp = await client.post(
                adapter.login_url,
                json=body_payload,
                headers=adapter.request_headers or {},
            )
        accepted = resp.status_code in (adapter.success_http_codes or [200])
        preview = resp.json() if resp.content else {}
        # Mask any password fields in the preview
        for k in list(preview.keys()):
            if "password" in k.lower() or "token" in k.lower() or "secret" in k.lower():
                preview[k] = "***"
        return {"email": email, "adapter": adapter.name, "accepted": accepted,
                "http_status": resp.status_code, "response_preview": preview}
    except Exception as exc:
        return {"email": email, "adapter": adapter.name, "accepted": False, "error": str(exc)}
