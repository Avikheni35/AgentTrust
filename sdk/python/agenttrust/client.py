"""
AgentTrust Python SDK — synchronous client.

Quickstart:
    from agenttrust import AgentTrust

    client = AgentTrust("http://localhost:3000", email="user@acme.com", password="pass")
    result = client.query("What is the overtime policy?")
    print(result.answer)
    for c in result.citations:
        print(f"  [{c.id}] {c.document_name} ({c.similarity:.0%})")
"""
from __future__ import annotations

import mimetypes
import time
from pathlib import Path
from typing import Any

import httpx

from .exceptions import (
    AgentTrustError,
    ApprovalRequiredError,
    AuthError,
    NotFoundError,
    PolicyDeniedError,
    ServerError,
)
from .models import (
    ApprovalTask,
    AuditEvent,
    Document,
    QueryResult,
    User,
    _approval_task,
    _audit_event,
    _document,
    _query_result,
)


class AgentTrust:
    """
    Synchronous AgentTrust client.

    Args:
        base_url:  Base URL of the AgentTrust instance, e.g. "http://localhost:3000"
        email:     Email address for password authentication.
        password:  Password for authentication.
        token:     Pre-obtained JWT (skip login; useful in CI/automation).
        timeout:   HTTP request timeout in seconds (default: 30).

    Supply either (email + password) or token — not both.
    Token auto-refresh is handled transparently when using email/password.
    """

    def __init__(
        self,
        base_url: str,
        *,
        email: str | None = None,
        password: str | None = None,
        token: str | None = None,
        timeout: float = 30,
    ):
        if not token and not (email and password):
            raise ValueError("Provide either token= or both email= and password=")
        self._base = base_url.rstrip("/")
        self._email = email
        self._password = password
        self._token = token
        self._expires_at: float = 0.0
        self._http = httpx.Client(timeout=timeout)

        if not token:
            self._login()

    # ── auth ──────────────────────────────────────────────────────────────────

    def _login(self) -> None:
        resp = self._http.post(
            f"{self._base}/api/auth/login",
            json={"email": self._email, "password": self._password},
        )
        if resp.status_code == 401:
            raise AuthError("Invalid credentials")
        resp.raise_for_status()
        data = resp.json()
        self._token = data["access_token"]
        self._expires_at = time.time() + 8 * 3600  # default 8h; refresh 5 min early

    def _ensure_token(self) -> str:
        if self._email and self._password and time.time() > self._expires_at - 300:
            try:
                # Try silent refresh first
                resp = self._http.post(
                    f"{self._base}/api/auth/refresh",
                    headers={"Authorization": f"Bearer {self._token}"},
                )
                if resp.is_success:
                    self._token = resp.json()["access_token"]
                    self._expires_at = time.time() + 8 * 3600
                else:
                    self._login()
            except Exception:
                self._login()
        if not self._token:
            raise AuthError("No valid token available")
        return self._token

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._ensure_token()}"}

    # ── HTTP helpers ──────────────────────────────────────────────────────────

    def _get(self, path: str, **params: Any) -> Any:
        resp = self._http.get(
            f"{self._base}/api{path}",
            headers=self._headers(),
            params={k: v for k, v in params.items() if v is not None},
        )
        return self._parse(resp)

    def _post(self, path: str, body: dict | None = None) -> Any:
        resp = self._http.post(
            f"{self._base}/api{path}",
            headers=self._headers(),
            json=body,
        )
        return self._parse(resp)

    def _delete(self, path: str) -> None:
        resp = self._http.delete(f"{self._base}/api{path}", headers=self._headers())
        self._parse(resp)

    @staticmethod
    def _parse(resp: httpx.Response) -> Any:
        if resp.status_code == 401:
            raise AuthError("Unauthorized — token may have expired")
        if resp.status_code == 403:
            detail = _detail(resp)
            raise PolicyDeniedError(detail)
        if resp.status_code == 404:
            raise NotFoundError(_detail(resp))
        if resp.status_code >= 500:
            raise ServerError(_detail(resp), resp.status_code)
        if not resp.is_success:
            raise AgentTrustError(f"HTTP {resp.status_code}: {_detail(resp)}")
        if resp.status_code == 204 or not resp.content:
            return None
        return resp.json()

    # ── Query ─────────────────────────────────────────────────────────────────

    def query(
        self,
        question: str,
        *,
        source_systems: list[str] | None = None,
        departments: list[str] | None = None,
        max_sources: int = 8,
        approved_task_id: str | None = None,
    ) -> QueryResult:
        """
        Ask a question. Answers come only from documents the user is authorised to see.

        Raises:
            ApprovalRequiredError  — when a policy requires human approval first.
            PolicyDeniedError      — when the query is blocked outright.
        """
        data = self._post("/query", {
            "question": question,
            "source_systems": source_systems,
            "departments": departments,
            "max_sources": max_sources,
            "approved_task_id": approved_task_id,
        })
        result = _query_result(data)
        if result.approval_required:
            raise ApprovalRequiredError(
                result.answer,
                task_id=result.approval_task_id or "",
                policy_name=result.policy_name,
            )
        return result

    # ── Documents ─────────────────────────────────────────────────────────────

    def list_documents(
        self,
        *,
        source_system: str | None = None,
        sensitivity: str | None = None,
        limit: int = 50,
    ) -> list[Document]:
        """List indexed documents, optionally filtered."""
        data = self._get("/documents", source_system=source_system, sensitivity=sensitivity, limit=limit)
        return [_document(d) for d in data.get("documents", data if isinstance(data, list) else [])]

    def upload_document(
        self,
        path: str | Path,
        *,
        source_system: str = "manual",
        sensitivity: str = "internal",
        department: str | None = None,
        region: str | None = None,
    ) -> Document:
        """Upload and index a document file (PDF, DOCX, TXT, etc.)."""
        path = Path(path)
        if not path.exists():
            raise FileNotFoundError(f"File not found: {path}")
        mime, _ = mimetypes.guess_type(str(path))
        mime = mime or "application/octet-stream"
        with path.open("rb") as f:
            resp = self._http.post(
                f"{self._base}/api/documents",
                headers=self._headers(),
                data={
                    "source_system": source_system,
                    "sensitivity": sensitivity,
                    **({"department": department} if department else {}),
                    **({"region": region} if region else {}),
                },
                files={"file": (path.name, f, mime)},
            )
        return _document(self._parse(resp))

    def delete_document(self, document_id: str) -> None:
        """Delete a document and all its chunks from the index."""
        self._delete(f"/documents/{document_id}")

    # ── Approvals ─────────────────────────────────────────────────────────────

    def list_approvals(self, *, status: str | None = None) -> list[ApprovalTask]:
        """
        List approval tasks visible to this user.
        Admins see all; other roles see only tasks they can decide.
        """
        data = self._get("/approvals", task_status=status)
        return [_approval_task(d) for d in data]

    def my_approvals(self) -> list[ApprovalTask]:
        """List approval tasks submitted by the current user."""
        data = self._get("/approvals/mine")
        return [_approval_task(d) for d in data]

    def get_approval(self, task_id: str) -> ApprovalTask:
        """Get a single approval task by ID."""
        return _approval_task(self._get(f"/approvals/{task_id}"))

    def approve(self, task_id: str, *, comment: str | None = None) -> dict:
        """Approve a pending task."""
        return self._post(f"/approvals/{task_id}/decide", {"decision": "approve", "comment": comment})

    def reject(self, task_id: str, *, comment: str | None = None) -> dict:
        """Reject a pending task."""
        return self._post(f"/approvals/{task_id}/decide", {"decision": "reject", "comment": comment})

    def escalate(self, task_id: str, *, comment: str | None = None) -> dict:
        """Escalate a pending task to the next approver tier."""
        return self._post(f"/approvals/{task_id}/decide", {"decision": "escalate", "comment": comment})

    # ── Audit ──────────────────────────────────────────────────────────────────

    def get_audit_log(
        self,
        *,
        event_type: str | None = None,
        user_id: str | None = None,
        limit: int = 100,
    ) -> list[AuditEvent]:
        """Fetch the tamper-evident audit log (admin only)."""
        data = self._get("/audit", event_type=event_type, user_id=user_id, limit=limit)
        events = data.get("events", data if isinstance(data, list) else [])
        return [_audit_event(e) for e in events]

    # ── Convenience ───────────────────────────────────────────────────────────

    def retry_after_approval(self, task_id: str, question: str, **kwargs) -> QueryResult:
        """
        Re-run a previously blocked query after it has been approved.

        Equivalent to: client.query(question, approved_task_id=task_id)
        """
        return self.query(question, approved_task_id=task_id, **kwargs)

    def close(self) -> None:
        """Close the underlying HTTP connection pool."""
        self._http.close()

    def __enter__(self) -> "AgentTrust":
        return self

    def __exit__(self, *_) -> None:
        self.close()


def _detail(resp: httpx.Response) -> str:
    try:
        return resp.json().get("detail", resp.text)
    except Exception:
        return resp.text
