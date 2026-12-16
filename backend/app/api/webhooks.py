"""
Webhook configuration CRUD — multi-destination outbound events.

Supported providers:
  generic    plain JSON POST
  slack      Slack Block Kit message via incoming webhook URL
  teams      Microsoft Teams Adaptive Card via webhook URL
  pagerduty  PagerDuty Events API v2
"""
import hashlib
import hmac
import uuid
from datetime import datetime, timezone
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, HttpUrl
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import UserContext, get_current_user, require_role
from app.db.database import get_db
from app.db.models import WebhookConfig, WebhookDeliveryLog

router = APIRouter(prefix="/webhooks", tags=["Webhooks"])

SUPPORTED_EVENTS = {
    "approval_required",
    "approval_decided",
    "query_denied",
    "query_completed",
    "agent_run_completed",
    "group_run_completed",
}

ProviderType = Literal["generic", "slack", "teams", "pagerduty"]


# ── Schemas ───────────────────────────────────────────────────────────────────

class WebhookCreate(BaseModel):
    name: str
    provider: ProviderType = "generic"
    url: HttpUrl
    events: list[str]
    signing_secret: str | None = None


class WebhookUpdate(BaseModel):
    name: str | None = None
    url: HttpUrl | None = None
    events: list[str] | None = None
    is_active: bool | None = None
    signing_secret: str | None = None


def _serialize(w: WebhookConfig) -> dict:
    return {
        "id": w.id,
        "name": w.name,
        "provider": w.provider,
        "events": w.events or [],
        "is_active": w.is_active,
        # Return url prefix only — never expose the full secret URL
        "url_preview": _mask_url(w.secrets.get("url", "")),
        "has_signing_secret": bool(w.secrets.get("signing_secret")),
        "created_by": w.created_by,
        "created_at": w.created_at.isoformat() if w.created_at else None,
    }


def _mask_url(url: str) -> str:
    if not url:
        return ""
    # Show scheme + host, hide path (may contain tokens)
    try:
        from urllib.parse import urlparse
        p = urlparse(url)
        return f"{p.scheme}://{p.netloc}/***"
    except Exception:
        return url[:30] + "***"


# ── CRUD ──────────────────────────────────────────────────────────────────────

