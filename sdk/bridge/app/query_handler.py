"""
Main local query pipeline.
RAG → tool selection → policy check → execute → answer
Everything runs inside the bridge Docker container.
Cloud is only contacted for: policy sync (startup), audit logs (async), approvals (if needed).
"""
import asyncio
import json
import time
import uuid
from datetime import datetime, timezone
from typing import Any

import httpx

from . import audit_sender, local_rag, policy_cache, tool_selector
from .config import settings
from .executor import execute_tool
from .integrations import all_enabled_tools, get as get_integration


async def handle(
    question: str,
    user_id: str,
    user_role: str,
    tenant_id: str,
    approved_tool: str | None = None,
    user_email: str = "",
    user_name: str = "",
) -> dict:
    start = time.monotonic()

    # Short-circuit identity questions — answer from the Keycloak JWT, never the ERP service account
    if _is_identity_question(question):
        display = user_name or user_email or user_id
        role_label = user_role.replace("_", " ").title() if user_role else "User"
        answer = f"You are **{display}**"
        if user_email and user_name:
            answer += f" ({user_email})"
        answer += f" with the role **{role_label}** in AgentTrust."
        return {
            "answer": answer,
            "citations": [],
            "tool_calls_made": [],
            "latency_ms": _ms(start),
        }

    # 1. Local RAG
    chunks = local_rag.search(question, top_k=5)

    # 2. Get enabled tools across all integrations
    enabled = all_enabled_tools()  # list of (integration_id, Tool)
    tool_dicts = [
        {**t.to_dict(), "_integration_id": iid}
        for iid, t in enabled
    ]

    # 3. Local tool selection (embedding similarity — no LLM call)
    if approved_tool:
        # Re-run after approval — use the specific approved tool
        selected = [t for t in tool_dicts if t["name"] == approved_tool]
    else:
        selected = tool_selector.select(question, tool_dicts, top_k=3)

    # 4. Policy check (local, from cached bundle)
    allowed_tools = []
    denied = False
    approval_needed: dict | None = None

    for tool in selected:
        if approved_tool and tool["name"] != approved_tool:
            continue
        decision = policy_cache.check(user_role, tool["name"], tool.get("sensitivity", "internal"))
        if decision == "ALLOW":
            allowed_tools.append(tool)
        elif decision == "REQUIRE_APPROVAL" and not approved_tool:
            approval_needed = tool
            break
        elif decision == "DENY":
            denied = True

    # 5. Handle DENY
    if denied and not allowed_tools and not approval_needed:
        audit_sender.log("query_denied", {
            "question": question, "user_id": user_id,
            "role": user_role, "tenant_id": tenant_id,
        })
        return {
            "answer": "You are not authorized to access this information.",
            "denied": True,
            "citations": [], "tool_calls_made": [], "latency_ms": _ms(start),
        }

    # 6. Handle REQUIRE_APPROVAL
    if approval_needed and not approved_tool:
        approval_id = await _request_approval(
            question, user_id, user_role, tenant_id, approval_needed
        )
        audit_sender.log("query_pending_approval", {
            "question": question, "user_id": user_id, "tool": approval_needed["name"],
            "approval_id": approval_id, "tenant_id": tenant_id,
        })
        approver = policy_cache.get_approver_role(approval_needed.get("sensitivity", "restricted"))
        return {
            "answer": f"This action requires approval from **{approver}** before it can proceed.",
            "approval_required": True,
            "approval_task_id": approval_id,
            "citations": [], "tool_calls_made": [], "latency_ms": _ms(start),
        }

    # 7. Execute allowed tools
    tool_results = []
    tool_calls_made = []
    for tool in allowed_tools[:2]:  # max 2 tool calls per query
        intg = get_integration(tool["_integration_id"])
        if not intg:
            continue
        # Build executor-compatible Tool object
        from .models import Tool as ToolModel
        tool_obj = ToolModel.from_dict({k: v for k, v in tool.items() if not k.startswith("_")})
        result = await execute_tool(tool_obj, _extract_params(question, tool_obj))
        tool_calls_made.append(tool["name"])
        if result.get("success"):
            tool_results.append({
                "tool": tool["name"],
                "data": result.get("data"),
                "sensitivity": tool.get("sensitivity", "internal"),
            })
            # Cache result in local RAG for future queries
            asyncio.create_task(
                _index_tool_result(tool["name"], result.get("data"), tool["_integration_id"])
            )

    # 8. Generate answer
    answer = await _generate_answer(
        question, chunks, tool_results,
        user_name=user_name, user_email=user_email, user_role=user_role,
    )

    latency_ms = _ms(start)

    # 9. Async audit log (non-blocking)
    audit_sender.log("query", {
        "question": question, "user_id": user_id, "tenant_id": tenant_id,
        "tool_calls_made": tool_calls_made,
        "chunks_used": len(chunks), "latency_ms": latency_ms,
    })

    return {
        "answer": answer,
        "citations": [
            {"id": i + 1, "text": c["text"][:200], "similarity": c["similarity"]}
            for i, c in enumerate(chunks)
        ],
        "tool_calls_made": tool_calls_made,
        "latency_ms": latency_ms,
    }


