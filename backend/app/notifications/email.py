"""
Async email notifications for approval events.

Requires SMTP config in .env:
  SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, SMTP_FROM
  SMTP_TLS=true, SMTP_STARTTLS=true

Leave SMTP_HOST empty to disable email (falls back to webhook-only).
"""
import asyncio
import logging
import smtplib
import ssl
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from app.config import settings

log = logging.getLogger(__name__)


def _build_message(to: str, subject: str, html: str, text: str) -> MIMEMultipart:
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = settings.smtp_from
    msg["To"] = to
    msg.attach(MIMEText(text, "plain"))
    msg.attach(MIMEText(html, "html"))
    return msg


def _send_sync(to: str, msg: MIMEMultipart) -> None:
    host = settings.smtp_host
    port = settings.smtp_port
    if settings.smtp_tls and not settings.smtp_starttls:
        # Implicit TLS (port 465)
        ctx = ssl.create_default_context()
        with smtplib.SMTP_SSL(host, port, context=ctx) as smtp:
            if settings.smtp_user:
                smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.send_message(msg, to_addrs=[to])
    else:
        # STARTTLS (port 587) or plain (port 25)
        with smtplib.SMTP(host, port) as smtp:
            if settings.smtp_tls and settings.smtp_starttls:
                smtp.starttls(context=ssl.create_default_context())
            if settings.smtp_user:
                smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.send_message(msg, to_addrs=[to])


async def _send(to: str, subject: str, html: str, text: str) -> None:
    if not settings.smtp_host:
        return
    msg = _build_message(to, subject, html, text)
    try:
        await asyncio.to_thread(_send_sync, to, msg)
    except Exception as exc:  # noqa: BLE001
        log.warning("Email send failed to %s: %s", to, exc)


# ── Public API ─────────────────────────────────────────────────────────────────

async def notify_approval_required_email(
    to_emails: list[str],
    task_id: str,
    proposed_action: str,
    requested_by: str,
    approver_role: str,
    frontend_url: str | None = None,
) -> None:
    """Email every approver that a task is waiting for their decision."""
    if not to_emails or not settings.smtp_host:
        return

    action_url = f"{frontend_url or settings.frontend_url}/approvals/{task_id}"

    subject = f"[AgentTrust] Approval required — {proposed_action}"
    text = (
        f"An AI agent action requires your approval.\n\n"
        f"Action: {proposed_action}\n"
        f"Requested by: {requested_by}\n"
        f"Required role: {approver_role}\n\n"
        f"Review and decide: {action_url}"
    )
    html = f"""
    <html><body style="font-family:sans-serif;color:#1f2937;max-width:560px">
      <h2 style="color:#d97706">⏳ Approval required</h2>
      <p>An AI agent action is waiting for your decision.</p>
      <table style="border-collapse:collapse;width:100%">
        <tr><td style="padding:6px 0;color:#6b7280">Action</td>
            <td style="padding:6px 0"><strong>{proposed_action}</strong></td></tr>
        <tr><td style="padding:6px 0;color:#6b7280">Requested by</td>
            <td style="padding:6px 0">{requested_by}</td></tr>
        <tr><td style="padding:6px 0;color:#6b7280">Required role</td>
            <td style="padding:6px 0">{approver_role}</td></tr>
      </table>
      <p style="margin-top:24px">
        <a href="{action_url}"
           style="background:#2563eb;color:#fff;padding:10px 20px;
                  border-radius:6px;text-decoration:none;font-weight:600">
          Review &amp; decide →
        </a>
      </p>
      <p style="font-size:12px;color:#9ca3af;margin-top:32px">
        Task ID: {task_id} · AgentTrust
      </p>
    </body></html>
    """

    tasks = [_send(addr, subject, html, text) for addr in to_emails]
    await asyncio.gather(*tasks)


async def notify_approval_decided_email(
    to_email: str,
    task_id: str,
    proposed_action: str,
    decision: str,
    decided_by: str,
    comment: str | None = None,
) -> None:
    """Email the original requester when a decision has been made."""
    if not to_email or not settings.smtp_host:
        return

    emoji = "✅" if decision == "approved" else "❌"
    subject = f"[AgentTrust] Action {decision} — {proposed_action}"
    comment_line = f"\nComment: {comment}" if comment else ""
    text = (
        f"Your AI agent action has been {decision}.\n\n"
        f"Action: {proposed_action}\n"
        f"Decision: {decision}{comment_line}\n"
        f"Decided by: {decided_by}\n\n"
        f"Task ID: {task_id}"
    )
    html = f"""
    <html><body style="font-family:sans-serif;color:#1f2937;max-width:560px">
      <h2>{emoji} Action {decision}</h2>
      <p>Your AI agent action request has been reviewed.</p>
      <table style="border-collapse:collapse;width:100%">
        <tr><td style="padding:6px 0;color:#6b7280">Action</td>
            <td style="padding:6px 0"><strong>{proposed_action}</strong></td></tr>
        <tr><td style="padding:6px 0;color:#6b7280">Decision</td>
            <td style="padding:6px 0"><strong>{decision}</strong></td></tr>
        {"<tr><td style='padding:6px 0;color:#6b7280'>Comment</td>" +
         f"<td style='padding:6px 0'>{comment}</td></tr>" if comment else ""}
        <tr><td style="padding:6px 0;color:#6b7280">Decided by</td>
            <td style="padding:6px 0">{decided_by}</td></tr>
      </table>
      <p style="font-size:12px;color:#9ca3af;margin-top:32px">
        Task ID: {task_id} · AgentTrust
      </p>
    </body></html>
    """
    await _send(to_email, subject, html, text)
