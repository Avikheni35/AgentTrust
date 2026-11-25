from dataclasses import dataclass, field

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.jwt_service import decode_token
from app.auth.user_verification import verify_user
from app.db.database import get_db

bearer_scheme = HTTPBearer()


@dataclass
class UserContext:
    user_id: str
    tenant_id: str
    email: str
    roles: list[str]
    department: str | None
    region: str | None
    erp_employee: dict | None = field(default=None)


async def _build_user_context(payload: dict, db: AsyncSession) -> UserContext:
    tenant_id = payload.get("tenant_id") or "default"
    roles = payload.get("roles") or []
    email = payload.get("email", "")

    allowed, reason = await verify_user(email, tenant_id, db)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Access denied: {reason}",
        )

    return UserContext(
        user_id=payload["sub"],
        tenant_id=tenant_id,
        email=email,
        roles=roles,
        department=payload.get("department"),
        region=payload.get("region"),
    )


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> UserContext:
    try:
        payload = decode_token(credentials.credentials)
    except JWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid token: {exc}",
        )
    return await _build_user_context(payload, db)


def require_role(*required_roles: str):
    async def check(user: UserContext = Depends(get_current_user)) -> UserContext:
        if not any(r in user.roles for r in required_roles):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient role")
        return user
    return check


async def _validate_token(token: str, db: AsyncSession) -> UserContext:
    try:
        payload = decode_token(token)
    except JWTError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=f"Invalid token: {exc}")
    return await _build_user_context(payload, db)


async def get_current_user_ws(token: str, db: AsyncSession) -> UserContext:
    return await _validate_token(token, db)