_IDENTITY_PATTERNS = [
    "who am i", "who are you talking to", "what is my name", "what's my name",
    "what is my role", "what's my role", "what is my account", "my profile",
    "my user", "am i logged", "which user am i", "my identity",
]


def _is_identity_question(question: str) -> bool:
    q = question.lower().strip()
    return any(p in q for p in _IDENTITY_PATTERNS)


def _ms(start: float) -> int:
    return int((time.monotonic() - start) * 1000)


def _normalize_currency(data: Any) -> Any:
    """
    Recursively convert *Cents integer fields to euro floats in-place.
    e.g. totalGrossCents: 3700 → totalGross: 37.00 (EUR)
    Fields already in euros (floats like revenueYTD) are left untouched.
    """
    if isinstance(data, dict):
        result = {}
        for k, v in data.items():
            if k.endswith("Cents") and isinstance(v, (int, float)):
                euro_key = k[:-5]  # strip "Cents"
                result[euro_key] = round(v / 100, 2)
            else:
                result[k] = _normalize_currency(v)
        return result
    if isinstance(data, list):
        return [_normalize_currency(item) for item in data]
    return data


def _extract_params(question: str, tool) -> dict:
    """
    Lightweight param extraction without an LLM.
    Covers common cases: dates, amounts, status keywords.
    Complex cases fall back to empty params (tool returns all data).
    """
    import re
    params: dict[str, Any] = {}
    q = question.lower()

    for p in tool.params:
        name = p.name.lower()
        # Date params
        if p.type in ("string",) and any(w in name for w in ("date", "from", "since", "start")):
            from datetime import timedelta
            today = datetime.now(timezone.utc)
            if "last month" in q or "previous month" in q:
                first_of_this = today.replace(day=1)
                last_month_start = (first_of_this - timedelta(days=1)).replace(day=1)
                params[p.name] = last_month_start.strftime("%Y-%m-%d")
            elif "this month" in q:
                params[p.name] = today.replace(day=1).strftime("%Y-%m-%d")
            elif "today" in q:
                params[p.name] = today.strftime("%Y-%m-%d")
        if p.type in ("string",) and any(w in name for w in ("to", "end", "until", "through")):
            from datetime import timedelta
            today = datetime.now(timezone.utc)
            if "last month" in q or "previous month" in q:
                first_of_this = today.replace(day=1)
                last_month_end = first_of_this - timedelta(days=1)
                params[p.name] = last_month_end.strftime("%Y-%m-%d")
            elif "this month" in q:
                params[p.name] = today.strftime("%Y-%m-%d")
        # Amount params
        if p.type in ("integer", "number") and any(w in name for w in ("amount", "min", "max", "price")):
            match = re.search(r"[€$£]?\s*(\d[\d,\.]*)", question)
            if match:
                raw = match.group(1).replace(",", "").replace(".", "")
                try:
                    params[p.name] = int(raw) * 100  # assume cents
                except ValueError:
                    pass
        # Status params
        if p.type == "string" and "status" in name:
            for kw in ("unpaid", "paid", "pending", "open", "closed", "active", "inactive"):
                if kw in q:
                    params[p.name] = kw
                    break
        # Limit params
        if p.type == "integer" and any(w in name for w in ("limit", "count", "size", "top", "max")):
            match = re.search(r"\b(\d+)\b", question)
            if match:
                params[p.name] = int(match.group(1))

    return params


