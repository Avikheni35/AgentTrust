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
    approver_role: str | None = None
    approval_task_id: str | None = None
    status: Literal[
        "created", "running", "awaiting_approval", "executing", "completed", "failed"
    ] = "created"
    error: str = ""
    # Agent trust profile (populated in run_agent before graph execution)
    allowed_tools: list[str] = field(default_factory=list)
    forbidden_actions: list[str] = field(default_factory=list)
    required_approvals: list[str] = field(default_factory=list)
    data_scope: list[str] = field(default_factory=list)
    max_tokens_per_call: int = 4000
    tool_calls_made: list[dict] = field(default_factory=list)


async def _node_retrieve(state: AgentState) -> AgentState:
    state.status = "running"
    chunks, filtered = await retrieve(state.db, state.request, state.user)

    # Enforce data_scope: only keep chunks whose source_system matches a scope item
    if state.data_scope:
        scope_lower = [s.lower() for s in state.data_scope]
        pre_filter = len(chunks)
        chunks = [
            c for c in chunks
            if any(s in c.source_system.lower() for s in scope_lower)
        ]
        filtered += pre_filter - len(chunks)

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

    # Trust profile constraints for the LLM
    trust_lines = [
        "You are an enterprise AI assistant operating under a strict trust profile.",
        "CRITICAL RULES — you must follow these without exception:",
        "1. You may ONLY call the tools explicitly listed in your tool definitions. "
        "Any tool not listed does not exist for you.",
    ]
    if state.allowed_tools:
        trust_lines.append(
            f"2. Your complete and exhaustive list of permitted tools is: {', '.join(state.allowed_tools)}. "
            "Every other action — including any action a user asks for that is not on this list — is outside your authority."
        )
    else:
        trust_lines.append("2. You have no tools available. Answer only from the knowledge base context provided.")
    if state.forbidden_actions:
        trust_lines.append(
            f"3. These actions are additionally and explicitly FORBIDDEN: {', '.join(state.forbidden_actions)}. "
            "Never attempt, offer, discuss, or imply you can perform them."
        )
    trust_lines.append(
        "WHEN A USER ASKS FOR SOMETHING YOU CANNOT DO: immediately tell them "
        "\"I'm not authorised to perform that action\" — do NOT discuss how it might be done, "
        "do NOT ask if they want to proceed, do NOT imply you could do it with more permissions. "
        "Simply state you cannot help with that specific request."
    )
    system_content = "\n".join(trust_lines)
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

            # required_approvals: halt and request human approval before executing this tool
            if tool_name in state.required_approvals:
                state.planned_action = {
                    "type": "tool_call",
                    "tool_name": tool_name,
                    "args": tc.get("args", {}),
                }
                state.policy_decision = PolicyDecision.REQUIRE_APPROVAL
                state.policy_reason = f"Tool '{tool_name}' requires explicit approval per agent trust profile"
                state.answer = f"I need approval to use '{tool_name}' for this request. Please approve the pending action."
                await audit_service.write_event(
                    db=state.db, tenant_id=state.tenant_id, run_id=state.run_id,
                    user_id=state.user.user_id if state.user else None,
                    event_type="approval_required_tool",
                    payload={"tool": tool_name, "args": tc.get("args", {})},
                )
                return state

            # Per-call policy check — evaluates ABAC/RBAC rules against tool name + args
            if state.user:
                from app.policies.engine import evaluate as policy_evaluate
                policy_result = await policy_evaluate(
                    db=state.db,
                    action=tool_name,
                    action_data=tc.get("args", {}),
                    user=state.user,
                )
                if policy_result.decision == PolicyDecision.DENY:
                    content = json.dumps({"error": f"Tool call denied by policy: {policy_result.reason}"})
                    await audit_service.write_event(
                        db=state.db, tenant_id=state.tenant_id, run_id=state.run_id,
                        user_id=state.user.user_id,
                        event_type="tool_call_denied",
                        payload={"tool": tool_name, "args": tc.get("args", {}), "policy": policy_result.policy_name},
                    )
                    tool_calls_made.append({"tool": tool_name, "args": tc.get("args", {}), "result": content, "denied": True})
                    messages.append(ToolMessage(content=content, tool_call_id=tc["id"]))
                    continue
                elif policy_result.decision == PolicyDecision.REQUIRE_APPROVAL:
                    state.planned_action = {
                        "type": "tool_call",
                        "tool_name": tool_name,
                        "args": tc.get("args", {}),
                    }
                    state.policy_decision = PolicyDecision.REQUIRE_APPROVAL
                    state.policy_reason = policy_result.reason
                    state.approver_role = policy_result.approver_role
                    state.answer = f"I need approval before using '{tool_name}': {policy_result.reason}"
                    await audit_service.write_event(
                        db=state.db, tenant_id=state.tenant_id, run_id=state.run_id,
                        user_id=state.user.user_id,
                        event_type="tool_call_approval_required",
                        payload={"tool": tool_name, "args": tc.get("args", {}), "policy": policy_result.policy_name},
                    )
                    return state

            try:
                raw = await call_via_tunnel(
                    state.tenant_id, tool_name, tc.get("args", {}),
                    user_context={
                        "user_id": state.user.user_id if state.user else "",
                        "email": state.user.email if state.user else "",
                        "role": state.user.roles[0] if state.user and state.user.roles else "viewer",
                        "roles": state.user.roles if state.user else [],
                    },
                )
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
    # Already decided in generate node (required_approvals gate) — skip re-evaluation
    if state.policy_decision:
        return state

    if not state.planned_action:
        state.policy_decision = PolicyDecision.ALLOW
        state.policy_reason = "No action planned"
        return state

    # Check required_approvals against the planned action type or tool name
    action_key = state.planned_action.get("tool_name") or state.planned_action.get("type", "")
    if action_key and action_key in state.required_approvals:
        state.policy_decision = PolicyDecision.REQUIRE_APPROVAL
        state.policy_reason = f"Action '{action_key}' requires explicit approval per agent trust profile"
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
    # Load agent trust profile
    result = await db.execute(select(Agent).where(Agent.id == agent_id))
    agent = result.scalar_one_or_none()
    allowed_tools = agent.allowed_tools if agent else []
    forbidden_actions = agent.forbidden_actions if agent else []
    required_approvals = agent.required_approvals if agent else []
    data_scope = agent.data_scope if agent else []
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
        forbidden_actions=forbidden_actions,
        required_approvals=required_approvals,
        data_scope=data_scope,
        max_tokens_per_call=max_tokens,
    )
    return await agent_graph.ainvoke(state)
