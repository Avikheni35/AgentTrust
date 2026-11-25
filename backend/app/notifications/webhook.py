"""
Outbound webhook notifications for approval events.

Set APPROVAL_WEBHOOK_URL in .env to enable. The URL receives POST requests
with a JSON payload. If unset, notifications are silently skipped.

Payload shape:
  approval_required : { event, task_id, tenant_id, approver_role,
                        proposed_action, requested_by, sla_deadline }
  approval_decided  : { event, task_id, tenant_id, decision,
                        decided_by, requested_by, comment }
"""
import httpx
import structlog

from app.config import settings

log = structlog.get_logger()


async def _post(payload: dict) -> None:
    if not settings.approval_webhook_url:
        return
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            resp = await client.post(
                settings.approval_webhook_url,
                json=payload,
                headers={"Content-Type": "application/json"},
            )
            if resp.status_code >= 400:
                log.warning("webhook_non_2xx", status=resp.status_code, event=payload.get("event"))
    except Exception as exc:
        log.warning("webhook_failed", event=payload.get("event"), error=str(exc))


async def notify_approval_required(
    task_id: str,
    tenant_id: str,
    approver_role: str,
    proposed_action: dict,
    requested_by: str,
    sla_deadline: str | None = None,
) -> None:
    await _post({
        "event": "approval_required",
        "task_id": task_id,
        "tenant_id": tenant_id,
        "approver_role": approver_role,
        "proposed_action": proposed_action,
        "requested_by": requested_by,
        "sla_deadline": sla_deadline,
    })


async def notify_approval_decided(
    task_id: str,
    tenant_id: str,
    decision: str,
    decided_by: str,
    requested_by: str | None,
    comment: str | None = None,
) -> None:
    await _post({
        "event": "approval_decided",
        "task_id": task_id,
        "tenant_id": tenant_id,
        "decision": decision,
        "decided_by": decided_by,
        "requested_by": requested_by,
        "comment": comment,
    })
