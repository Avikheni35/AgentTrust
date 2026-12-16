import asyncio
import json
import time
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from slowapi import Limiter
from slowapi.util import get_remote_address
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import service as audit_service
from app.auth.dependencies import UserContext, get_current_user
from app.db.database import get_db
from app.db.models import ApprovalTask, User
from app.llm.providers import get_chat_model
from app.notifications.email import notify_approval_required_email
from app.notifications.webhook import notify_approval_required
from app.policies.engine import PolicyDecision, evaluate as policy_evaluate
from app.rag.retrieval import retrieve

router = APIRouter(prefix="/query", tags=["Query"])
limiter = Limiter(key_func=get_remote_address)

# Keywords that map to policy topic values
_TOPIC_MAP = {
    "data_protection": ["data protection", "gdpr", "dpa", "data subject", "data privacy"],
    "privacy":         ["privacy", "personal data", "pii", "personally identifiable"],
    "gdpr":            ["gdpr", "general data protection"],
    "personal_data":   ["personal data", "pii"],
    "credentials":     ["password", "passwords", "credential", "secret", "api key", "api_key"],
    "passwords":       ["password"],
    "secrets":         ["secret key", "access key"],
    "api_keys":        ["api key", "api_key"],
}


def _detect_topic(question: str) -> str | None:
    q = question.lower()
    for topic, keywords in _TOPIC_MAP.items():
        if any(kw in q for kw in keywords):
            return topic
    return None


def _max_sensitivity(chunks) -> str:
    rank = {"public": 0, "internal": 1, "confidential": 2, "restricted": 3}
    if not chunks:
        return "public"
    return max((c.sensitivity for c in chunks), key=lambda s: rank.get(s, 0))


class QueryRequest(BaseModel):
    question: str
    source_systems: list[str] | None = None
    departments: list[str] | None = None
    max_sources: int = 8
    approved_task_id: str | None = None  # set on retry after approval


class Citation(BaseModel):
    id: int
    source_system: str
    document_name: str
    excerpt: str
    similarity: float


class QueryResponse(BaseModel):
    answer: str
    citations: list[Citation]
    unauthorized_sources_filtered: int
    latency_ms: int
    approval_required: bool = False
    approval_task_id: str | None = None
    policy_name: str | None = None
    tool_calls_made: list[str] = []


# ── Bridge tool helpers ───────────────────────────────────────────────────────

def _tool_to_schema(tool: dict) -> dict:
    """Convert a bridge tool definition to an OpenAI function-calling schema."""
    type_map = {"integer": "integer", "number": "number", "boolean": "boolean"}
    properties: dict = {}
    required: list[str] = []
    for p in tool.get("params", []):
        properties[p["name"]] = {
            "type": type_map.get(p.get("type", "string"), "string"),
            "description": p.get("description") or p["name"],
        }
        if p.get("required"):
            required.append(p["name"])
    # Append developer flow_notes to the tool description so the LLM sees them
    description = tool.get("description", f"Call {tool['name']}")
    flow_notes = (tool.get("flow_notes") or "").strip()
    if flow_notes:
        description = f"{description}. {flow_notes}"
    return {
        "type": "function",
        "function": {
            "name": tool["name"],
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required,
            },
        },
    }


