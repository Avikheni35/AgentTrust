"use client";

import { useEffect, useState } from "react";
import {
  createExternalAgent,
  deleteExternalAgent,
  listCheckpoints,
  listExternalAgents,
  rotateAgentSecret,
  updateExternalAgent,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { CheckpointRecord, ExternalAgent } from "@/lib/types";

const RISK_COLORS: Record<string, string> = {
  low: "bg-green-100 text-green-800",
  medium: "bg-yellow-100 text-yellow-800",
  high: "bg-red-100 text-red-800",
};

const DECISION_COLORS: Record<string, string> = {
  allow: "bg-green-100 text-green-700",
  deny: "bg-red-100 text-red-700",
  pending: "bg-yellow-100 text-yellow-700",
};

function SecretReveal({ secret, label }: { secret: string; label: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="mt-3 rounded-lg border border-amber-300 bg-amber-50 p-3">
      <p className="mb-1 text-xs font-medium text-amber-800">
        {label} — shown once, copy now
      </p>
      <div className="flex items-center gap-2">
        <code className="flex-1 break-all rounded bg-white px-2 py-1 text-xs font-mono text-slate-800 border border-amber-200">
          {secret}
        </code>
        <button
          onClick={() => { navigator.clipboard.writeText(secret); setCopied(true); setTimeout(() => setCopied(false), 2000); }}
          className="shrink-0 rounded bg-amber-600 px-2 py-1 text-xs text-white hover:bg-amber-700"
        >
          {copied ? "Copied!" : "Copy"}
        </button>
      </div>
    </div>
  );
}

function CreateModal({ onClose, onCreate }: { onClose: () => void; onCreate: (a: ExternalAgent & { callback_secret: string }) => void }) {
  const { token } = useAuth();
  const [form, setForm] = useState({
    name: "", description: "", endpoint_url: "", callback_url: "",
    auth_type: "bearer", risk_class: "medium",
  });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError("");
    try {
      const created = await createExternalAgent(token!, form);
      onCreate(created);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to create agent");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40">
      <div className="w-full max-w-lg rounded-xl bg-white p-6 shadow-xl">
        <h2 className="mb-4 text-lg font-semibold text-slate-800">Register External Agent</h2>
        <form onSubmit={submit} className="space-y-3">
          <input required placeholder="Agent name *" value={form.name}
            onChange={e => setForm(f => ({ ...f, name: e.target.value }))}
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500" />
          <input placeholder="Description" value={form.description}
            onChange={e => setForm(f => ({ ...f, description: e.target.value }))}
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500" />
          <input placeholder="Agent endpoint URL (optional — for AgentTrust to call it)" value={form.endpoint_url}
            onChange={e => setForm(f => ({ ...f, endpoint_url: e.target.value }))}
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500" />
          <input placeholder="Callback URL (AgentTrust notifies this URL on approval decisions)" value={form.callback_url}
            onChange={e => setForm(f => ({ ...f, callback_url: e.target.value }))}
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500" />
          <div className="flex gap-3">
            <select value={form.auth_type} onChange={e => setForm(f => ({ ...f, auth_type: e.target.value }))}
              className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500">
              <option value="bearer">Bearer token</option>
              <option value="api_key">API key</option>
              <option value="none">No auth</option>
            </select>
            <select value={form.risk_class} onChange={e => setForm(f => ({ ...f, risk_class: e.target.value }))}
              className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500">
              <option value="low">Low risk</option>
              <option value="medium">Medium risk</option>
              <option value="high">High risk</option>
            </select>
          </div>
          {error && <p className="text-sm text-red-600">{error}</p>}
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={onClose}
              className="rounded-lg border border-slate-300 px-4 py-2 text-sm hover:bg-slate-50">
              Cancel
            </button>
            <button type="submit" disabled={loading}
              className="rounded-lg bg-blue-600 px-4 py-2 text-sm text-white hover:bg-blue-700 disabled:opacity-50">
              {loading ? "Registering…" : "Register"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

function CheckpointsPanel({ agent, token }: { agent: ExternalAgent; token: string }) {
  const [records, setRecords] = useState<CheckpointRecord[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    listCheckpoints(token, agent.id)
      .then(setRecords)
      .finally(() => setLoading(false));
  }, [agent.id, token]);

  if (loading) return <p className="text-xs text-slate-500 mt-2">Loading checkpoints…</p>;
  if (!records.length) return <p className="text-xs text-slate-400 mt-2">No checkpoints yet.</p>;

  return (
    <div className="mt-3 overflow-hidden rounded-lg border border-slate-200">
      <table className="w-full text-xs">
        <thead className="bg-slate-50">
          <tr>
            <th className="px-3 py-2 text-left font-medium text-slate-600">Action</th>
            <th className="px-3 py-2 text-left font-medium text-slate-600">Decision</th>
            <th className="px-3 py-2 text-left font-medium text-slate-600">User</th>
            <th className="px-3 py-2 text-left font-medium text-slate-600">When</th>
          </tr>
        </thead>
        <tbody>
          {records.map(r => (
            <tr key={r.checkpoint_id} className="border-t border-slate-100">
              <td className="px-3 py-2 font-mono text-slate-700">{r.action}</td>
              <td className="px-3 py-2">
                <span className={`rounded px-1.5 py-0.5 font-medium ${DECISION_COLORS[r.decision] ?? ""}`}>
                  {r.decision}
                </span>
              </td>
              <td className="px-3 py-2 text-slate-500">{r.user_email ?? "—"}</td>
              <td className="px-3 py-2 text-slate-400">
                {r.created_at ? new Date(r.created_at).toLocaleString() : "—"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function ExternalAgentsPage() {
  const { token } = useAuth();
  const [agents, setAgents] = useState<ExternalAgent[]>([]);
  const [loading, setLoading] = useState(true);
  const [showCreate, setShowCreate] = useState(false);
  const [newSecret, setNewSecret] = useState<{ agentId: string; secret: string } | null>(null);
  const [expanded, setExpanded] = useState<string | null>(null);

  async function load() {
    if (!token) return;
    try {
      const data = await listExternalAgents(token);
      setAgents(data);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { load(); }, [token]);

  async function handleCreate(created: ExternalAgent & { callback_secret: string }) {
    setShowCreate(false);
    setNewSecret({ agentId: created.id, secret: created.callback_secret });
    setAgents(prev => [created, ...prev]);
  }

  async function handleToggle(agent: ExternalAgent) {
    if (!token) return;
    const updated = await updateExternalAgent(token, agent.id, { is_active: !agent.is_active });
    setAgents(prev => prev.map(a => a.id === agent.id ? updated : a));
  }

  async function handleDelete(agent: ExternalAgent) {
    if (!token || !confirm(`Delete external agent "${agent.name}"?`)) return;
    await deleteExternalAgent(token, agent.id);
    setAgents(prev => prev.filter(a => a.id !== agent.id));
  }

  async function handleRotateSecret(agent: ExternalAgent) {
    if (!token || !confirm("Rotate callback secret? The old secret stops working immediately.")) return;
    const { callback_secret } = await rotateAgentSecret(token, agent.id);
    setNewSecret({ agentId: agent.id, secret: callback_secret });
  }

  if (loading) return <div className="p-8 text-slate-500">Loading…</div>;

  return (
    <div className="p-8">
      <div className="mb-6 flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">External Agents</h1>
          <p className="mt-1 text-sm text-slate-500">
            Register your existing AI agents here. They call{" "}
            <code className="rounded bg-slate-100 px-1 py-0.5 text-xs">POST /api/checkpoint</code>{" "}
            before every action to get an allow / deny / approval decision from AgentTrust.
          </p>
        </div>
        <button
          onClick={() => setShowCreate(true)}
          className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700"
        >
          + Register Agent
        </button>
      </div>

      {/* Integration instructions */}
      <div className="mb-6 rounded-xl border border-blue-200 bg-blue-50 p-4 text-sm text-blue-900">
        <p className="mb-2 font-semibold">How your agent connects</p>
        <ol className="list-decimal list-inside space-y-1 text-blue-800">
          <li>Register your agent here and copy the callback secret.</li>
          <li>Before each action, POST to <code className="bg-blue-100 px-1 rounded text-xs">/api/checkpoint</code> with your MCP token and the action details.</li>
          <li>AgentTrust returns <code className="bg-blue-100 px-1 rounded text-xs">allow</code>, <code className="bg-blue-100 px-1 rounded text-xs">deny</code>, or <code className="bg-blue-100 px-1 rounded text-xs">pending</code>.</li>
          <li>For <code className="bg-blue-100 px-1 rounded text-xs">pending</code>: wait for a webhook callback to your registered URL, or poll <code className="bg-blue-100 px-1 rounded text-xs">GET /api/checkpoint/{"{id}"}</code>.</li>
          <li>Verify callbacks with HMAC-SHA256 using the callback secret (<code className="bg-blue-100 px-1 rounded text-xs">X-AgentTrust-Signature</code> header).</li>
        </ol>
      </div>

      {agents.length === 0 ? (
        <div className="rounded-xl border-2 border-dashed border-slate-200 p-12 text-center">
          <p className="text-slate-500">No external agents registered yet.</p>
          <button onClick={() => setShowCreate(true)}
            className="mt-3 rounded-lg bg-blue-600 px-4 py-2 text-sm text-white hover:bg-blue-700">
            Register your first agent
          </button>
        </div>
      ) : (
        <div className="space-y-3">
          {agents.map(agent => (
            <div key={agent.id} className="rounded-xl border border-slate-200 bg-white shadow-sm">
              <div className="flex items-start justify-between p-4">
                <div className="flex-1">
                  <div className="flex items-center gap-2">
                    <h3 className="font-semibold text-slate-800">{agent.name}</h3>
                    <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${RISK_COLORS[agent.risk_class] ?? ""}`}>
                      {agent.risk_class}
                    </span>
                    {!agent.is_active && (
                      <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs text-slate-500">
                        inactive
                      </span>
                    )}
                  </div>
                  {agent.description && (
                    <p className="mt-0.5 text-sm text-slate-500">{agent.description}</p>
                  )}
                  <div className="mt-1 flex gap-4 text-xs text-slate-400">
                    {agent.callback_url && <span>Callback: {agent.callback_url}</span>}
                    {agent.endpoint_url && <span>Endpoint: {agent.endpoint_url}</span>}
                  </div>
                </div>
                <div className="flex items-center gap-2 ml-4">
                  <button
                    onClick={() => setExpanded(expanded === agent.id ? null : agent.id)}
                    className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs hover:bg-slate-50"
                  >
                    {expanded === agent.id ? "Hide" : "Checkpoints"}
                  </button>
                  <button
                    onClick={() => handleRotateSecret(agent)}
                    className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs hover:bg-slate-50"
                  >
                    Rotate Secret
                  </button>
                  <button
                    onClick={() => handleToggle(agent)}
                    className={`rounded-lg px-3 py-1.5 text-xs font-medium ${
                      agent.is_active
                        ? "bg-slate-100 text-slate-700 hover:bg-slate-200"
                        : "bg-green-100 text-green-700 hover:bg-green-200"
                    }`}
                  >
                    {agent.is_active ? "Disable" : "Enable"}
                  </button>
                  <button
                    onClick={() => handleDelete(agent)}
                    className="rounded-lg bg-red-50 px-3 py-1.5 text-xs text-red-600 hover:bg-red-100"
                  >
                    Delete
                  </button>
                </div>
              </div>

              {/* One-time secret reveal after create or rotate */}
              {newSecret?.agentId === agent.id && (
                <div className="border-t border-slate-100 px-4 pb-4">
                  <SecretReveal secret={newSecret.secret} label="Callback signing secret" />
                  <button
                    onClick={() => setNewSecret(null)}
                    className="mt-2 text-xs text-slate-400 hover:text-slate-600"
                  >
                    I&apos;ve saved it — dismiss
                  </button>
                </div>
              )}

              {/* Checkpoint history */}
              {expanded === agent.id && token && (
                <div className="border-t border-slate-100 px-4 pb-4">
                  <p className="mt-3 mb-1 text-xs font-semibold text-slate-600 uppercase tracking-wide">
                    Recent Checkpoints
                  </p>
                  <CheckpointsPanel agent={agent} token={token} />
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {showCreate && <CreateModal onClose={() => setShowCreate(false)} onCreate={handleCreate} />}
    </div>
  );
}
