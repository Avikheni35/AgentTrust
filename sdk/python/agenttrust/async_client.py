"""
AgentTrust Python SDK — asynchronous client.

Usage:
    import asyncio
    from agenttrust import AsyncAgentTrust

    async def main():
        async with AsyncAgentTrust("http://localhost:3000", email="user@acme.com", password="pass") as client:
            result = await client.query("What is the overtime policy?")
            print(result.answer)

    asyncio.run(main())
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
    _approval_task,
    _audit_event,
    _document,
    _query_result,
)


class AsyncAgentTrust:
    """
    Asynchronous AgentTrust client for use in async frameworks
    (FastAPI, asyncio scripts, Airflow async operators, etc.).

    Args:
        base_url:  Base URL of the AgentTrust instance.
        email:     Email for password authentication.
        password:  Password for authentication.
        token:     Pre-obtained JWT (skip login).
        timeout:   HTTP request timeout in seconds (default: 30).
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
        self._http: httpx.AsyncClient | None = None
        self._timeout = timeout

    def _client(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=self._timeout)
        return self._http

    # ── auth ──────────────────────────────────────────────────────────────────

    async def _login(self) -> None:
        resp = await self._client().post(
            f"{self._base}/api/auth/login",
            json={"email": self._email, "password": self._password},
        )
        if resp.status_code == 401:
            raise AuthError("Invalid credentials")
        resp.raise_for_status()
        data = resp.json()
        self._token = data["access_token"]
        self._expires_at = time.time() + 8 * 3600

    async def _ensure_token(self) -> str:
        if self._email and self._password and time.time() > self._expires_at - 300:
            try:
                resp = await self._client().post(
                    f"{self._base}/api/auth/refresh",
                    headers={"Authorization": f"Bearer {self._token}"},
                )
                if resp.is_success:
                    self._token = resp.json()["access_token"]
                    self._expires_at = time.time() + 8 * 3600
                else:
                    await self._login()
            except Exception:
                await self._login()
        if not self._token:
            raise AuthError("No valid token available")
        return self._token

    async def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {await self._ensure_token()}"}

    # ── HTTP helpers ──────────────────────────────────────────────────────────

    async def _get(self, path: str, **params: Any) -> Any:
        resp = await self._client().get(
            f"{self._base}/api{path}",
            headers=await self._headers(),
            params={k: v for k, v in params.items() if v is not None},
        )
        return _parse(resp)

    async def _post(self, path: str, body: dict | None = None) -> Any:
        resp = await self._client().post(
            f"{self._base}/api{path}",
            headers=await self._headers(),
            json=body,
        )
        return _parse(resp)

    async def _delete(self, path: str) -> None:
        resp = await self._client().delete(
            f"{self._base}/api{path}",
            headers=await self._headers(),
        )
        _parse(resp)

    # ── Query ─────────────────────────────────────────────────────────────────

    async def query(
        self,
        question: str,
        *,
        source_systems: list[str] | None = None,
        departments: list[str] | None = None,
        max_sources: int = 8,
        approved_task_id: str | None = None,
    ) -> QueryResult:
        """Ask a question. Raises ApprovalRequiredError when human approval is needed."""
        data = await self._post("/query", {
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

    async def list_documents(
        self,
        *,
        source_system: str | None = None,
        sensitivity: str | None = None,
        limit: int = 50,
    ) -> list[Document]:
        data = await self._get("/documents", source_system=source_system, sensitivity=sensitivity, limit=limit)
        return [_document(d) for d in data.get("documents", data if isinstance(data, list) else [])]

    async def upload_document(
        self,
        path: str | Path,
        *,
        source_system: str = "manual",
        sensitivity: str = "internal",
        department: str | None = None,
        region: str | None = None,
    ) -> Document:
        path = Path(path)
        if not path.exists():
            raise FileNotFoundError(f"File not found: {path}")
        mime, _ = mimetypes.guess_type(str(path))
        mime = mime or "application/octet-stream"
        with path.open("rb") as f:
            resp = await self._client().post(
                f"{self._base}/api/documents",
                headers=await self._headers(),
                data={
                    "source_system": source_system,
                    "sensitivity": sensitivity,
                    **({"department": department} if department else {}),
                    **({"region": region} if region else {}),
                },
                files={"file": (path.name, f, mime)},
            )
        return _document(_parse(resp))

    async def delete_document(self, document_id: str) -> None:
        await self._delete(f"/documents/{document_id}")

    # ── Approvals ─────────────────────────────────────────────────────────────

    async def list_approvals(self, *, status: str | None = None) -> list[ApprovalTask]:
        data = await self._get("/approvals", task_status=status)
        return [_approval_task(d) for d in data]

    async def my_approvals(self) -> list[ApprovalTask]:
        data = await self._get("/approvals/mine")
        return [_approval_task(d) for d in data]

    async def get_approval(self, task_id: str) -> ApprovalTask:
        return _approval_task(await self._get(f"/approvals/{task_id}"))

    async def approve(self, task_id: str, *, comment: str | None = None) -> dict:
        return await self._post(f"/approvals/{task_id}/decide", {"decision": "approve", "comment": comment})

    async def reject(self, task_id: str, *, comment: str | None = None) -> dict:
        return await self._post(f"/approvals/{task_id}/decide", {"decision": "reject", "comment": comment})

    async def escalate(self, task_id: str, *, comment: str | None = None) -> dict:
        return await self._post(f"/approvals/{task_id}/decide", {"decision": "escalate", "comment": comment})

    # ── Audit ──────────────────────────────────────────────────────────────────

    async def get_audit_log(
        self,
        *,
        event_type: str | None = None,
        user_id: str | None = None,
        limit: int = 100,
    ) -> list[AuditEvent]:
        data = await self._get("/audit", event_type=event_type, user_id=user_id, limit=limit)
        events = data.get("events", data if isinstance(data, list) else [])
        return [_audit_event(e) for e in events]

    # ── Convenience ───────────────────────────────────────────────────────────

    async def retry_after_approval(self, task_id: str, question: str, **kwargs) -> QueryResult:
        return await self.query(question, approved_task_id=task_id, **kwargs)

    async def close(self) -> None:
        if self._http:
            await self._http.aclose()
            self._http = None

    async def __aenter__(self) -> "AsyncAgentTrust":
        if not self._token:
            await self._login()
        return self

    async def __aexit__(self, *_) -> None:
        await self.close()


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


def _detail(resp: httpx.Response) -> str:
    try:
        return resp.json().get("detail", resp.text)
    except Exception:
        return resp.text