async def _generate_answer(
    question: str,
    chunks: list,
    tool_results: list,
    user_name: str = "",
    user_email: str = "",
    user_role: str = "",
) -> str:
    """Generate answer using configured LLM backend."""
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    # Build the Trust Layer user identity line so the LLM never confuses the
    # ERP service account (buchhalter@erp.demo) with the actual logged-in user.
    if user_name or user_email:
        identity_parts = []
        if user_name:
            identity_parts.append(user_name)
        if user_email:
            identity_parts.append(f"({user_email})")
        if user_role:
            identity_parts.append(f"[{user_role}]")
        user_identity = "The user asking this question is: " + " ".join(identity_parts) + ".\n"
    elif user_role:
        user_identity = f"The user asking this question has role: {user_role}.\n"
    else:
        user_identity = ""

    context = "\n\n".join(f"[{i+1}] {c['text']}" for i, c in enumerate(chunks)) or "No document context."
    tools_context = "\n\n".join(
        f"Live data from {r['tool']}:\n{json.dumps(r['data'], default=str, indent=2)}"
        for r in tool_results
    ) or ""

    prompt = (
        f"Today: {today}.\n"
        f"{user_identity}"
        f"Answer the user's question using the provided sources and live data.\n"
        f"Cite document sources as [1], [2], etc.\n"
        f"Fields ending in 'Cents' are integers in euro-cents — divide by 100 to show in €.\n"
        f"Negative Cents values mean refunds or returns — keep the minus sign (e.g. -2000 cents = -€20.00).\n"
        f"Other numeric fields (floats) are already in €.\n\n"
        f"Document sources:\n{context}\n\n"
        f"{('Live API data:\n' + tools_context) if tools_context else ''}\n\n"
        f"Question: {question}\n\n"
        f"Show your arithmetic step by step, then give the final answer in bold.\n\nAnswer:"
    )

    if settings.llm_backend == "local" and settings.ollama_url:
        return await _ollama_generate(prompt)
    elif settings.openai_api_key:
        return await _openai_generate(prompt)
    else:
        # Fallback: format tool results directly
        if tool_results:
            data = tool_results[0]["data"]
            return f"Result from {tool_results[0]['tool']}:\n{json.dumps(data, default=str, indent=2)}"
        return "No data found for your question."


async def _openai_generate(prompt: str) -> str:
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.post(
            "https://api.openai.com/v1/chat/completions",
            headers={"Authorization": f"Bearer {settings.openai_api_key}"},
            json={
                "model": settings.llm_model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0,
            },
        )
        return resp.json()["choices"][0]["message"]["content"]


async def _ollama_generate(prompt: str) -> str:
    async with httpx.AsyncClient(timeout=60) as client:
        resp = await client.post(
            f"{settings.ollama_url}/api/generate",
            json={"model": settings.ollama_model, "prompt": prompt, "stream": False},
        )
        return resp.json().get("response", "")


async def _index_tool_result(tool_name: str, data: Any, integration_id: str):
    if data:
        local_rag.add_tool_result(tool_name, {}, data, integration_id)


async def _request_approval(
    question: str, user_id: str, user_role: str, tenant_id: str, tool: dict
) -> str:
    """Send approval request to AgentTrust cloud. Returns approval task ID."""
    approval_id = str(uuid.uuid4())
    if not settings.at_url or not settings.at_token:
        return approval_id
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(
                f"{settings.at_url}/v1/approvals/request",
                json={
                    "id": approval_id,
                    "tenant_id": tenant_id,
                    "user_id": user_id,
                    "user_role": user_role,
                    "question": question,
                    "tool": tool["name"],
                    "tool_sensitivity": tool.get("sensitivity", "restricted"),
                    "approver_role": policy_cache.get_approver_role(
                        tool.get("sensitivity", "restricted")
                    ),
                },
                headers={"Authorization": f"Bearer {settings.at_token}"},
            )
    except Exception as e:
        print(f"[query] Approval request failed: {e}")
    return approval_id
