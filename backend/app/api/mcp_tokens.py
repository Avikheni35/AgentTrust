"""
MCP Token management.
Admins issue long-lived opaque tokens for Claude Desktop, CI agents, and other
MCP clients that cannot perform interactive login. Tokens are stored as SHA-256
hashes and shown in plaintext only once at creation.

Token format: at_mcp_<32 random hex chars>
"""
import hashlib
import secrets
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import UserContext, get_current_user, require_role
from app.db.database import get_db
from app.db.models import MCPToken

router = APIRouter(prefix="/mcp-tokens", tags=["MCP Tokens"])


class MCPTokenCreate(BaseModel):
    name: str
    expires_at: datetime | None = None
    scopes: list[str] = []


class MCPTokenResponse(BaseModel):
    id: str
    name: str
    token_prefix: str
    created_by: str
    expires_at: datetime | None
    last_used_at: datetime | None
    is_active: bool
    scopes: list[str]
    created_at: datetime

    class Config:
        from_attributes = True


class MCPTokenCreated(MCPTokenResponse):
    token: str  # plaintext — shown once only


@router.get("", response_model=list[MCPTokenResponse])
async def list_mcp_tokens(
    user: UserContext = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(MCPToken).where(MCPToken.tenant_id == user.tenant_id).order_by(MCPToken.created_at.desc())
    )
    return result.scalars().all()


@router.post("", response_model=MCPTokenCreated, status_code=status.HTTP_201_CREATED)
async def create_mcp_token(
    body: MCPTokenCreate,
    user: UserContext = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    if not body.name.strip():
        raise HTTPException(status_code=400, detail="Token name is required")

    raw = "at_mcp_" + secrets.token_hex(32)
    token_hash = hashlib.sha256(raw.encode()).hexdigest()
    token_prefix = raw[:12]

    record = MCPToken(
        id=str(uuid.uuid4()),
        tenant_id=user.tenant_id,
        name=body.name.strip(),
        token_hash=token_hash,
        token_prefix=token_prefix,
        created_by=user.email,
        expires_at=body.expires_at,
        is_active=True,
        scopes=body.scopes,
    )
    db.add(record)
    await db.commit()
    await db.refresh(record)

    return MCPTokenCreated(
        id=record.id,
        name=record.name,
        token_prefix=record.token_prefix,
        created_by=record.created_by,
        expires_at=record.expires_at,
        last_used_at=record.last_used_at,
        is_active=record.is_active,
        scopes=record.scopes,
        created_at=record.created_at,
        token=raw,
    )


@router.delete("/{token_id}", status_code=204)
async def revoke_mcp_token(
    token_id: str,
    user: UserContext = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(MCPToken).where(MCPToken.id == token_id, MCPToken.tenant_id == user.tenant_id)
    )
    record = result.scalar_one_or_none()
    if not record:
        raise HTTPException(status_code=404, detail="Token not found")
    record.is_active = False
    await db.commit()
