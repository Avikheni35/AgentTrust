"use client";

import {
  Bot,
  ChevronDown,
  ChevronUp,
  Loader2,
  Pencil,
  Play,
  Trash2,
} from "lucide-react";
import { useEffect, useState } from "react";
import {
  createAgent,
  deleteAgent,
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

// ── Helpers ───────────────────────────────────────────────────────────────────

function csvToArray(s: string): string[] {
  return s
    .split(",")
    .map((x) => x.trim())
    .filter(Boolean);
}

function arrayToCsv(arr: string[]): string {
  return arr.join(", ");
}

// ── Run Modal ─────────────────────────────────────────────────────────────────

function RunModal({
  token,
  agent,
  onClose,
}: {
  token: string;
  agent: Agent;
  onClose: () => void;
}) {
  const [request, setRequest] = useState("");
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState<AgentRun | null>(null);
  const [error, setError] = useState<string | null>(null);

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
          <h2 className="font-semibold text-gray-900">Run — {agent.name}</h2>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600">
            ✕
          </button>
        </div>

        <div className="px-6 py-5 space-y-4">
          {error && (
            <div className="rounded-lg bg-red-50 border border-red-200 px-4 py-2 text-sm text-red-700">
              {error}
            </div>
          )}

          {!result ? (
            <>
              <div>
                <label className="block text-xs font-medium text-gray-500 mb-1">
                  Request
                </label>
                <textarea
                  rows={4}
                  value={request}
                  onChange={(e) => setRequest(e.target.value)}
                  placeholder="Describe what you want the agent to do…"
                  className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500 resize-none"
                />
              </div>
            </>
          ) : (
            <div className="space-y-3">
              <div className="flex items-center gap-2">
                <span
                  className={`text-xs font-medium px-2 py-0.5 rounded-full ${
                    result.status === "complete"
                      ? "bg-green-100 text-green-700"
                      : result.status === "pending_approval"
                      ? "bg-yellow-100 text-yellow-700"
                      : "bg-gray-100 text-gray-700"
                  }`}
                >
                  {result.status}
                </span>
              </div>
              {result.answer && (
                <div>
                  <p className="text-xs font-medium text-gray-500 mb-1">Answer</p>
                  <div className="rounded-lg bg-gray-50 border border-gray-200 px-4 py-3 text-sm text-gray-800 whitespace-pre-wrap">
                    {result.answer}
                  </div>
                </div>
              )}
              {result.approval_task_id && (
                <div className="rounded-lg bg-yellow-50 border border-yellow-200 px-4 py-3 text-sm text-yellow-800">
                  Approval required — task ID:{" "}
                  <code className="font-mono">{result.approval_task_id}</code>
                </div>
              )}
            </div>
          )}
        </div>

        <div className="flex items-center justify-end gap-3 border-t border-gray-100 px-6 py-4">
          <button
            onClick={onClose}
            className="rounded-lg border border-gray-200 px-4 py-2 text-sm font-medium text-gray-600 hover:bg-gray-50"
          >
            {result ? "Close" : "Cancel"}
          </button>
          {!result && (
            <button
              onClick={handleRun}
              disabled={running || !request.trim()}
              className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50 flex items-center gap-2"
            >
              {running ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" /> Running…
                </>
              ) : (
                <>
                  <Play className="h-4 w-4" /> Run
                </>
              )}
            </button>
          )}
        </div>
      </div>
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
  const [allowedTools, setAllowedTools] = useState(arrayToCsv(existing?.allowed_tools ?? []));
  const [forbiddenActions, setForbiddenActions] = useState(
    arrayToCsv(existing?.forbidden_actions ?? [])
  );
  const [requiredApprovals, setRequiredApprovals] = useState(
    arrayToCsv(existing?.required_approvals ?? [])
  );
  const [dataScope, setDataScope] = useState(arrayToCsv(existing?.data_scope ?? []));
  const [maxTokens, setMaxTokens] = useState(String(existing?.max_tokens_per_call ?? 4000));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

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
      allowed_tools: csvToArray(allowedTools),
      forbidden_actions: csvToArray(forbiddenActions),
      required_approvals: csvToArray(requiredApprovals),
      data_scope: csvToArray(dataScope),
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

          <div>
            <label className="block text-xs font-medium text-gray-500 mb-1">
              Allowed Tools{" "}
              <span className="text-gray-400 font-normal">(comma-separated)</span>
            </label>
            <input
              value={allowedTools}
              onChange={(e) => setAllowedTools(e.target.value)}
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500"
              placeholder="get_invoice, approve_payment"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-gray-500 mb-1">
              Forbidden Actions{" "}
              <span className="text-gray-400 font-normal">(comma-separated)</span>
            </label>
            <input
              value={forbiddenActions}
              onChange={(e) => setForbiddenActions(e.target.value)}
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500"
              placeholder="delete_record, bulk_export"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-gray-500 mb-1">
              Required Approvals{" "}
              <span className="text-gray-400 font-normal">(comma-separated actions)</span>
            </label>
            <input
              value={requiredApprovals}
              onChange={(e) => setRequiredApprovals(e.target.value)}
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500"
              placeholder="approve_payment"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-gray-500 mb-1">
              Data Scope{" "}
              <span className="text-gray-400 font-normal">(comma-separated)</span>
            </label>
            <input
              value={dataScope}
              onChange={(e) => setDataScope(e.target.value)}
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500"
              placeholder="finance, invoices"
            />
          </div>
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
