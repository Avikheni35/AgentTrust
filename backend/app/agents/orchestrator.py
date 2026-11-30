import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, StateGraph
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import service as audit_service
from app.auth.dependencies import UserContext
from app.db.models import Agent, AgentRun
from app.llm.providers import get_chat_model
from app.policies.engine import PolicyDecision, evaluate as policy_evaluate
from app.rag.retrieval import RetrievedChunk, retrieve


@dataclass
class AgentState:
    run_id: str
    tenant_id: str
    agent_id: str
    user: UserContext
    request: str
    db: Any  # AsyncSession — not typed to avoid dataclass issues

    # Filled during run
    retrieved_chunks: list[RetrievedChunk] = field(default_factory=list)
    filtered_count: int = 0
    answer: str = ""
    citations: list[dict] = field(default_factory=list)
    planned_action: dict | None = None
    policy_decision: str = ""
    policy_reason: str = ""
    approval_task_id: str | None = None
    status: Literal[
        "created", "running", "awaiting_approval", "executing", "completed", "failed"
    ] = "created"
    error: str = ""
    # Agent trust profile (populated in run_agent before graph execution)
    allowed_tools: list[str] = field(default_factory=list)
    max_tokens_per_call: int = 4000
    tool_calls_made: list[dict] = field(default_factory=list)


async def _node_retrieve(state: AgentState) -> AgentState:
    state.status = "running"
    chunks, filtered = await retrieve(state.db, state.request, state.user)
    state.retrieved_chunks = chunks
    state.filtered_count = filtered

    await audit_service.write_event(
        state.db,
        tenant_id=state.tenant_id,
        event_type="retrieval_complete",
        run_id=state.run_id,
        user_id=state.user.user_id,
        agent_id=state.agent_id,
        payload={
            "chunks_retrieved": len(chunks),
            "chunks_filtered": filtered,
            "sources": [c.document_name for c in chunks],
        },
    )
    return state


def _bridge_tools_as_dicts(tenant_id: str, allowed_tools: list[str]) -> list[dict]:
    """Return bridge tools as OpenAI-style function dicts for llm.bind_tools()."""
    from app.api.bridge import get_enabled_tools
    raw = get_enabled_tools(tenant_id)
    if allowed_tools:
        raw = [t for t in raw if t["name"] in allowed_tools]

    scalar_map = {"integer": "integer", "number": "number", "boolean": "boolean", "object": "object"}
    result = []
    for t in raw:
        props: dict = {}
        required: list = []
        for p in t.get("params", []):
            pt = p.get("type", "string")
            if pt == "array":
                props[p["name"]] = {
                    "type": "array",
                    "items": {"type": p.get("items_type") or "string"},
                    "description": p.get("description", ""),
                }
            else:
                props[p["name"]] = {
                    "type": scalar_map.get(pt, "string"),
                    "description": p.get("description", ""),
                }
            if p.get("required"):
                required.append(p["name"])
        result.append({
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t.get("description", t["name"]),
                "parameters": {"type": "object", "properties": props, "required": required},
            },
        })
    return result


async def _node_generate(state: AgentState) -> AgentState:
    from app.api.bridge_tunnel import call_via_tunnel

    # Build RAG context
    context_parts = []
    for i, chunk in enumerate(state.retrieved_chunks, start=1):
        context_parts.append(f"[{i}] {chunk.document_name} ({chunk.source_system})\n{chunk.content}")
    rag_context = "\n\n".join(context_parts) if context_parts else ""

    # Build bridge tool definitions
    tool_dicts = _bridge_tools_as_dicts(state.tenant_id, state.allowed_tools)

    system_content = "You are an enterprise AI assistant. Use the available tools to answer with live data."
    if rag_context:
        system_content += f"\n\nKnowledge base:\n{rag_context}"

    messages: list = [
        SystemMessage(content=system_content),
        HumanMessage(content=state.request),
    ]

    llm = get_chat_model(max_tokens=state.max_tokens_per_call)
    if tool_dicts:
        llm = llm.bind_tools(tool_dicts)

    tool_calls_made: list[dict] = []
    response = None

    for _ in range(8):
        response = await llm.ainvoke(messages)
        messages.append(response)

        tc_list = getattr(response, "tool_calls", None) or []
        if not tc_list:
            break

        for tc in tc_list:
            tool_name = tc["name"]
            # Per-call trust profile enforcement
            if state.allowed_tools and tool_name not in state.allowed_tools:
                content = json.dumps({"error": f"Tool '{tool_name}' not in agent's allowed_tools"})
                await audit_service.write_event(
                    db=state.db, tenant_id=state.tenant_id, run_id=state.run_id,
                    user_id=state.user.user_id if state.user else None,
                    event_type="tool_call_blocked",
                    payload={"tool": tool_name, "reason": "not_in_allowed_tools"},
                )
                tool_calls_made.append({"tool": tool_name, "args": tc.get("args", {}), "result": content, "blocked": True})
                messages.append(ToolMessage(content=content, tool_call_id=tc["id"]))
                continue

            try:
                raw = await call_via_tunnel(state.tenant_id, tool_name, tc.get("args", {}))
                content = json.dumps(raw.get("data") or {"error": raw.get("error")}, default=str)
            except Exception as e:
                content = json.dumps({"error": str(e)})

            tool_calls_made.append({"tool": tool_name, "args": tc.get("args", {}), "result": content})
            messages.append(ToolMessage(content=content, tool_call_id=tc["id"]))

    state.answer = (response.content if response and hasattr(response, "content") else "") or ""
    state.tool_calls_made = tool_calls_made
    state.citations = [
        {
            "id": i,
            "source_system": chunk.source_system,
            "document_name": chunk.document_name,
            "excerpt": chunk.content[:200],
            "similarity": round(chunk.similarity, 3),
        }
        for i, chunk in enumerate(state.retrieved_chunks, start=1)
    ]
    return state


