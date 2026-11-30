import secrets
from datetime import datetime, timedelta, timezone

import bcrypt
from jose import jwt

from app.config import settings


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(plain: str, hashed: str) -> bool:
    return bcrypt.checkpw(plain.encode(), hashed.encode())


def generate_tenant_jwt_secret() -> str:
    """Generate a unique 32-byte hex JWT signing key for a new tenant."""
    return secrets.token_hex(32)


def _get_key_for_tenant(tenant_jwt_secret: str | None) -> str:
    """Return the per-tenant key, falling back to global key if not set."""
    return tenant_jwt_secret or settings.jwt_secret_key


def create_access_token(
    user_id: str,
    email: str,
    roles: list[str],
    tenant_id: str,
    department: str | None = None,
    region: str | None = None,
    tenant_jwt_secret: str | None = None,
) -> str:
    expire = datetime.now(timezone.utc) + timedelta(hours=settings.jwt_access_token_expire_hours)
    payload = {
        "sub": user_id,
        "email": email,
        "roles": roles,
        "tenant_id": tenant_id,
        "department": department,
        "region": region,
        "exp": expire,
        "iat": datetime.now(timezone.utc),
    }
    key = _get_key_for_tenant(tenant_jwt_secret)
    return jwt.encode(payload, key, algorithm=settings.jwt_algorithm)


def decode_token_unverified(token: str) -> dict:
    """
    Extract claims without verifying the signature.
    Used only to read tenant_id so we can look up the right signing key.
    Always follow with a verified decode.
    """
    return jwt.get_unverified_claims(token)


def decode_token(token: str, tenant_jwt_secret: str | None = None) -> dict:
    """Decode and verify an AgentTrust JWT using the tenant's key."""
    key = _get_key_for_tenant(tenant_jwt_secret)
    return jwt.decode(token, key, algorithms=[settings.jwt_algorithm])


async def decode_token_for_tenant(token: str, db) -> dict:
    """
    Per-tenant JWT verification with global-key fallback for smooth migration.
    1. Peek at claims (unverified) to get tenant_id
    2. Try tenant's signing key from DB
    3. If verification fails, fall back to global key (handles tokens issued before migration)
    """
    from sqlalchemy import select
    from app.db.models import Tenant
    from jose import JWTError as _JWTError

    unverified = decode_token_unverified(token)
    tenant_id = unverified.get("tenant_id", "")

    tenant_key: str | None = None
    if tenant_id:
        result = await db.execute(select(Tenant.jwt_secret).where(Tenant.id == tenant_id))
        tenant_key = result.scalar_one_or_none()

    if tenant_key:
        # Tenant has its own key — only accept tokens signed with that key.
        # Do NOT fall back to global key; that would let a global-key-signed
        # token bypass per-tenant isolation for tenants that have migrated.
        return decode_token(token, tenant_key)

    # No per-tenant key yet — fall back to global key (pre-migration tenants)
    return decode_token(token, None)
