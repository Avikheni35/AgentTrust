"use client";

import {
  Bot,
  ChevronDown,
  ChevronUp,
  Clock,
  Loader2,
  Pencil,
  Play,
  Trash2,
} from "lucide-react";
import { useEffect, useState } from "react";
import {
  createAgent,
  deleteAgent,
  listAgentRuns,
  listAgents,
  runAgent,
  updateAgent,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { Agent, AgentRun } from "@/lib/types";

const RISK_COLORS: Record<string, string> = {
  low: "bg-green-100 text-green-700",
  medium: "bg-yellow-100 text-yellow-700",
  high: "bg-red-100 text-red-700",
};

// ── Run Modal ─────────────────────────────────────────────────────────────────

const STATUS_COLORS: Record<string, string> = {
  completed: "bg-green-100 text-green-700",
  complete: "bg-green-100 text-green-700",
  awaiting_approval: "bg-yellow-100 text-yellow-700",
  pending_approval: "bg-yellow-100 text-yellow-700",
  failed: "bg-red-100 text-red-700",
  running: "bg-blue-100 text-blue-700",
};

function RunModal({
  token,
  agent,
  onClose,
}: {
  token: string;
  agent: Agent;
  onClose: () => void;
}) {
  const [tab, setTab] = useState<"run" | "history">("run");
  const [request, setRequest] = useState("");
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState<AgentRun | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [history, setHistory] = useState<AgentRun[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [expandedRun, setExpandedRun] = useState<string | null>(null);

  useEffect(() => {
    if (tab === "history") {
      setHistoryLoading(true);
      listAgentRuns(token, agent.id)
        .then((d) => setHistory(d.runs))
        .catch(() => {})
        .finally(() => setHistoryLoading(false));
    }
  }, [tab, token, agent.id]);

  async function handleRun() {
    if (!request.trim()) return;
    setRunning(true);
    setError(null);
    setResult(null);
    try {
      const run = await runAgent(token, agent.id, { request });
      setResult(run);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Run failed");
    } finally {
      setRunning(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
      <div className="w-full max-w-xl rounded-2xl bg-white shadow-2xl overflow-hidden">
        <div className="flex items-center justify-between border-b border-gray-100 px-6 py-4">
          <h2 className="font-semibold text-gray-900">{agent.name}</h2>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600">✕</button>
        </div>

        {/* Tabs */}
        <div className="flex border-b border-gray-100">
          {(["run", "history"] as const).map((t) => (
            <button
              key={t}
              onClick={() => setTab(t)}
              className={`px-6 py-2.5 text-sm font-medium capitalize border-b-2 transition-colors ${
                tab === t
                  ? "border-blue-500 text-blue-600"
                  : "border-transparent text-gray-500 hover:text-gray-700"
              }`}
            >
              {t === "history" ? <span className="flex items-center gap-1.5"><Clock className="h-3.5 w-3.5" />History</span> : "Run"}
            </button>
          ))}
        </div>

        <div className="px-6 py-5 space-y-4 max-h-[60vh] overflow-y-auto">
          {tab === "run" && (
            <>
              {error && (
                <div className="rounded-lg bg-red-50 border border-red-200 px-4 py-2 text-sm text-red-700">{error}</div>
              )}

              {running ? (
                <div className="flex flex-col items-center justify-center py-10 gap-3 text-gray-500">
                  <Loader2 className="h-8 w-8 animate-spin text-blue-500" />
                  <p className="text-sm">Agent is thinking…</p>
                </div>
              ) : !result ? (
                <div>
                  <label className="block text-xs font-medium text-gray-500 mb-1">Request</label>
                  <textarea
                    rows={4}
                    value={request}
                    onChange={(e) => setRequest(e.target.value)}
                    placeholder="Describe what you want the agent to do…"
                    className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500 resize-none"
                  />
                </div>
              ) : (
                <div className="space-y-3">
                  <span className={`text-xs font-medium px-2 py-0.5 rounded-full ${STATUS_COLORS[result.status] ?? "bg-gray-100 text-gray-700"}`}>
                    {result.status}
                  </span>
                  {result.answer && (
                    <div>
                      <p className="text-xs font-medium text-gray-500 mb-1">Answer</p>
                      <div className="rounded-lg bg-gray-50 border border-gray-200 px-4 py-3 text-sm text-gray-800 whitespace-pre-wrap max-h-80 overflow-y-auto">
                        {result.answer}
                      </div>
                    </div>
                  )}
                  {result.approval_task_id && (
                    <div className="rounded-lg bg-yellow-50 border border-yellow-200 px-4 py-3 text-sm text-yellow-800">
                      Approval required — task ID: <code className="font-mono">{result.approval_task_id}</code>
                    </div>
                  )}
                </div>
              )}
            </>
          )}

          {tab === "history" && (
            historyLoading ? (
              <div className="flex justify-center py-8"><Loader2 className="h-6 w-6 animate-spin text-gray-400" /></div>
            ) : history.length === 0 ? (
              <p className="text-sm text-gray-400 text-center py-8">No runs yet.</p>
            ) : (
              <div className="divide-y divide-gray-100">
                {history.map((run) => {
                  const rid = run.id ?? run.run_id ?? "";
                  const expanded = expandedRun === rid;
                  return (
                    <div key={rid} className="py-3">
                      <button
                        onClick={() => setExpandedRun(expanded ? null : rid)}
                        className="w-full flex items-start justify-between gap-3 text-left"
                      >
                        <div className="flex-1 min-w-0">
                          <p className="text-sm text-gray-800 truncate">{run.request ?? "—"}</p>
                          <p className="text-xs text-gray-400 mt-0.5">
                            {run.created_at ? new Date(run.created_at).toLocaleString() : ""}
                          </p>
                        </div>
                        <div className="flex items-center gap-2 shrink-0">
                          <span className={`text-xs font-medium px-2 py-0.5 rounded-full ${STATUS_COLORS[run.status] ?? "bg-gray-100 text-gray-700"}`}>
                            {run.status}
                          </span>
                          {expanded ? <ChevronUp className="h-4 w-4 text-gray-400" /> : <ChevronDown className="h-4 w-4 text-gray-400" />}
                        </div>
                      </button>
                      {expanded && run.answer && (
                        <div className="mt-2 rounded-lg bg-gray-50 border border-gray-200 px-4 py-3 text-sm text-gray-800 whitespace-pre-wrap max-h-60 overflow-y-auto">
                          {run.answer}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )
          )}
        </div>

        <div className="flex items-center justify-end gap-3 border-t border-gray-100 px-6 py-4">
          <button
            onClick={onClose}
            className="rounded-lg border border-gray-200 px-4 py-2 text-sm font-medium text-gray-600 hover:bg-gray-50"
          >
            {result ? "Close" : "Cancel"}
          </button>
          {tab === "run" && !result && (
            <button
              onClick={handleRun}
              disabled={running || !request.trim()}
              className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50 flex items-center gap-2"
            >
              {running ? <><Loader2 className="h-4 w-4 animate-spin" /> Running…</> : <><Play className="h-4 w-4" /> Run</>}
            </button>
          )}
          {tab === "run" && result && (
            <button
              onClick={() => { setResult(null); setRequest(""); }}
              className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700"
            >
              Run again
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

// ── Create / Edit Modal ───────────────────────────────────────────────────────

// ── Multi-select tag picker ───────────────────────────────────────────────────

function TagPicker({
  label,
  selected,
  options,
  onChange,
  placeholder,
}: {
  label: string;
  selected: string[];
  options: string[];
  onChange: (v: string[]) => void;
  placeholder?: string;
}) {
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  const filtered = options.filter(
    (o) => o.toLowerCase().includes(search.toLowerCase()) && !selected.includes(o)
  );
  function toggle(item: string) {
    onChange(selected.includes(item) ? selected.filter((s) => s !== item) : [...selected, item]);
  }
  return (
    <div>
      <label className="block text-xs font-medium text-gray-500 mb-1">{label}</label>
      <div className="rounded-lg border border-gray-300 bg-white min-h-[38px] px-2 py-1.5 flex flex-wrap gap-1 cursor-text focus-within:border-blue-500"
        onClick={() => setOpen(true)}>
        {selected.map((s) => (
          <span key={s} className="inline-flex items-center gap-1 bg-blue-100 text-blue-700 text-xs px-2 py-0.5 rounded-full">
            {s}
            <button type="button" onClick={(e) => { e.stopPropagation(); toggle(s); }} className="hover:text-blue-900">×</button>
          </span>
        ))}
        <input
          className="flex-1 min-w-[120px] text-sm outline-none bg-transparent"
          placeholder={selected.length ? "" : placeholder}
          value={search}
          onFocus={() => setOpen(true)}
          onBlur={() => setTimeout(() => setOpen(false), 150)}
          onChange={(e) => setSearch(e.target.value)}
        />
      </div>
      {open && (filtered.length > 0 || search) && (
        <div className="relative z-50">
          <div className="absolute left-0 right-0 mt-1 max-h-48 overflow-y-auto rounded-lg border border-gray-200 bg-white shadow-lg">
            {filtered.length === 0 && (
              <div className="px-3 py-2 text-xs text-gray-400">No matches</div>
            )}
            {filtered.map((o) => (
              <button key={o} type="button" onMouseDown={() => { toggle(o); setSearch(""); }}
                className="w-full text-left px-3 py-2 text-sm hover:bg-blue-50 hover:text-blue-700">
                {o}
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

// ── Create / Edit Modal ───────────────────────────────────────────────────────

function AgentModal({
  token,
  existing,
  onClose,
  onSaved,
}: {
  token: string;
  existing: Agent | null;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [name, setName] = useState(existing?.name ?? "");
  const [version, setVersion] = useState(existing?.version ?? "1.0");
  const [owner, setOwner] = useState(existing?.owner ?? "");
  const [purpose, setPurpose] = useState(existing?.purpose ?? "");
  const [riskClass, setRiskClass] = useState<string>(existing?.risk_class ?? "medium");
  const [allowedTools, setAllowedTools] = useState<string[]>(existing?.allowed_tools ?? []);
  const [forbiddenActions, setForbiddenActions] = useState<string[]>(existing?.forbidden_actions ?? []);
  const [requiredApprovals, setRequiredApprovals] = useState<string[]>(existing?.required_approvals ?? []);
  const [dataScope, setDataScope] = useState<string[]>(existing?.data_scope ?? []);
  const [maxTokens, setMaxTokens] = useState(String(existing?.max_tokens_per_call ?? 4000));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [availableTools, setAvailableTools] = useState<string[]>([]);
  const [availableScopes, setAvailableScopes] = useState<string[]>([]);

  useEffect(() => {
    fetch("/api/bridge/status", { headers: { Authorization: `Bearer ${token}` } })
      .then(r => r.json())
      .then(d => {
        const tools: string[] = (d.tools ?? []).map((t: { name: string }) => t.name);
        setAvailableTools(tools);
        // derive scopes from tool name prefixes (e.g. "get_order" → "orders")
        const rawCategories: string[] = (d.tools ?? []).map((t: { category?: string; name: string }) =>
          t.category ?? t.name.replace(/^(get|list|create|update|delete|post|put|patch)_?/, "").split("_")[0]
        ).filter(Boolean);
        const categories = Array.from(new Set(rawCategories));
        setAvailableScopes(categories);
      })
      .catch(() => {});
  }, [token]);

  async function handleSave() {
    if (!name.trim() || !owner.trim() || !purpose.trim()) {
      setError("Name, owner, and purpose are required.");
      return;
    }
    setSaving(true);
    setError(null);
    const body = {
      name: name.trim(),
      version: version.trim(),
      owner: owner.trim(),
      purpose: purpose.trim(),
      risk_class: riskClass,
      allowed_tools: allowedTools,
      forbidden_actions: forbiddenActions,
      required_approvals: requiredApprovals,
      data_scope: dataScope,
      max_tokens_per_call: parseInt(maxTokens) || 4000,
    };
    try {
      if (existing) {
        await updateAgent(token, existing.id, body);
      } else {
        await createAgent(token, body);
      }
      onSaved();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Save failed");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
      <div className="w-full max-w-xl rounded-2xl bg-white shadow-2xl overflow-hidden">
        <div className="flex items-center justify-between border-b border-gray-100 px-6 py-4">
          <h2 className="font-semibold text-gray-900">
            {existing ? "Edit Agent" : "Register Agent"}
          </h2>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600">
            ✕
          </button>
        </div>

        <div className="px-6 py-5 space-y-4 max-h-[70vh] overflow-y-auto">
          {error && (
            <div className="rounded-lg bg-red-50 border border-red-200 px-4 py-2 text-sm text-red-700">
              {error}
            </div>
          )}

          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-medium text-gray-500 mb-1">
                Name <span className="text-red-500">*</span>
              </label>
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500"
                placeholder="invoice-processor"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-500 mb-1">Version</label>
              <input
                value={version}
                onChange={(e) => setVersion(e.target.value)}
                className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500"
                placeholder="1.0"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-gray-500 mb-1">
              Owner <span className="text-red-500">*</span>
            </label>
            <input
              value={owner}
              onChange={(e) => setOwner(e.target.value)}
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500"
              placeholder="finance-team"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-gray-500 mb-1">
              Purpose <span className="text-red-500">*</span>
            </label>
            <textarea
              rows={2}
              value={purpose}
              onChange={(e) => setPurpose(e.target.value)}
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500 resize-none"
              placeholder="Processes and approves vendor invoices under $10k"
            />
          </div>

          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-medium text-gray-500 mb-1">Risk Class</label>
              <select
                value={riskClass}
                onChange={(e) => setRiskClass(e.target.value)}
                className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500 bg-white"
              >
                <option value="low">Low</option>
                <option value="medium">Medium</option>
                <option value="high">High</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-500 mb-1">
                Max Tokens / Call
              </label>
              <input
                type="number"
                value={maxTokens}
                onChange={(e) => setMaxTokens(e.target.value)}
                className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500"
              />
            </div>
          </div>

          <TagPicker
            label="Allowed Tools"
            selected={allowedTools}
            options={availableTools}
            onChange={setAllowedTools}
            placeholder={availableTools.length ? "Search and select tools…" : "Type a tool name…"}
          />

          <TagPicker
            label="Forbidden Actions"
            selected={forbiddenActions}
            options={availableTools}
            onChange={setForbiddenActions}
            placeholder={availableTools.length ? "Search and select actions to block…" : "Type an action name…"}
          />

          <TagPicker
            label="Required Approvals"
            selected={requiredApprovals}
            options={allowedTools.length ? allowedTools : availableTools}
            onChange={setRequiredApprovals}
            placeholder="Select from allowed tools…"
          />

          <TagPicker
            label="Data Scope"
            selected={dataScope}
            options={availableScopes}
            onChange={setDataScope}
            placeholder={availableScopes.length ? "Search categories…" : "Type a scope…"}
          />
        </div>

        <div className="flex items-center justify-end gap-3 border-t border-gray-100 px-6 py-4">
          <button
            onClick={onClose}
            className="rounded-lg border border-gray-200 px-4 py-2 text-sm font-medium text-gray-600 hover:bg-gray-50"
          >
            Cancel
          </button>
          <button
            onClick={handleSave}
            disabled={saving}
            className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50 flex items-center gap-2"
          >
            {saving ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" /> Saving…
              </>
            ) : existing ? (
              "Save Changes"
            ) : (
              "Register Agent"
            )}
          </button>
        </div>
      </div>
    </div>
  );
}

// ── Main Page ─────────────────────────────────────────────────────────────────

export default function AgentsPage() {
  const { token } = useAuth();
  const [agents, setAgents] = useState<Agent[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [showCreate, setShowCreate] = useState(false);
  const [editingAgent, setEditingAgent] = useState<Agent | null>(null);
  const [runningAgent, setRunningAgent] = useState<Agent | null>(null);
  const [expandedId, setExpandedId] = useState<string | null>(null);

  async function refresh() {
    if (!token) return;
    setLoading(true);
    try {
      setAgents(await listAgents(token));
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to load agents");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    refresh();
  }, [token]); // eslint-disable-line

  async function handleDelete(agent: Agent) {
    if (!token || !confirm(`Delete agent "${agent.name}"? This cannot be undone.`)) return;
    try {
      await deleteAgent(token, agent.id);
      setAgents((prev) => prev.filter((a) => a.id !== agent.id));
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Delete failed");
    }
  }

  return (
    <div className="max-w-5xl mx-auto px-6 py-8">
      {/* Header */}
      <div className="mb-6 flex items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold text-gray-900">Agents</h1>
          <p className="text-sm text-gray-500 mt-0.5">
            Register AI agents with trust boundaries and run them through the policy engine.
          </p>
        </div>
        <button
          onClick={() => setShowCreate(true)}
          className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 flex items-center gap-2 shrink-0"
        >
          <Bot className="h-4 w-4" /> Register Agent
        </button>
      </div>

      {/* Error */}
      {error && (
        <div className="mb-4 rounded-lg bg-red-50 border border-red-200 px-4 py-2 text-sm text-red-700">
          {error}
        </div>
      )}

      {/* Loading */}
      {loading ? (
        <div className="flex items-center justify-center py-20">
          <Loader2 className="h-6 w-6 animate-spin text-gray-400" />
        </div>
      ) : agents.length === 0 ? (
        <div className="rounded-xl border-2 border-dashed border-gray-200 py-20 text-center">
          <Bot className="mx-auto h-10 w-10 text-gray-300 mb-3" />
          <p className="text-sm font-medium text-gray-500">No agents registered yet</p>
          <p className="text-xs text-gray-400 mt-1">
            Register an agent to define its trust boundaries and allowed tools.
          </p>
        </div>
      ) : (
        <div className="flex flex-col gap-3">
          {agents.map((agent) => {
            const expanded = expandedId === agent.id;
            return (
              <div
                key={agent.id}
                className="rounded-xl border border-gray-200 bg-white overflow-hidden"
              >
                {/* Row */}
                <div className="flex items-center gap-4 px-5 py-4">
                  <Bot className="h-5 w-5 text-gray-400 shrink-0" />

                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="font-medium text-gray-900 text-sm">{agent.name}</span>
                      <span className="text-xs text-gray-400">v{agent.version}</span>
                      <span
                        className={`text-xs font-medium px-2 py-0.5 rounded-full ${
                          RISK_COLORS[agent.risk_class] ?? "bg-gray-100 text-gray-700"
                        }`}
                      >
                        {agent.risk_class} risk
                      </span>
                      {!agent.is_active && (
                        <span className="text-xs font-medium px-2 py-0.5 rounded-full bg-gray-100 text-gray-500">
                          inactive
                        </span>
                      )}
                    </div>
                    <p className="text-xs text-gray-500 truncate mt-0.5">{agent.purpose}</p>
                  </div>

                  <div className="flex items-center gap-1.5 shrink-0">
                    <button
                      onClick={() => setRunningAgent(agent)}
                      className="flex items-center gap-1.5 rounded-lg bg-green-50 border border-green-200 px-3 py-1.5 text-xs font-medium text-green-700 hover:bg-green-100"
                    >
                      <Play className="h-3.5 w-3.5" /> Run
                    </button>
                    <button
                      onClick={() => setEditingAgent(agent)}
                      className="rounded-lg p-1.5 text-gray-400 hover:text-blue-600 hover:bg-blue-50"
                    >
                      <Pencil className="h-4 w-4" />
                    </button>
                    <button
                      onClick={() => handleDelete(agent)}
                      className="rounded-lg p-1.5 text-gray-400 hover:text-red-600 hover:bg-red-50"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                    <button
                      onClick={() => setExpandedId(expanded ? null : agent.id)}
                      className="rounded-lg p-1.5 text-gray-400 hover:text-gray-600 hover:bg-gray-100"
                    >
                      {expanded ? (
                        <ChevronUp className="h-4 w-4" />
                      ) : (
                        <ChevronDown className="h-4 w-4" />
                      )}
                    </button>
                  </div>
                </div>

                {/* Expanded details */}
                {expanded && (
                  <div className="border-t border-gray-100 bg-gray-50 px-5 py-4">
                    <div className="grid grid-cols-2 gap-x-8 gap-y-3 text-xs">
                      <Detail label="Owner" value={agent.owner} />
                      <Detail label="Max Tokens / Call" value={String(agent.max_tokens_per_call)} />
                      <Detail
                        label="Allowed Tools"
                        value={agent.allowed_tools.length ? agent.allowed_tools.join(", ") : "—"}
                      />
                      <Detail
                        label="Forbidden Actions"
                        value={
                          agent.forbidden_actions.length
                            ? agent.forbidden_actions.join(", ")
                            : "—"
                        }
                      />
                      <Detail
                        label="Required Approvals"
                        value={
                          agent.required_approvals.length
                            ? agent.required_approvals.join(", ")
                            : "—"
                        }
                      />
                      <Detail
                        label="Data Scope"
                        value={agent.data_scope.length ? agent.data_scope.join(", ") : "—"}
                      />
                      <Detail
                        label="Registered"
                        value={new Date(agent.created_at).toLocaleDateString()}
                      />
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {/* Modals */}
      {showCreate && (
        <AgentModal
          token={token!}
          existing={null}
          onClose={() => setShowCreate(false)}
          onSaved={() => {
            setShowCreate(false);
            refresh();
          }}
        />
      )}
      {editingAgent && (
        <AgentModal
          token={token!}
          existing={editingAgent}
          onClose={() => setEditingAgent(null)}
          onSaved={() => {
            setEditingAgent(null);
            refresh();
          }}
        />
      )}
      {runningAgent && (
        <RunModal
          token={token!}
          agent={runningAgent}
          onClose={() => setRunningAgent(null)}
        />
      )}
    </div>
  );
}

function Detail({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <span className="text-gray-400 font-medium">{label}: </span>
      <span className="text-gray-700">{value}</span>
    </div>
  );
}