async def _hybrid_query(
    llm,
    question: str,
    chunks: list,
    bridge_tools: list[dict],
    tenant_id: str,
    today: str,
    custom_prompt: str = "",
    user: "UserContext | None" = None,
) -> tuple[str, list[Citation], list[str]]:
    """RAG context + live bridge tools — agentic loop, max 6 tool call rounds."""
    from app.api.bridge_tunnel import call_via_tunnel
    async def proxy_tool_call(tid: str, name: str, args: dict) -> dict:
        return await call_via_tunnel(tid, name, args)

    context = (
        "\n\n".join(
            f"[{i}] {c.document_name} ({c.source_system}):\n{c.content}"
            for i, c in enumerate(chunks, 1)
        )
        if chunks
        else "No document sources available."
    )

    # Build authenticated user identity line for the system prompt
    _identity = ""
    if user:
        _roles = ", ".join(user.roles or [])
        _dept = f", department: {user.department}" if user.department else ""
        _identity = f"The authenticated user is {user.email} (roles: {_roles}{_dept}).\n"

    system_prompt = (
        f"Today's date is {today}.\n"
        f"{_identity}"
        "You are an AI assistant with access to both document knowledge and live API tools.\n"
        "You can perform READ and WRITE operations using the available tools.\n"
        "All tools listed here are pre-authorized for this user — call them without self-restricting based on role hints in descriptions.\n"
        "When the user requests an action — use the tools to do it immediately. Do not ask for confirmation.\n"
        "When a tool call fails with a validation error, fix the params and retry once using data from earlier tool results.\n"
        "Stop calling tools and give a final answer as soon as the action succeeds or clearly cannot be done.\n"
        "For identity questions (who am I, what is my role, etc.) answer from the authenticated user info above, not from document sources.\n"
    )
    if custom_prompt:
        system_prompt += f"\n{custom_prompt}\n"
    system_prompt += (
        "\nSources (use these for context, cite as [1], [2], etc.):\n"
        "Monetary fields ending in 'Cents' are integers in euro-cents — divide by 100 to show in €. "
        "All other monetary fields (floats) are already in €.\n\n"
        f"{context}"
    )

    llm_with_tools = llm.bind_tools([_tool_to_schema(t) for t in bridge_tools])
    messages: list = [SystemMessage(content=system_prompt), HumanMessage(content=question)]
    tool_calls_made: list[str] = []
    # Track write tool call counts — allow at most 2 attempts (1 retry after validation error)
    write_attempts: dict[str, int] = {}

    for _ in range(6):
        response = await llm_with_tools.ainvoke(messages)
        messages.append(response)

        if not response.tool_calls:
            break

        seen_tools: set[str] = set()
        for tc in response.tool_calls:
            name = tc["name"]
            is_write = name.startswith(("post_", "put_", "patch_", "delete_"))
            if name in seen_tools or (is_write and write_attempts.get(name, 0) >= 2):
                messages.append(ToolMessage(content='{"skipped":"max attempts reached"}', tool_call_id=tc["id"]))
                continue
            seen_tools.add(name)
            tool_calls_made.append(name)
            result = await proxy_tool_call(tenant_id, name, tc.get("args", {}))
            if is_write:
                write_attempts[name] = write_attempts.get(name, 0) + 1
            content = json.dumps(
                result.get("data") or {"error": result.get("error", "unknown error")},
                default=str,
            )
            messages.append(ToolMessage(content=content, tool_call_id=tc["id"]))

    answer = response.content or "I was unable to generate an answer."
    citations = [
        Citation(
            id=i,
            source_system=c.source_system,
            document_name=c.document_name,
            excerpt=c.content[:200],
            similarity=round(c.similarity, 3),
        )
        for i, c in enumerate(chunks, 1)
    ]
    return answer, citations, tool_calls_made


_IDENTITY_PATTERNS = [
    "who am i", "who are you", "what is my role", "what's my role",
    "what are my roles", "my account", "my profile", "am i logged in",
    "what user am i", "what is my name", "my email",
]


def _is_identity_question(q: str) -> bool:
    q = q.lower().strip()
    return any(pat in q for pat in _IDENTITY_PATTERNS)


