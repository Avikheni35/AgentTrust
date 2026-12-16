"use client";

import {
  ArrowLeft,
  Bot,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Loader2,
  Plus,
  Send,
  Star,
  Trash2,
  Users,
  XCircle,
} from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import {
  addGroupMember,
  getAgentGroup,
  getGroupRun,
  listAgents,
  listGroupRuns,
  removeGroupMember,
  runAgentGroup,
  updateMemberRole,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { Agent, AgentGroup, AgentMessageRecord, GroupRun } from "@/lib/types";

// ── Message type colours / icons ──────────────────────────────────────────────

const MSG_STYLES: Record<string, { bg: string; label: string; arrow?: boolean }> = {
  subtask_request: {
    bg: "bg-amber-50 dark:bg-amber-950/40 border-amber-200 dark:border-amber-800",
    label: "Subtask →",
    arrow: true,
  },
  subtask_result: {
    bg: "bg-green-50 dark:bg-green-950/40 border-green-200 dark:border-green-800",
    label: "Result ←",
    arrow: true,
  },
  synthesis: {
    bg: "bg-purple-50 dark:bg-purple-950/40 border-purple-200 dark:border-purple-800",
    label: "Synthesis",
  },
};

const STATUS_ICON: Record<string, React.ReactNode> = {
  completed: <CheckCircle2 className="h-4 w-4 text-green-500" />,
  failed: <XCircle className="h-4 w-4 text-red-500" />,
  running: <Loader2 className="h-4 w-4 text-blue-500 animate-spin" />,
};

// ── AgentMessage card ─────────────────────────────────────────────────────────

function MessageCard({ msg }: { msg: AgentMessageRecord }) {
  const [expanded, setExpanded] = useState(
    msg.message_type === "synthesis" || msg.message_type === "task_plan"
  );
  const style = MSG_STYLES[msg.message_type] ?? MSG_STYLES.task_plan;

  return (
    <div className={`rounded-lg border p-4 ${style.bg}`}>
      <button
        onClick={() => setExpanded((v) => !v)}
        className="w-full flex items-center gap-3 text-left"
      >
        <span className="text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400 w-28 shrink-0">
          {style.label}
        </span>
        {style.arrow ? (
          <span className="flex items-center gap-1.5 text-xs text-slate-600 dark:text-slate-300 font-medium min-w-0">
            <Bot className="h-3.5 w-3.5 shrink-0" />
            <span className="truncate">{msg.from_agent_name ?? "System"}</span>
            <ChevronRight className="h-3.5 w-3.5 shrink-0 text-slate-400" />
            <Bot className="h-3.5 w-3.5 shrink-0" />
            <span className="truncate">{msg.to_agent_name ?? "Team"}</span>
          </span>
        ) : (
          <span className="flex items-center gap-1.5 text-xs text-slate-600 dark:text-slate-300 font-medium">
            <Bot className="h-3.5 w-3.5" />
            {msg.from_agent_name ?? "System"}
          </span>
        )}
        <span className="ml-auto shrink-0">
          {expanded
            ? <ChevronDown className="h-4 w-4 text-slate-400" />
            : <ChevronRight className="h-4 w-4 text-slate-400" />}
        </span>
      </button>

      {expanded && (
        <div className="mt-3 pt-3 border-t border-slate-200 dark:border-slate-700">
          <pre className="whitespace-pre-wrap text-sm text-slate-700 dark:text-slate-300 font-sans leading-relaxed">
            {msg.content}
          </pre>
        </div>
      )}
    </div>
  );
}

// ── RunPanel ──────────────────────────────────────────────────────────────────

function RunPanel({
  token,
  groupId,
  run: initialRun,
}: {
  token: string;
  groupId: string;
  run: GroupRun;
}) {
  const [run, setRun] = useState(initialRun);

  useEffect(() => {
    if (run.status !== "running") return;
    const timer = setInterval(async () => {
      try {
        const updated = await getGroupRun(token, groupId, run.id);
        setRun(updated);
        if (updated.status !== "running") clearInterval(timer);
      } catch (e) { console.error("Run poll error:", e); }
    }, 2000);
    return () => clearInterval(timer);
  }, [token, groupId, run.id, run.status]);

  return (
    <div className="space-y-4">
      {/* Status bar */}
      <div className="flex items-center gap-3 rounded-lg bg-slate-50 dark:bg-slate-900 border border-slate-200 dark:border-slate-700 px-4 py-3">
        {STATUS_ICON[run.status] ?? STATUS_ICON.running}
        <span className="text-sm font-medium text-slate-700 dark:text-slate-300">
          {run.status === "running"
            ? "Agents are working…"
            : run.status === "completed"
            ? "Task completed"
            : "Task failed"}
        </span>
        {run.completed_at && (
          <span className="ml-auto text-xs text-slate-400">
            {new Date(run.completed_at).toLocaleTimeString()}
          </span>
        )}
      </div>

      {/* Task */}
      <div className="rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 px-4 py-3">
        <p className="text-xs font-medium text-slate-500 dark:text-slate-400 mb-1">Task</p>
        <p className="text-sm text-slate-800 dark:text-slate-200">{run.task}</p>
      </div>

      {/* Agent conversation */}
      {run.messages && run.messages.length > 0 && (
        <div>
          <div className="flex items-center justify-between mb-2">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
              Agent Conversation
            </p>
            <span className="text-xs text-slate-400 dark:text-slate-500">
              {run.subtask_runs.length} exchange{run.subtask_runs.length !== 1 ? "s" : ""} · autonomous
            </span>
          </div>
          <div className="space-y-2">
            {run.messages.map((msg) => (
              <MessageCard key={msg.id} msg={msg} />
            ))}
          </div>
        </div>
      )}

      {/* Final answer */}
      {run.final_answer && (
        <div className="rounded-lg border border-purple-200 dark:border-purple-800 bg-purple-50 dark:bg-purple-950/40 p-4">
          <p className="text-xs font-semibold uppercase tracking-wide text-purple-600 dark:text-purple-400 mb-2">
            Final Answer
          </p>
          <p className="text-sm text-slate-800 dark:text-slate-200 whitespace-pre-wrap leading-relaxed">
            {run.final_answer}
          </p>
        </div>
      )}

      {run.error && (
        <div className="rounded-lg border border-red-200 dark:border-red-800 bg-red-50 dark:bg-red-950/40 p-4 text-sm text-red-700 dark:text-red-400">
          {run.error}
        </div>
      )}
    </div>
  );
}

// ── Main page ─────────────────────────────────────────────────────────────────

export default function AgentGroupDetailPage() {
  const { id } = useParams<{ id: string }>();
  const { token } = useAuth();

  const [group, setGroup] = useState<AgentGroup | null>(null);
  const [allAgents, setAllAgents] = useState<Agent[]>([]);
  const [runs, setRuns] = useState<GroupRun[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Add member form
  const [showAddMember, setShowAddMember] = useState(false);
  const [selectedAgentId, setSelectedAgentId] = useState("");
  const [selectedRole, setSelectedRole] = useState<"coordinator" | "specialist">("specialist");
  const [addingMember, setAddingMember] = useState(false);

  // Run form
  const [task, setTask] = useState("");
  const [running, setRunning] = useState(false);
  const [currentRun, setCurrentRun] = useState<GroupRun | null>(null);

  useEffect(() => {
    if (!token || !id) return;
    Promise.all([getAgentGroup(token, id), listAgents(token), listGroupRuns(token, id)])
      .then(([g, agents, groupRuns]) => {
        setGroup(g);
        setAllAgents(agents);
        setRuns(groupRuns);
      })
      .catch(() => setError("Failed to load team"))
      .finally(() => setLoading(false));
  }, [token, id]);

  const memberIds = new Set(group?.members.map((m) => m.agent_id) ?? []);
  const availableAgents = allAgents.filter((a) => !memberIds.has(a.id));

  async function handleAddMember() {
    if (!token || !id || !selectedAgentId) return;
    setAddingMember(true);
    try {
      const updated = await addGroupMember(token, id, { agent_id: selectedAgentId, role: selectedRole });
      setGroup(updated);
      setShowAddMember(false);
      setSelectedAgentId("");
      setSelectedRole("specialist");
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to add member");
    } finally {
      setAddingMember(false);
    }
  }

  async function handleRemoveMember(agentId: string) {
    if (!token || !id) return;
    try {
      await removeGroupMember(token, id, agentId);
      setGroup((g) => g ? { ...g, members: g.members.filter((m) => m.agent_id !== agentId) } : g);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to remove member");
    }
  }

  async function handleToggleRole(agentId: string, currentRole: "coordinator" | "specialist") {
    if (!token || !id) return;
    const newRole: "coordinator" | "specialist" = currentRole === "coordinator" ? "specialist" : "coordinator";
    try {
      await updateMemberRole(token, id, agentId, newRole);
      setGroup((g) => g ? {
        ...g,
        members: g.members.map((m) => m.agent_id === agentId ? { ...m, role: newRole } : m),
      } : g);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to update role");
    }
  }

  async function handleRunTask() {
    if (!token || !id || !task.trim()) return;
    setRunning(true);
    setCurrentRun(null);
    setError(null);
    try {
      const run = await runAgentGroup(token, id, task.trim());
      setCurrentRun(run);
      setRuns((prev) => [run, ...prev]);
      setTask("");
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Task failed");
    } finally {
      setRunning(false);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center min-h-screen">
        <Loader2 className="h-8 w-8 animate-spin text-blue-500" />
      </div>
    );
  }

  if (!group) {
    return (
      <div className="p-6">
        <p className="text-red-500">Team not found.</p>
      </div>
    );
  }

  const coordinator = group.members.find((m) => m.role === "coordinator");
  const specialists = group.members.filter((m) => m.role === "specialist");

  return (
    <div className="p-6 max-w-6xl mx-auto">
      {/* Back + header */}
      <Link
        href="/agent-groups"
        className="inline-flex items-center gap-1.5 text-sm text-slate-500 hover:text-slate-700 dark:hover:text-slate-300 mb-5 transition-colors"
      >
        <ArrowLeft className="h-4 w-4" />
        All Teams
      </Link>

      <div className="flex items-start justify-between mb-6 gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 dark:text-slate-100 flex items-center gap-2">
            <Users className="h-6 w-6 text-blue-500" />
            {group.name}
          </h1>
          {group.description && (
            <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">{group.description}</p>
          )}
        </div>
        <button
          onClick={() => setShowAddMember(true)}
          disabled={availableAgents.length === 0}
          className="flex items-center gap-2 rounded-lg border border-slate-200 dark:border-slate-600 px-3 py-2 text-sm font-medium text-slate-700 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700 disabled:opacity-40 transition-colors shrink-0"
        >
          <Plus className="h-4 w-4" />
          Add Agent
        </button>
      </div>

      {error && (
        <div className="mb-4 rounded-lg bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 px-4 py-3 text-sm text-red-700 dark:text-red-400">
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Left: Team members */}
        <div className="lg:col-span-1 space-y-5">
          {/* Coordinator */}
          <section>
            <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400 mb-2 flex items-center gap-1.5">
              <Star className="h-3.5 w-3.5 text-blue-500" />
              Coordinator
            </h2>
            {coordinator ? (
              <MemberCard
                member={coordinator}
                onRemove={() => handleRemoveMember(coordinator.agent_id)}
                onToggleRole={() => handleToggleRole(coordinator.agent_id, coordinator.role)}
              />
            ) : (
              <div className="rounded-lg border border-dashed border-slate-200 dark:border-slate-700 p-4 text-center text-xs text-slate-400">
                No coordinator set — first member will plan the task.
              </div>
            )}
          </section>

          {/* Specialists */}
          <section>
            <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400 mb-2 flex items-center gap-1.5">
              <Bot className="h-3.5 w-3.5 text-slate-400" />
              Specialists ({specialists.length})
            </h2>
            {specialists.length === 0 ? (
              <div className="rounded-lg border border-dashed border-slate-200 dark:border-slate-700 p-4 text-center text-xs text-slate-400">
                Add specialist agents to delegate subtasks to.
              </div>
            ) : (
              <div className="space-y-2">
                {specialists.map((m) => (
                  <MemberCard
                    key={m.id}
                    member={m}
                    onRemove={() => handleRemoveMember(m.agent_id)}
                    onToggleRole={() => handleToggleRole(m.agent_id, m.role)}
                  />
                ))}
              </div>
            )}
          </section>

          {/* Run history */}
          {runs.length > 0 && (
            <section>
              <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400 mb-2 flex items-center gap-1.5">
                <Clock className="h-3.5 w-3.5" />
                Recent Runs
              </h2>
              <div className="space-y-2">
                {runs.slice(0, 5).map((r) => (
                  <button
                    key={r.id}
                    onClick={() => setCurrentRun(r)}
                    className={`w-full text-left rounded-lg border px-3 py-2.5 transition-colors ${
                      currentRun?.id === r.id
                        ? "border-blue-400 bg-blue-50 dark:bg-blue-950/40"
                        : "border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-700"
                    }`}
                  >
                    <div className="flex items-center gap-2 mb-0.5">
                      {STATUS_ICON[r.status] ?? STATUS_ICON.running}
                      <span className="text-xs font-medium text-slate-700 dark:text-slate-300 capitalize">
                        {r.status}
                      </span>
                    </div>
                    <p className="text-xs text-slate-500 dark:text-slate-400 line-clamp-1">{r.task}</p>
                  </button>
                ))}
              </div>
            </section>
          )}
        </div>

        {/* Right: Run task + results */}
        <div className="lg:col-span-2 space-y-5">
          {/* Task input */}
          <div className="rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 p-5">
            <h2 className="text-sm font-semibold text-slate-900 dark:text-slate-100 mb-3 flex items-center gap-2">
              <Send className="h-4 w-4 text-blue-500" />
              Assign a Task to the Team
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400 mb-3">
              {group.members.length < 2
                ? "Add at least 2 agents (a coordinator + specialist) to run a team task."
                : "Agents will talk to each other autonomously — the coordinator decides who to ask and when to stop, with no human input between steps."}
            </p>
            <textarea
              value={task}
              onChange={(e) => setTask(e.target.value)}
              rows={3}
              placeholder="e.g. Analyse Q3 invoices for anomalies, summarise findings, and draft a risk report."
              disabled={group.members.length < 2}
              className="w-full rounded-lg border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-700 px-3 py-2 text-sm text-slate-900 dark:text-slate-100 placeholder-slate-400 focus:outline-none focus:ring-2 focus:ring-blue-500 resize-none disabled:opacity-50"
            />
            <div className="flex justify-end mt-3">
              <button
                onClick={handleRunTask}
                disabled={!task.trim() || running || group.members.length < 2}
                className="flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50 transition-colors"
              >
                {running ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
                {running ? "Running…" : "Run Task"}
              </button>
            </div>
          </div>

          {/* Current run results */}
          {currentRun && (
            <div className="rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 p-5">
              {token && <RunPanel token={token} groupId={id} run={currentRun} />}
            </div>
          )}

          {/* Empty state */}
          {!currentRun && (
            <div className="rounded-xl border border-dashed border-slate-200 dark:border-slate-700 p-16 text-center">
              <Users className="mx-auto h-12 w-12 text-slate-200 dark:text-slate-700 mb-4" />
              <p className="text-slate-400 dark:text-slate-500 text-sm">
                Assign a task to see agents collaborate here.
              </p>
            </div>
          )}
        </div>
      </div>

      {/* Add member modal */}
      {showAddMember && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
          <div className="w-full max-w-sm rounded-xl bg-white dark:bg-slate-800 p-6 shadow-xl">
            <h2 className="mb-4 text-lg font-semibold text-slate-900 dark:text-slate-100">Add Agent to Team</h2>
            <div className="space-y-4">
              <div>
                <label className="block text-xs font-medium text-slate-600 dark:text-slate-400 mb-1">Agent *</label>
                <select
                  value={selectedAgentId}
                  onChange={(e) => setSelectedAgentId(e.target.value)}
                  className="w-full rounded-lg border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-700 px-3 py-2 text-sm text-slate-900 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-blue-500"
                >
                  <option value="">Select an agent…</option>
                  {availableAgents.map((a) => (
                    <option key={a.id} value={a.id}>{a.name}</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-600 dark:text-slate-400 mb-1">Role</label>
                <select
                  value={selectedRole}
                  onChange={(e) => setSelectedRole(e.target.value as "coordinator" | "specialist")}
                  className="w-full rounded-lg border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-700 px-3 py-2 text-sm text-slate-900 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-blue-500"
                >
                  <option value="specialist">Specialist — executes delegated subtasks</option>
                  <option value="coordinator">Coordinator — plans and synthesises</option>
                </select>
              </div>
            </div>
            <div className="mt-5 flex justify-end gap-3">
              <button
                onClick={() => { setShowAddMember(false); setSelectedAgentId(""); }}
                className="rounded-lg px-4 py-2 text-sm text-slate-600 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-700 transition-colors"
              >
                Cancel
              </button>
              <button
                onClick={handleAddMember}
                disabled={!selectedAgentId || addingMember}
                className="flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50 transition-colors"
              >
                {addingMember && <Loader2 className="h-4 w-4 animate-spin" />}
                Add to Team
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

// ── MemberCard ────────────────────────────────────────────────────────────────

function MemberCard({
  member,
  onRemove,
  onToggleRole,
}: {
  member: { agent_id: string; agent_name: string | null; agent_purpose: string | null; agent_risk_class: string | null; role: string };
  onRemove: () => void;
  onToggleRole: () => void;
}) {
  const RISK_PILL: Record<string, string> = {
    low: "bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400",
    medium: "bg-yellow-100 text-yellow-700 dark:bg-yellow-900/30 dark:text-yellow-400",
    high: "bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400",
  };

  return (
    <div className="rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 p-3">
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-slate-100 dark:bg-slate-700">
            <Bot className="h-4 w-4 text-slate-500 dark:text-slate-400" />
          </div>
          <div className="min-w-0">
            <p className="text-sm font-medium text-slate-800 dark:text-slate-200 truncate">
              {member.agent_name ?? "Agent"}
            </p>
            {member.agent_risk_class && (
              <span className={`inline-block rounded-full px-1.5 py-0.5 text-[10px] font-medium ${RISK_PILL[member.agent_risk_class] ?? ""}`}>
                {member.agent_risk_class}
              </span>
            )}
          </div>
        </div>
        <div className="flex items-center gap-1 shrink-0">
          <button
            onClick={onToggleRole}
            title={member.role === "coordinator" ? "Demote to specialist" : "Promote to coordinator"}
            className={`rounded p-1 transition-colors ${
              member.role === "coordinator"
                ? "text-blue-500 hover:bg-blue-50 dark:hover:bg-blue-900/20"
                : "text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-700"
            }`}
          >
            <Star className="h-3.5 w-3.5" />
          </button>
          <button
            onClick={onRemove}
            className="rounded p-1 text-slate-400 hover:bg-red-50 hover:text-red-500 dark:hover:bg-red-900/20 transition-colors"
          >
            <Trash2 className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
      {member.agent_purpose && (
        <p className="mt-1.5 text-xs text-slate-400 dark:text-slate-500 line-clamp-2 pl-10">
          {member.agent_purpose}
        </p>
      )}
    </div>
  );
}
