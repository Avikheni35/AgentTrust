"""
Admin-only operations: key rotation, maintenance tasks.
All endpoints require the 'admin' role.
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import UserContext, get_current_user, require_role
from app.db.database import get_db
from app.db.models import AuthAdapter, AuthProvider, AuditEvent, IdentityProvider

router = APIRouter(prefix="/admin", tags=["Admin"])


class RotateKeyRequest(BaseModel):
    old_key: str
    new_key: str


@router.post("/rotate-encryption-key")
async def rotate_encryption_key(
    body: RotateKeyRequest,
    user: UserContext = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    """
    Re-encrypt all EncryptedJSON columns with a new FIELD_ENCRYPTION_KEY.

    Steps:
    1. Temporarily override the Fernet key with old_key to decrypt existing rows.
    2. Re-encrypt each row with new_key.
    3. Returns counts of re-encrypted rows per table.

    After this succeeds, update FIELD_ENCRYPTION_KEY in your .env to new_key.
    """
    from cryptography.fernet import Fernet, InvalidToken
    import json
    import base64

    def make_fernet(key: str):
        raw = key.encode()
        # Accept raw 32-byte hex or base64 Fernet key
        try:
            return Fernet(raw if len(raw) == 44 else base64.urlsafe_b64encode(bytes.fromhex(key)))
        except Exception:
            raise HTTPException(status_code=400, detail=f"Invalid key format: must be Fernet base64 or 64-char hex")

    old_f = make_fernet(body.old_key)
    new_f = make_fernet(body.new_key)

    def reencrypt(value: str | None) -> str | None:
        if value is None:
            return None
        try:
            plaintext = old_f.decrypt(value.encode()).decode()
        except (InvalidToken, Exception):
            # Already plaintext JSON (pre-encryption rows)
            plaintext = value
        return new_f.encrypt(plaintext.encode()).decode()

    counts: dict[str, int] = {}

    # AuthProvider encrypted fields
    result = await db.execute(select(AuthProvider).where(AuthProvider.tenant_id == user.tenant_id))
    providers = result.scalars().all()
    for p in providers:
        # Access raw column values via __dict__ to bypass TypeDecorator
        raw = await db.execute(
            text("SELECT client_secret, extra_params, extra_body, request_headers FROM auth_providers WHERE id = :id"),
            {"id": p.id},
        )
        row = raw.fetchone()
        if row:
            await db.execute(
                text("""UPDATE auth_providers SET
                    client_secret = :cs, extra_params = :ep,
                    extra_body = :eb, request_headers = :rh
                    WHERE id = :id"""),
                {
                    "cs": reencrypt(row[0]),
                    "ep": reencrypt(row[1]),
                    "eb": reencrypt(row[2]),
                    "rh": reencrypt(row[3]),
                    "id": p.id,
                },
            )
    counts["auth_providers"] = len(providers)

    # AuthAdapter encrypted fields
    result = await db.execute(select(AuthAdapter).where(AuthAdapter.tenant_id == user.tenant_id))
    adapters = result.scalars().all()
    for a in adapters:
        raw = await db.execute(
            text("SELECT extra_body, request_headers FROM auth_adapters WHERE id = :id"),
            {"id": a.id},
        )
        row = raw.fetchone()
        if row:
            await db.execute(
                text("UPDATE auth_adapters SET extra_body = :eb, request_headers = :rh WHERE id = :id"),
                {"eb": reencrypt(row[0]), "rh": reencrypt(row[1]), "id": a.id},
            )
    counts["auth_adapters"] = len(adapters)

    # IdentityProvider encrypted fields
    result = await db.execute(select(IdentityProvider).where(IdentityProvider.tenant_id == user.tenant_id))
    idps = result.scalars().all()
    for idp in idps:
        raw = await db.execute(
            text("SELECT request_headers, request_body FROM identity_providers WHERE id = :id"),
            {"id": idp.id},
        )
        row = raw.fetchone()
        if row:
            await db.execute(
                text("UPDATE identity_providers SET request_headers = :rh, request_body = :rb WHERE id = :id"),
                {"rh": reencrypt(row[0]), "rb": reencrypt(row[1]), "id": idp.id},
            )
    counts["identity_providers"] = len(idps)

    # AuditEvent payloads
    result = await db.execute(
        select(AuditEvent).where(AuditEvent.tenant_id == user.tenant_id)
    )
    events = result.scalars().all()
    for ev in events:
        raw = await db.execute(
            text("SELECT payload FROM audit_events WHERE id = :id"),
            {"id": ev.id},
        )
        row = raw.fetchone()
        if row and row[0]:
            await db.execute(
                text("UPDATE audit_events SET payload = :p WHERE id = :id"),
                {"p": reencrypt(row[0]), "id": ev.id},
            )
    counts["audit_events"] = len(events)

    await db.commit()
    return {
        "status": "ok",
        "message": "Re-encryption complete. Update FIELD_ENCRYPTION_KEY to new_key.",
        "rows_reencrypted": counts,
    }