@router.get("")
async def list_webhooks(
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(WebhookConfig)
        .where(WebhookConfig.tenant_id == user.tenant_id)
        .order_by(WebhookConfig.created_at.desc())
    )
    return [_serialize(w) for w in result.scalars().all()]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_webhook(
    body: WebhookCreate,
    user: UserContext = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    unknown = set(body.events) - SUPPORTED_EVENTS
    if unknown:
        raise HTTPException(status_code=422, detail=f"Unknown event types: {unknown}")

    secrets: dict = {"url": str(body.url)}
    if body.signing_secret:
        secrets["signing_secret"] = body.signing_secret

    webhook = WebhookConfig(
        id=str(uuid.uuid4()),
        tenant_id=user.tenant_id,
        name=body.name,
        provider=body.provider,
        events=body.events,
        secrets=secrets,
        created_by=user.email,
    )
    db.add(webhook)
    await db.commit()
    await db.refresh(webhook)
    return _serialize(webhook)


@router.get("/{webhook_id}")
async def get_webhook(
    webhook_id: str,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(WebhookConfig).where(
            WebhookConfig.id == webhook_id,
            WebhookConfig.tenant_id == user.tenant_id,
        )
    )
    webhook = result.scalar_one_or_none()
    if not webhook:
        raise HTTPException(status_code=404, detail="Webhook not found")
    return _serialize(webhook)


@router.patch("/{webhook_id}")
async def update_webhook(
    webhook_id: str,
    body: WebhookUpdate,
    user: UserContext = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(WebhookConfig).where(
            WebhookConfig.id == webhook_id,
            WebhookConfig.tenant_id == user.tenant_id,
        )
    )
    webhook = result.scalar_one_or_none()
    if not webhook:
        raise HTTPException(status_code=404, detail="Webhook not found")

    if body.name is not None:
        webhook.name = body.name
    if body.events is not None:
        unknown = set(body.events) - SUPPORTED_EVENTS
        if unknown:
            raise HTTPException(status_code=422, detail=f"Unknown event types: {unknown}")
        webhook.events = body.events
    if body.is_active is not None:
        webhook.is_active = body.is_active

    # Update secrets dict without overwriting unrelated keys
    if body.url is not None or body.signing_secret is not None:
        secrets = dict(webhook.secrets or {})
        if body.url is not None:
            secrets["url"] = str(body.url)
        if body.signing_secret is not None:
            secrets["signing_secret"] = body.signing_secret
        webhook.secrets = secrets

    await db.commit()
    await db.refresh(webhook)
    return _serialize(webhook)


@router.delete("/{webhook_id}", status_code=204)
async def delete_webhook(
    webhook_id: str,
    user: UserContext = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(WebhookConfig).where(
            WebhookConfig.id == webhook_id,
            WebhookConfig.tenant_id == user.tenant_id,
        )
    )
    webhook = result.scalar_one_or_none()
    if not webhook:
        raise HTTPException(status_code=404, detail="Webhook not found")
    await db.delete(webhook)
    await db.commit()


@router.post("/{webhook_id}/test")
async def test_webhook(
    webhook_id: str,
    user: UserContext = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(WebhookConfig).where(
            WebhookConfig.id == webhook_id,
            WebhookConfig.tenant_id == user.tenant_id,
        )
    )
    webhook = result.scalar_one_or_none()
    if not webhook:
        raise HTTPException(status_code=404, detail="Webhook not found")

    payload = {
        "event": "webhook_test",
        "tenant_id": user.tenant_id,
        "triggered_by": user.email,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    try:
        ok, status_code = await _dispatch(webhook, payload)
        return {"success": ok, "http_status": status_code}
    except Exception as exc:
        return {"success": False, "error": str(exc)}


# ── Delivery log endpoints ────────────────────────────────────────────────────

@router.get("/{webhook_id}/deliveries")
async def list_deliveries(
    webhook_id: str,
    limit: int = 50,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # Verify webhook belongs to tenant
    wh = await db.execute(
        select(WebhookConfig).where(
            WebhookConfig.id == webhook_id,
            WebhookConfig.tenant_id == user.tenant_id,
        )
    )
    if not wh.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Webhook not found")

    result = await db.execute(
        select(WebhookDeliveryLog)
        .where(WebhookDeliveryLog.webhook_id == webhook_id)
        .order_by(WebhookDeliveryLog.created_at.desc())
        .limit(min(limit, 200))
    )
    return [_serialize_log(lg) for lg in result.scalars().all()]


@router.get("/deliveries/failed")
async def list_failed_deliveries(
    limit: int = 50,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(WebhookDeliveryLog)
        .where(
            WebhookDeliveryLog.tenant_id == user.tenant_id,
            WebhookDeliveryLog.success == False,
        )
        .order_by(WebhookDeliveryLog.created_at.desc())
        .limit(min(limit, 200))
    )
    return [_serialize_log(lg) for lg in result.scalars().all()]


def _serialize_log(lg: WebhookDeliveryLog) -> dict:
    return {
        "id": lg.id,
        "webhook_id": lg.webhook_id,
        "event_type": lg.event_type,
        "http_status": lg.http_status,
        "duration_ms": lg.duration_ms,
        "success": lg.success,
        "error_detail": lg.error_detail,
        "payload_preview": lg.payload_preview,
        "created_at": lg.created_at.isoformat() if lg.created_at else None,
    }


# ── Dispatch helpers ──────────────────────────────────────────────────────────

async def dispatch_event(db: AsyncSession, tenant_id: str, event_type: str, payload: dict) -> None:
    """Fan-out an event using an already-open DB session."""
    import json as _json
    result = await db.execute(
        select(WebhookConfig).where(
            WebhookConfig.tenant_id == tenant_id,
            WebhookConfig.is_active == True,
        )
    )
    webhooks = result.scalars().all()
    for webhook in webhooks:
        if event_type not in (webhook.events or []):
            continue
        start = datetime.now(timezone.utc)
        http_status = None
        success = False
        error_detail = None
        try:
            success, http_status = await _dispatch(webhook, {"event": event_type, **payload})
        except Exception as exc:
            error_detail = str(exc)
        finally:
            duration_ms = int((datetime.now(timezone.utc) - start).total_seconds() * 1000)
            db.add(WebhookDeliveryLog(
                webhook_id=webhook.id,
                tenant_id=tenant_id,
                event_type=event_type,
                http_status=http_status,
                duration_ms=duration_ms,
                success=success,
                error_detail=error_detail,
                payload_preview=_json.dumps(payload)[:500],
            ))
        await db.flush()


async def fire_event(tenant_id: str, event_type: str, payload: dict) -> None:
    """Fire-and-forget wrapper: creates its own session, safe to call with asyncio.ensure_future()."""
    try:
        from app.db.database import AsyncSessionLocal
        async with AsyncSessionLocal() as db:
            await dispatch_event(db, tenant_id, event_type, payload)
    except Exception:
        pass


async def _dispatch(webhook: WebhookConfig, payload: dict) -> tuple[bool, int]:
    url = webhook.secrets.get("url", "")
    if not url:
        return False, 0

    body = _format_payload(webhook.provider, payload)
    headers = {"Content-Type": "application/json", "User-Agent": "AgentTrust-Webhooks/1.0"}

    signing_secret = webhook.secrets.get("signing_secret")
    if signing_secret:
        import json
        raw = json.dumps(body).encode()
        sig = hmac.new(signing_secret.encode(), raw, hashlib.sha256).hexdigest()
        headers["X-AgentTrust-Signature"] = f"sha256={sig}"

    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.post(url, json=body, headers=headers)
        return resp.is_success, resp.status_code


def _format_payload(provider: str, payload: dict) -> dict:
    if provider == "slack":
        return {
            "blocks": [
                {
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": f"*AgentTrust event:* `{payload.get('event', 'unknown')}`\n"
                                + "\n".join(f"• *{k}*: {v}" for k, v in payload.items() if k != "event"),
                    },
                }
            ]
        }
    if provider == "teams":
        return {
            "type": "message",
            "attachments": [
                {
                    "contentType": "application/vnd.microsoft.card.adaptive",
                    "content": {
                        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                        "type": "AdaptiveCard",
                        "version": "1.4",
                        "body": [
                            {"type": "TextBlock", "text": f"AgentTrust: {payload.get('event', 'unknown')}", "weight": "Bolder"},
                            *[
                                {"type": "TextBlock", "text": f"{k}: {v}"}
                                for k, v in payload.items() if k != "event"
                            ],
                        ],
                    },
                }
            ],
        }
    if provider == "pagerduty":
        return {
            "routing_key": "",  # caller sets via secrets["routing_key"] if needed
            "event_action": "trigger",
            "payload": {
                "summary": f"AgentTrust: {payload.get('event', 'unknown')}",
                "severity": "warning",
                "source": "agenttrust",
                "custom_details": payload,
            },
        }
    # generic — raw payload
    return payload