async def _node_policy_check(state: AgentState) -> AgentState:
    if not state.planned_action:
        state.policy_decision = PolicyDecision.ALLOW
        state.policy_reason = "No action planned"
        return state

    result = await policy_evaluate(
        state.db,
        action=state.planned_action.get("type", ""),
        action_data=state.planned_action,
        user=state.user,
    )
    state.policy_decision = result.decision
    state.policy_reason = result.reason

    await audit_service.write_event(
        state.db,
        tenant_id=state.tenant_id,
        event_type="policy_evaluation",
        run_id=state.run_id,
        user_id=state.user.user_id,
        agent_id=state.agent_id,
        payload={
            "action": state.planned_action,
            "decision": result.decision,
            "policy": result.policy_name,
            "reason": result.reason,
        },
    )
    return state


async def _node_complete(state: AgentState) -> AgentState:
    state.status = "completed"
    await audit_service.write_event(
        state.db,
        tenant_id=state.tenant_id,
        event_type="run_completed",
        run_id=state.run_id,
        user_id=state.user.user_id,
        agent_id=state.agent_id,
        payload={"answer_length": len(state.answer), "citations": len(state.citations)},
    )
    return state


async def _node_await_approval(state: AgentState) -> AgentState:
    state.status = "awaiting_approval"
    await audit_service.write_event(
        state.db,
        tenant_id=state.tenant_id,
        event_type="approval_required",
        run_id=state.run_id,
        user_id=state.user.user_id,
        agent_id=state.agent_id,
        payload={"action": state.planned_action, "reason": state.policy_reason},
    )
    return state


def _route_after_policy(state: AgentState) -> str:
    if state.policy_decision == PolicyDecision.DENY:
        return "failed"
    if state.policy_decision == PolicyDecision.REQUIRE_APPROVAL:
        return "await_approval"
    return "complete"


def build_graph() -> StateGraph:
    graph = StateGraph(AgentState)
    graph.add_node("retrieve", _node_retrieve)
    graph.add_node("generate", _node_generate)
    graph.add_node("policy_check", _node_policy_check)
    graph.add_node("complete", _node_complete)
    graph.add_node("await_approval", _node_await_approval)

    graph.set_entry_point("retrieve")
    graph.add_edge("retrieve", "generate")
    graph.add_edge("generate", "policy_check")
    graph.add_conditional_edges("policy_check", _route_after_policy, {
        "complete": "complete",
        "await_approval": "await_approval",
        "failed": END,
    })
    graph.add_edge("complete", END)
    graph.add_edge("await_approval", END)

    return graph.compile()


agent_graph = build_graph()


async def run_agent(
    db: AsyncSession,
    run_id: str,
    agent_id: str,
    user: UserContext,
    request: str,
    planned_action: dict | None = None,
) -> AgentState:
    # Load agent trust profile to get allowed_tools
    result = await db.execute(select(Agent).where(Agent.id == agent_id))
    agent = result.scalar_one_or_none()
    allowed_tools = agent.allowed_tools if agent else []
    max_tokens = agent.max_tokens_per_call if agent else 4000

    state = AgentState(
        run_id=run_id,
        tenant_id=user.tenant_id,
        agent_id=agent_id,
        user=user,
        request=request,
        db=db,
        planned_action=planned_action,
        allowed_tools=allowed_tools,
        max_tokens_per_call=max_tokens,
    )
    return await agent_graph.ainvoke(state)
