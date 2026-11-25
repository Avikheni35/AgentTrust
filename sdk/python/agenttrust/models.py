"""Response models returned by the AgentTrust client."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Citation:
    id: int
    source_system: str
    document_name: str
    excerpt: str
    similarity: float


@dataclass
class QueryResult:
    answer: str
    citations: list[Citation]
    unauthorized_sources_filtered: int
    latency_ms: int
    approval_required: bool = False
    approval_task_id: str | None = None
    policy_name: str | None = None
    tool_calls_made: list[str] = field(default_factory=list)


@dataclass
class Document:
    id: str
    name: str
    source_system: str
    sensitivity: str
    chunk_count: int
    indexed_at: str | None = None
    created_at: str = ""


@dataclass
class ApprovalTask:
    id: str
    status: str
    approver_role: str
    proposed_action: dict[str, Any]
    risk_class: str
    requested_by: str | None
    decision: str | None
    decided_by: str | None
    comment: str | None
    sla_deadline: str | None
    created_at: str
    decided_at: str | None


@dataclass
class AuditEvent:
    id: str
    event_type: str
    user_id: str | None
    payload: dict[str, Any]
    created_at: str


@dataclass
class User:
    id: str
    email: str
    roles: list[str]
    department: str | None
    region: str | None
    is_active: bool
    tenant_id: str


def _citation(d: dict) -> Citation:
    return Citation(
        id=d["id"],
        source_system=d["source_system"],
        document_name=d["document_name"],
        excerpt=d["excerpt"],
        similarity=d["similarity"],
    )


def _query_result(d: dict) -> QueryResult:
    return QueryResult(
        answer=d["answer"],
        citations=[_citation(c) for c in d.get("citations", [])],
        unauthorized_sources_filtered=d.get("unauthorized_sources_filtered", 0),
        latency_ms=d.get("latency_ms", 0),
        approval_required=d.get("approval_required", False),
        approval_task_id=d.get("approval_task_id"),
        policy_name=d.get("policy_name"),
        tool_calls_made=d.get("tool_calls_made", []),
    )


def _approval_task(d: dict) -> ApprovalTask:
    return ApprovalTask(
        id=d["id"],
        status=d["status"],
        approver_role=d.get("approver_role", ""),
        proposed_action=d.get("proposed_action", {}),
        risk_class=d.get("risk_class", "medium"),
        requested_by=d.get("requested_by"),
        decision=d.get("decision"),
        decided_by=d.get("decided_by"),
        comment=d.get("comment"),
        sla_deadline=d.get("sla_deadline"),
        created_at=d.get("created_at", ""),
        decided_at=d.get("decided_at"),
    )


def _document(d: dict) -> Document:
    return Document(
        id=d["id"],
        name=d["name"],
        source_system=d["source_system"],
        sensitivity=d.get("sensitivity", "internal"),
        chunk_count=d.get("chunk_count", 0),
        indexed_at=d.get("indexed_at"),
        created_at=d.get("created_at", ""),
    )


def _audit_event(d: dict) -> AuditEvent:
    return AuditEvent(
        id=d["id"],
        event_type=d["event_type"],
        user_id=d.get("user_id"),
        payload=d.get("payload", {}),
        created_at=d.get("created_at", ""),
    )