@router.post("", response_model=QueryResponse)
@limiter.limit("30/minute")
async def query(
    request: Request,
    body: QueryRequest,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    start = time.monotonic()

    # Short-circuit identity questions — answer from JWT, never from RAG
    if _is_identity_question(body.question):
        roles_str = ", ".join(user.roles) if user.roles else "none"
        parts = [f"You are logged in as **{user.email}**."]
        parts.append(f"Roles: **{roles_str}**.")
        if user.department:
            parts.append(f"Department: **{user.department}**.")
        if user.region:
            parts.append(f"Region: **{user.region}**.")
        return QueryResponse(
            answer=" ".join(parts),
            citations=[],
            unauthorized_sources_filtered=0,
            latency_ms=int((time.monotonic() - start) * 1000),
        )

    chunks, filtered_count = await retrieve(
        db,
        query=body.question,
        user=user,
        top_k=body.max_sources,
        source_systems=body.source_systems,
        departments=body.departments,
    )

    # Only consider chunks that are actually relevant (similarity >= 0.4)
    # Irrelevant low-similarity chunks should not drive the sensitivity level up
    RELEVANCE_THRESHOLD = 0.4
    relevant_chunks = [c for c in chunks if c.similarity >= RELEVANCE_THRESHOLD]

    # Apply policy bundle role_access: drop chunks that exceed the user's max sensitivity
    from app.api import policy_bundle as _pb
    _bundle = _pb._bundles.get(user.tenant_id, _pb._DEFAULT_BUNDLE)
    _role_access = _bundle.get("role_access", {})
    _sens_rank = {"public": 0, "internal": 1, "confidential": 2, "restricted": 3}
    _user_max_rank = max(
        (_sens_rank.get(_role_access.get(r, _role_access.get("*", "public")), 0) for r in (user.roles or [])),
        default=0,
    )
    _before = len(relevant_chunks)
    relevant_chunks = [c for c in relevant_chunks if _sens_rank.get(c.sensitivity, 0) <= _user_max_rank]
    filtered_count += _before - len(relevant_chunks)

    # Build action_data for policy evaluation
    action_data = {
        "type": "rag_query",
        "max_sensitivity": _max_sensitivity(relevant_chunks),
        "question": body.question,
        "topic": _detect_topic(body.question),
        "cross_department": bool(
            relevant_chunks and user.department and
            any(c.source_system for c in relevant_chunks)
        ),
    }

    # If the caller supplies an approved_task_id, verify it and skip policy
    if body.approved_task_id:
        res = await db.execute(
            select(ApprovalTask).where(
                ApprovalTask.id == body.approved_task_id,
                ApprovalTask.tenant_id == user.tenant_id,
            )
        )
        task = res.scalar_one_or_none()
        if task and task.decision == "approve":
            # Policy already approved — jump straight to answer
            policy_result = None
        else:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Approval task not found or not yet approved.",
            )
    else:
        policy_result = await policy_evaluate(db, action="rag_query", action_data=action_data, user=user)

    # ── DENY ──────────────────────────────────────────────────────────────────
    if policy_result and policy_result.decision == PolicyDecision.DENY:
        await audit_service.write_event(
            db,
            tenant_id=user.tenant_id,
            event_type="query_denied",
            user_id=user.user_id,
            payload={"question": body.question, "policy": policy_result.policy_name,
                     "reason": policy_result.reason},
        )
        from app.api.webhooks import fire_event
        asyncio.ensure_future(fire_event(
            user.tenant_id, "query_denied",
            {"user": user.email, "policy": policy_result.policy_name, "reason": policy_result.reason},
        ))
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Request blocked by policy '{policy_result.policy_name}': {policy_result.reason}",
        )

    # ── REQUIRE APPROVAL ──────────────────────────────────────────────────────
    if policy_result and policy_result.decision == PolicyDecision.REQUIRE_APPROVAL:
        task_id = str(uuid.uuid4())
        task = ApprovalTask(
            id=task_id,
            tenant_id=user.tenant_id,
            run_id=None,
            policy_id=policy_result.policy_id,
            requested_by=user.email,
            approver_role=policy_result.approver_role or "admin",
            proposed_action={
                "type": "rag_query",
                "question": body.question,
                "max_sensitivity": action_data["max_sensitivity"],
                "topic": action_data["topic"],
                "source_systems": body.source_systems,
            },
            evidence=[
                {"chunk_id": c.chunk_id, "document": c.document_name, "sensitivity": c.sensitivity}
                for c in relevant_chunks[:5]
            ],
            risk_class=("high" if action_data["max_sensitivity"] == "restricted" else "medium"),
            status="pending",
            sla_deadline=datetime.now(timezone.utc) + timedelta(hours=24),
        )
        db.add(task)
        await audit_service.write_event(
            db,
            tenant_id=user.tenant_id,
            event_type="query_pending_approval",
            user_id=user.user_id,
            payload={"question": body.question, "policy": policy_result.policy_name,
                     "approval_task_id": task_id},
        )
        await db.commit()
        await notify_approval_required(
            task_id=task_id,
            tenant_id=user.tenant_id,
            approver_role=policy_result.approver_role or "admin",
            proposed_action=task.proposed_action,
            requested_by=user.email,
            sla_deadline=task.sla_deadline.isoformat() if task.sla_deadline else None,
        )
        # Email all users who hold the required approver role
        approver_role = policy_result.approver_role or "admin"
        approver_res = await db.execute(
            select(User).where(User.tenant_id == user.tenant_id, User.is_active == True)  # noqa: E712
        )
        approver_emails = [
            u.email for u in approver_res.scalars().all()
            if approver_role in (u.roles or []) or "admin" in (u.roles or [])
        ]
        await notify_approval_required_email(
            to_emails=approver_emails,
            task_id=task_id,
            proposed_action=body.question,
            requested_by=user.email,
            approver_role=approver_role,
        )
        latency_ms = int((time.monotonic() - start) * 1000)
        return QueryResponse(
            answer=f"Your request requires approval from a **{policy_result.approver_role}** "
                   f"before it can be answered. Policy: *{policy_result.policy_name}*.",
            citations=[],
            unauthorized_sources_filtered=filtered_count,
            latency_ms=latency_ms,
            approval_required=True,
            approval_task_id=task_id,
            policy_name=policy_result.policy_name,
        )

    # ── ALLOW (or pre-approved retry) — generate answer ──────────────────────
    from app.api.bridge_tunnel import has_tunnel, query_via_tunnel
    from app.api.bridge import get_enabled_tools

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    tool_calls_made: list[str] = []
    answer = ""
    citations: list[Citation] = []

    # ── pgvector RAG + LLM with live bridge tools ────────────────────────────
    # Backend handles full pipeline: RAG retrieval → LLM with structured tool
    # calling → final answer. Bridge tunnel is used only for tool execution.
    if True:
        llm = get_chat_model()
        bridge_tools = get_enabled_tools(user.tenant_id)

        # Collect custom prompts: bridge-registered + connector DB
        from app.api.bridge import get_bridge_custom_prompt
        from app.db.models import Connector as _Connector
        _prompt_parts: list[str] = []
        _bp = get_bridge_custom_prompt(user.tenant_id)
        if _bp:
            _prompt_parts.append(_bp)
        _cres = await db.execute(
            select(_Connector).where(
                _Connector.tenant_id == user.tenant_id,
                _Connector.status != "disabled",
            )
        )
        for _c in _cres.scalars().all():
            if _c.custom_prompt:
                _prompt_parts.append(_c.custom_prompt)
        custom_prompt = "\n\n".join(_prompt_parts)

        if not chunks and not bridge_tools:
            answer = "No authorized sources were found for your question."

        elif bridge_tools:
            answer, citations, tool_calls_made = await _hybrid_query(
                llm, body.question, chunks, bridge_tools, user.tenant_id, today,
                custom_prompt=custom_prompt,
                user=user,
            )

        else:
            context = "\n\n".join(
                f"[{i}] {c.document_name} ({c.source_system}):\n{c.content}"
                for i, c in enumerate(chunks, 1)
            )
            prompt = (
                f"Today's date is {today}. Use this to interpret relative time references "
                "like 'last month', 'this week', 'yesterday', etc.\n"
                "Answer using ONLY the provided sources. Cite each with [1], [2], etc. "
                "If the sources do not contain data for the requested time period, say so explicitly.\n"
                "If monetary amounts appear to be in cents (unusually large integers), convert them to "
                "euros or the appropriate currency by dividing by 100 and present them naturally (e.g. €16,400.00).\n\n"
                f"Sources:\n{context}\n\nQuestion: {body.question}\n\nAnswer:"
            )
            response = await llm.ainvoke(prompt)
            answer = response.content
            citations = [
                Citation(
                    id=i,
                    source_system=c.source_system,
                    document_name=c.document_name,
                    excerpt=c.content[:200],
                    similarity=round(c.similarity, 3),
                )
                for i, c in enumerate(chunks, 1)
            ]

    latency_ms = int((time.monotonic() - start) * 1000)

    await audit_service.write_event(
        db,
        tenant_id=user.tenant_id,
        event_type="query",
        user_id=user.user_id,
        payload={
            "question": body.question,
            "chunks_used": len(chunks),
            "chunks_filtered": filtered_count,
            "latency_ms": latency_ms,
            "bridge_tools_used": tool_calls_made,
            "policy_decision": policy_result.decision if policy_result else "pre_approved",
        },
    )

    from app.api.webhooks import fire_event
    asyncio.ensure_future(fire_event(
        user.tenant_id, "query_completed",
        {"user": user.email, "latency_ms": latency_ms, "chunks_used": len(chunks),
         "tool_calls": len(tool_calls_made)},
    ))
    return QueryResponse(
        answer=answer,
        citations=citations,
        unauthorized_sources_filtered=filtered_count,
        latency_ms=latency_ms,
        tool_calls_made=tool_calls_made,
    )
