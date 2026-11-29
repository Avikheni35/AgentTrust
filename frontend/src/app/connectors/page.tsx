"use client";

import clsx from "clsx";
import { Check, CheckCircle2, ChevronDown, ChevronUp, Copy, Loader2, Pencil, Plus, RefreshCw, Trash2, Unplug, XCircle } from "lucide-react";
import { useEffect, useState } from "react";
import {
  createConnector,
  deleteConnector,
  discoverConnector,
  getConnector,
  getConnectorLogs,
  listConnectors,
  probeConnector,
  triggerSync,
  updateConnector,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { Connector, ConnectorSyncLog, DiscoveredGroup } from "@/lib/types";

const STATUS_COLORS: Record<string, string> = {
  active:   "bg-green-100 text-green-700",
  idle:     "bg-gray-100 text-gray-600",
  syncing:  "bg-blue-100 text-blue-700",
  error:    "bg-red-100 text-red-700",
};

const AUTH_LABELS: Record<string, string> = {
  api_key:   "API Key",
  bearer:    "Bearer Token",
  basic:     "Basic Auth",
  oauth2:    "OAuth 2.0",
  jwt_login: "JWT Login",
};

const SENSITIVITY_OPTIONS = ["public", "internal", "confidential", "restricted"];

type Step = "url" | "auth" | "discover" | "configure" | "done";

function WebhookUrlRow({ connectorId }: { connectorId: string }) {
  const [copied, setCopied] = useState(false);
  const url =
    typeof window !== "undefined"
      ? `${window.location.origin}/api/connectors/${connectorId}/webhook`
      : `/api/connectors/${connectorId}/webhook`;

  function handleCopy() {
    navigator.clipboard.writeText(url);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }

  return (
    <div className="flex items-center gap-2">
      <code className="flex-1 rounded-lg bg-gray-100 px-3 py-1.5 text-xs font-mono text-gray-700 truncate">
        {url}
      </code>
      <button
        onClick={handleCopy}
        className="shrink-0 rounded-lg border border-gray-200 px-2.5 py-1.5 text-xs font-medium text-gray-500 hover:bg-gray-100 flex items-center gap-1.5"
      >
        {copied ? (
          <>
            <Check className="h-3.5 w-3.5 text-green-600" /> Copied
          </>
        ) : (
          <>
            <Copy className="h-3.5 w-3.5" /> Copy
          </>
        )}
      </button>
    </div>
  );
}

export default function ConnectorsPage() {
  const { token } = useAuth();
  const [connectors, setConnectors] = useState<Connector[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [showWizard, setShowWizard] = useState(false);
  const [editingConnector, setEditingConnector] = useState<string | null>(null);
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [logs, setLogs] = useState<Record<string, ConnectorSyncLog[]>>({});
  const [syncing, setSyncing] = useState<Record<string, boolean>>({});

  async function refresh() {
    if (!token) return;
    setLoading(true);
    try { setConnectors(await listConnectors(token)); }
    catch (e: unknown) { setError(e instanceof Error ? e.message : "Failed to load"); }
    finally { setLoading(false); }
  }

  useEffect(() => { refresh(); }, [token]); // eslint-disable-line

  async function handleSync(id: string) {
    if (!token) return;
    setSyncing((p) => ({ ...p, [id]: true }));
    try {
      await triggerSync(token, id);
      setTimeout(refresh, 2000);
    } catch (e: unknown) { setError(e instanceof Error ? e.message : "Sync failed"); }
    finally { setSyncing((p) => ({ ...p, [id]: false })); }
  }

  async function handleDelete(id: string, name: string) {
    if (!token || !confirm(`Delete connector "${name}"? All synced documents from this connector will be removed.`)) return;
    try {
      await deleteConnector(token, id);
      setConnectors((p) => p.filter((c) => c.id !== id));
    } catch (e: unknown) { setError(e instanceof Error ? e.message : "Delete failed"); }
  }

  async function loadLogs(id: string) {
    if (!token || logs[id]) return;
    try {
      const l = await getConnectorLogs(token, id);
      setLogs((p) => ({ ...p, [id]: l }));
    } catch { /* ignore */ }
  }

  function toggleExpand(id: string) {
    if (expandedId === id) { setExpandedId(null); return; }
    setExpandedId(id);
    loadLogs(id);
  }

  return (
    <div className="max-w-5xl mx-auto px-6 py-8">
      <div className="mb-6 flex items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold text-gray-900">Connectors</h1>
          <p className="text-sm text-gray-500">Connect external systems — AgentTrust syncs their data and applies your policies automatically.</p>
        </div>
        <button
          onClick={() => setShowWizard(true)}
          className="flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 transition-colors"
        >
          <Plus className="h-4 w-4" />
          Add connector
        </button>
      </div>

      {error && <div className="mb-4 rounded-lg bg-red-50 border border-red-200 px-4 py-2 text-sm text-red-700">{error}</div>}

      {loading ? (
        <div className="flex items-center justify-center py-20">
          <Loader2 className="h-6 w-6 animate-spin text-gray-400" />
        </div>
      ) : connectors.length === 0 ? (
        <div className="rounded-xl border-2 border-dashed border-gray-200 py-20 text-center">
          <Unplug className="mx-auto mb-3 h-10 w-10 text-gray-300" />
          <p className="text-sm font-medium text-gray-500">No connectors yet</p>
          <p className="text-xs text-gray-400 mt-1">Add your first connector to start syncing external data</p>
        </div>
      ) : (
        <div className="flex flex-col gap-3">
          {connectors.map((c) => (
            <div key={c.id} className="rounded-xl border border-gray-200 bg-white overflow-hidden">
              <div className="flex items-center gap-4 px-5 py-4">
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-3">
                    <span className="font-medium text-gray-900 truncate">{c.name}</span>
                    <span className={clsx("rounded-full px-2 py-0.5 text-xs font-medium", STATUS_COLORS[c.status] ?? STATUS_COLORS.idle)}>
                      {c.status}
                    </span>
                  </div>
                  <div className="mt-0.5 flex items-center gap-3 text-xs text-gray-400">
                    <span className="truncate">{c.base_url}</span>
                    <span>·</span>
                    <span>{AUTH_LABELS[c.auth_type] ?? c.auth_type}</span>
                    <span>·</span>
                    <span>{c.group_count} group{c.group_count !== 1 ? "s" : ""}</span>
                    <span>·</span>
                    <span>{c.total_records?.toLocaleString()} records</span>
                    {c.last_synced_at && <><span>·</span><span>Last synced {new Date(c.last_synced_at).toLocaleString()}</span></>}
                  </div>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <button
                    onClick={() => handleSync(c.id)}
                    disabled={syncing[c.id] || c.status === "syncing"}
                    className="flex items-center gap-1.5 rounded-lg border border-gray-200 px-3 py-1.5 text-xs font-medium text-gray-600 hover:bg-gray-50 disabled:opacity-50 transition-colors"
                  >
                    {syncing[c.id] ? <Loader2 className="h-3 w-3 animate-spin" /> : <RefreshCw className="h-3 w-3" />}
                    Sync now
                  </button>
                  <button
                    onClick={() => setEditingConnector(c.id)}
                    className="rounded-lg border border-gray-200 p-1.5 text-gray-400 hover:bg-blue-50 hover:text-blue-600 transition-colors"
                    title="Edit connector"
                  >
                    <Pencil className="h-4 w-4" />
                  </button>
                  <button
                    onClick={() => toggleExpand(c.id)}
                    className="rounded-lg border border-gray-200 p-1.5 text-gray-400 hover:bg-gray-50 transition-colors"
                  >
                    {expandedId === c.id ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
                  </button>
                  <button
                    onClick={() => handleDelete(c.id, c.name)}
                    className="rounded-lg border border-gray-200 p-1.5 text-gray-400 hover:bg-red-50 hover:text-red-600 transition-colors"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              </div>

              {expandedId === c.id && (
                <div className="border-t border-gray-100 px-5 py-4">
                  {/* Webhook URL */}
                  <div className="mb-4">
                    <p className="text-xs font-semibold text-gray-500 uppercase tracking-wide mb-1.5">Inbound Webhook</p>
                    <p className="text-xs text-gray-400 mb-2">POST any JSON payload to this URL to push a record into the AI index in real time.</p>
                    <WebhookUrlRow connectorId={c.id} />
                  </div>
                  <p className="text-xs font-semibold text-gray-500 uppercase tracking-wide mb-3">Sync History</p>
                  {!logs[c.id] ? (
                    <div className="flex items-center gap-2 text-xs text-gray-400"><Loader2 className="h-3 w-3 animate-spin" /> Loading...</div>
                  ) : logs[c.id].length === 0 ? (
                    <p className="text-xs text-gray-400">No syncs yet</p>
                  ) : (
                    <div className="flex flex-col gap-1.5">
                      {logs[c.id].map((l) => (
                        <div key={l.id} className="flex items-center gap-3 text-xs">
                          {l.status === "success"
                            ? <CheckCircle2 className="h-3.5 w-3.5 text-green-500 shrink-0" />
                            : l.status === "failed"
                            ? <XCircle className="h-3.5 w-3.5 text-red-500 shrink-0" />
                            : <Loader2 className="h-3.5 w-3.5 animate-spin text-blue-500 shrink-0" />}
                          <span className="text-gray-500">{new Date(l.started_at).toLocaleString()}</span>
                          <span className="text-gray-700 font-medium">{l.records_synced} records</span>
                          {l.error && <span className="text-red-600 truncate">{l.error}</span>}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {showWizard && (
        <AddConnectorWizard
          token={token!}
          onClose={() => setShowWizard(false)}
          onCreated={() => { setShowWizard(false); refresh(); }}
        />
      )}
      {editingConnector && (
        <EditConnectorModal
          token={token!}
          connectorId={editingConnector}
          onClose={() => setEditingConnector(null)}
          onSaved={() => { setEditingConnector(null); refresh(); }}
        />
      )}
    </div>
  );
}

// ── Edit Connector Modal ──────────────────────────────────────────────────────

function EditConnectorModal({ token, connectorId, onClose, onSaved }: {
  token: string;
  connectorId: string;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [discovering, setDiscovering] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [name, setName] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [specUrl, setSpecUrl] = useState("");
  const [authType, setAuthType] = useState("api_key");
  const [authConfig, setAuthConfigEdit] = useState<Record<string, string>>({});
  const [groups, setGroups] = useState<{ id?: string; name: string; category: string; enabled: boolean; sensitivity: string; paths: string }[]>([]);
  const [customPrompt, setCustomPrompt] = useState("");

  useEffect(() => {
    getConnector(token, connectorId).then((c) => {
      setName(c.name);
      setBaseUrl(c.base_url);
      setSpecUrl((c as unknown as Record<string, unknown>).spec_url as string ?? "");
      setAuthType(c.auth_type);
      setAuthConfigEdit(((c as unknown as Record<string, unknown>).auth_config ?? {}) as Record<string, string>);
      setGroups((c.endpoint_groups ?? []).map((g) => ({
        id: g.id,
        name: g.name,
        category: g.category,
        enabled: g.enabled,
        sensitivity: g.sensitivity,
        paths: (g.endpoints as { path: string }[]).map((e) => e.path).join("\n"),
      })));
      setCustomPrompt(((c as unknown as Record<string, unknown>).custom_prompt as string) ?? "");
      setLoading(false);
    }).catch(() => { setError("Failed to load connector"); setLoading(false); });
  }, [connectorId, token]); // eslint-disable-line

  function addGroup() {
    setGroups((p) => [...p, { name: "New Group", category: `custom_${Date.now()}`, enabled: true, sensitivity: "internal", paths: "" }]);
  }

  function removeGroup(idx: number) {
    setGroups((p) => p.filter((_, i) => i !== idx));
  }

  async function handleRediscover() {
    setDiscovering(true);
    setError(null);
    try {
      const res = await discoverConnector(token, baseUrl, authType, authConfig, specUrl || undefined) as {
        spec_found: boolean; groups: { name: string; category: string; endpoints: unknown[]; suggested_name_field?: string }[];
      };
      if (!res.spec_found || res.groups.length === 0) {
        setError("No endpoints discovered. Check base URL and spec URL.");
        return;
      }
      setGroups(res.groups.map((g) => ({
        name: g.name,
        category: g.category,
        enabled: true,
        sensitivity: "internal",
        paths: g.endpoints.map((e) => typeof e === "string" ? e : (e as Record<string,string>).path).filter(Boolean).join("\n"),
      })));
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Discovery failed");
    } finally {
      setDiscovering(false);
    }
  }

  async function handleSave() {
    setSaving(true);
    setError(null);
    try {
      const parsedConfig: Record<string, unknown> = authConfig;

      const endpoint_groups = groups.map((g) => ({
        name: g.name,
        category: g.category,
        enabled: g.enabled,
        sensitivity: g.sensitivity,
        endpoints: g.paths.split("\n").map((p) => p.trim()).filter((p) => p.startsWith("/")).map((path) => ({
          path,
          name_field: "id",
          content_fields: ["name", "description", "amount", "status"],
        })),
      }));
      await updateConnector(token, connectorId, { name, base_url: baseUrl, spec_url: specUrl || undefined, auth_type: authType, auth_config: authConfig, endpoint_groups, custom_prompt: customPrompt || undefined });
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
          <h2 className="font-semibold text-gray-900">Edit Connector</h2>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600">✕</button>
        </div>

        <div className="px-6 py-5 space-y-4 max-h-[70vh] overflow-y-auto">
          {error && <div className="rounded-lg bg-red-50 border border-red-200 px-4 py-2 text-sm text-red-700">{error}</div>}
          {loading ? (
            <div className="flex justify-center py-8"><Loader2 className="h-6 w-6 animate-spin text-gray-400" /></div>
          ) : (
            <>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-gray-500 mb-1">Name</label>
                  <input value={name} onChange={(e) => setName(e.target.value)}
                    className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500" />
                </div>
                <div>
                  <label className="block text-xs font-medium text-gray-500 mb-1">Auth type</label>
                  <select value={authType} onChange={(e) => setAuthType(e.target.value)}
                    className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500">
                    <option value="api_key">API Key</option>
                    <option value="bearer">Bearer Token</option>
                    <option value="basic">Basic Auth</option>
                    <option value="oauth2">OAuth 2.0</option>
                    <option value="jwt_login">JWT Login</option>
                  </select>
                </div>
              </div>
              <div>
                <label className="block text-xs font-medium text-gray-500 mb-1">Base URL</label>
                <input value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)}
                  className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500" />
              </div>
              <div>
                <label className="block text-xs font-medium text-gray-500 mb-1">Spec URL <span className="text-gray-400 font-normal">(OpenAPI JSON)</span></label>
                <input value={specUrl} onChange={(e) => setSpecUrl(e.target.value)}
                  placeholder="https://erp.company.com/api-docs.json"
                  className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500" />
              </div>

              {/* Auth config — per-type fields */}
              {authType === "api_key" && (
                <div className="space-y-3">
                  <div>
                    <label className="block text-xs font-medium text-gray-500 mb-1">Header name</label>
                    <input value={authConfig.header ?? "X-API-Key"} onChange={(e) => setAuthConfigEdit((p) => ({ ...p, header: e.target.value }))}
                      className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500" />
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-gray-500 mb-1">API Key</label>
                    <input type="password" value={authConfig.key ?? ""} onChange={(e) => setAuthConfigEdit((p) => ({ ...p, key: e.target.value }))}
                      placeholder="••••••••" className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500" />
                  </div>
                </div>
              )}
              {authType === "bearer" && (
                <div>
                  <label className="block text-xs font-medium text-gray-500 mb-1">Bearer Token</label>
                  <input type="password" value={authConfig.token ?? ""} onChange={(e) => setAuthConfigEdit((p) => ({ ...p, token: e.target.value }))}
                    placeholder="••••••••" className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500" />
                </div>
              )}
              {authType === "basic" && (
                <div className="space-y-3">
                  <div>
                    <label className="block text-xs font-medium text-gray-500 mb-1">Username</label>
                    <input value={authConfig.username ?? ""} onChange={(e) => setAuthConfigEdit((p) => ({ ...p, username: e.target.value }))}
                      className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500" />
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-gray-500 mb-1">Password</label>
                    <input type="password" value={authConfig.password ?? ""} onChange={(e) => setAuthConfigEdit((p) => ({ ...p, password: e.target.value }))}
                      placeholder="••••••••" className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500" />
                  </div>
                </div>
              )}
              {authType === "jwt_login" && (
                <div className="space-y-3">
                  <div>
                    <label className="block text-xs font-medium text-gray-500 mb-1">Username / Email / Phone</label>
                    <input value={authConfig.username ?? ""} onChange={(e) => setAuthConfigEdit((p) => ({ ...p, username: e.target.value }))}
                      className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500" />
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-gray-500 mb-1">Password</label>
                    <input type="password" value={authConfig.password ?? ""} onChange={(e) => setAuthConfigEdit((p) => ({ ...p, password: e.target.value }))}
                      placeholder="••••••••" className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500" />
                  </div>
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label className="block text-xs font-medium text-gray-500 mb-1">Username field <span className="text-gray-400">(default: email)</span></label>
                      <input value={authConfig.username_field ?? ""} onChange={(e) => setAuthConfigEdit((p) => ({ ...p, username_field: e.target.value }))}
                        placeholder="email" className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500" />
                    </div>
                    <div>
                      <label className="block text-xs font-medium text-gray-500 mb-1">Token field <span className="text-gray-400">(default: accessToken)</span></label>
                      <input value={authConfig.token_field ?? ""} onChange={(e) => setAuthConfigEdit((p) => ({ ...p, token_field: e.target.value }))}
                        placeholder="accessToken" className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500" />
                    </div>
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-gray-500 mb-1">Login path <span className="text-gray-400">(default: /api/auth/login)</span></label>
                    <input value={authConfig.login_path ?? ""} onChange={(e) => setAuthConfigEdit((p) => ({ ...p, login_path: e.target.value }))}
                      placeholder="/api/auth/login" className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500" />
                  </div>
                </div>
              )}

              {/* Custom AI prompt */}
              <div>
                <label className="block text-xs font-semibold text-gray-500 uppercase tracking-wide mb-1">
                  Custom AI prompt <span className="text-gray-400 font-normal normal-case">(appended to system prompt)</span>
                </label>
                <textarea
                  rows={3}
                  value={customPrompt}
                  onChange={(e) => setCustomPrompt(e.target.value)}
                  placeholder={"Describe how to use this connector's tools together.\nExample: To create an invoice, call get_customers first to find the customer_id, then call post_invoices with that id."}
                  className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm font-mono outline-none focus:border-blue-500 resize-y"
                />
                <p className="text-xs text-gray-400 mt-1">The AI reads this on every query. Write operational rules: required call sequences, field conventions, what errors mean.</p>
              </div>

              {/* Groups */}
              <div>
                <div className="flex items-center justify-between mb-2">
                  <label className="text-xs font-semibold text-gray-500 uppercase tracking-wide">Endpoint groups</label>
                  <div className="flex items-center gap-3">
                    <button onClick={handleRediscover} disabled={discovering || !baseUrl}
                      className="text-xs text-purple-600 hover:underline disabled:opacity-50">
                      {discovering ? "Discovering…" : "Re-discover from spec"}
                    </button>
                    <button onClick={addGroup} className="text-xs text-blue-600 hover:underline">+ Add group</button>
                  </div>
                </div>
                <div className="space-y-3">
                  {groups.map((g, idx) => (
                    <div key={idx} className="rounded-lg border border-gray-200 px-4 py-3 space-y-2">
                      <div className="flex items-center gap-2">
                        <input type="checkbox" checked={g.enabled}
                          onChange={(e) => setGroups((p) => p.map((x, i) => i === idx ? { ...x, enabled: e.target.checked } : x))}
                          className="h-4 w-4 rounded" />
                        <input value={g.name}
                          onChange={(e) => setGroups((p) => p.map((x, i) => i === idx ? { ...x, name: e.target.value } : x))}
                          className="flex-1 text-sm font-medium text-gray-800 border-0 outline-none bg-transparent" />
                        <select value={g.sensitivity}
                          onChange={(e) => setGroups((p) => p.map((x, i) => i === idx ? { ...x, sensitivity: e.target.value } : x))}
                          className="rounded border border-gray-200 px-2 py-1 text-xs outline-none focus:border-blue-500">
                          {SENSITIVITY_OPTIONS.map((s) => <option key={s} value={s}>{s}</option>)}
                        </select>
                        <button onClick={() => removeGroup(idx)} className="text-gray-300 hover:text-red-500 transition-colors">
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                      <textarea rows={3} value={g.paths}
                        onChange={(e) => setGroups((p) => p.map((x, i) => i === idx ? { ...x, paths: e.target.value } : x))}
                        placeholder="/api/sales-invoices&#10;/api/vendor-invoices"
                        className="w-full rounded border border-gray-200 px-3 py-2 text-xs font-mono outline-none focus:border-blue-500 resize-none" />
                    </div>
                  ))}
                </div>
              </div>
            </>
          )}
        </div>

        <div className="flex items-center justify-end gap-3 border-t border-gray-100 px-6 py-4">
          <button onClick={onClose} className="rounded-lg border border-gray-200 px-4 py-2 text-sm font-medium text-gray-600 hover:bg-gray-50 transition-colors">
            Cancel
          </button>
          <button onClick={handleSave} disabled={saving || loading}
            className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50 transition-colors flex items-center gap-2">
            {saving ? <><Loader2 className="h-4 w-4 animate-spin" />Saving…</> : "Save"}
          </button>
        </div>
      </div>
    </div>
  );
}


// ── Add Connector Wizard ──────────────────────────────────────────────────────

function AddConnectorWizard({ token, onClose, onCreated }: {
  token: string;
  onClose: () => void;
  onCreated: () => void;
}) {
  const [step, setStep] = useState<Step>("url");
  const [name, setName] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [authType, setAuthType] = useState("api_key");
  const [authConfig, setAuthConfig] = useState<Record<string, string>>({});
  const [probing, setProbing] = useState(false);
  const [probeResult, setProbeResult] = useState<{ reachable: boolean; spec_found: boolean; spec_url?: string; endpoint_count?: number; latency_ms?: number; error?: string } | null>(null);
  const [discovering, setDiscovering] = useState(false);
  const [specFound, setSpecFound] = useState(false);
  const [specUrl, setSpecUrl] = useState<string | null>(null);
  const [discoveredGroups, setDiscoveredGroups] = useState<DiscoveredGroup[]>([]);
  const [selectedGroups, setSelectedGroups] = useState<Record<string, { enabled: boolean; sensitivity: string }>>({});
  const [groupPaths, setGroupPaths] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const [createdId, setCreatedId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function handleProbe() {
    setError(null);
    setProbeResult(null);
    setProbing(true);
    try {
      const res = await probeConnector(token, baseUrl, authType, authConfig) as typeof probeResult;
      setProbeResult(res);
    } catch (e: unknown) {
      setProbeResult({ reachable: false, spec_found: false, error: e instanceof Error ? e.message : "Probe failed" });
    } finally {
      setProbing(false);
    }
  }

  async function handleDiscover() {
    setError(null);
    setDiscovering(true);
    try {
      const res = await discoverConnector(token, baseUrl, authType, authConfig, specUrl) as {
        spec_found: boolean; spec_url?: string; groups: DiscoveredGroup[]; message?: string;
      };
      setSpecFound(res.spec_found);
      setSpecUrl(res.spec_url ?? null);
      setDiscoveredGroups(res.groups);
      const sel: Record<string, { enabled: boolean; sensitivity: string }> = {};
      const paths: Record<string, string> = {};
      res.groups.forEach((g) => {
        sel[g.category] = { enabled: true, sensitivity: "internal" };
        paths[g.category] = g.endpoints.map((e) => typeof e === "string" ? e : (e as Record<string,string>).path).join("\n");
      });
      setSelectedGroups(sel);
      setGroupPaths(paths);
      setStep("configure");
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Discovery failed");
      setStep("configure");  // go to manual configure even on failure
    } finally {
      setDiscovering(false);
    }
  }

  function addManualGroup() {
    const cat = `custom_${Date.now()}`;
    setDiscoveredGroups((p) => [...p, { name: "New Group", category: cat, endpoints: [], suggested_name_field: "id", suggested_content_fields: ["name", "description"] }]);
    setSelectedGroups((p) => ({ ...p, [cat]: { enabled: true, sensitivity: "internal" } }));
    setGroupPaths((p) => ({ ...p, [cat]: "" }));
  }

  function updateGroupName(cat: string, name: string) {
    setDiscoveredGroups((p) => p.map((g) => g.category === cat ? { ...g, name } : g));
  }

  async function handleSave() {
    if (!name.trim()) { setError("Give the connector a name."); return; }
    setSaving(true);
    setError(null);
    try {
      const groups = discoveredGroups
        .filter((g) => selectedGroups[g.category]?.enabled)
        .map((g) => {
          // Use edited paths from groupPaths state, falling back to discovered endpoints
          const rawPaths = groupPaths[g.category] ?? "";
          const paths = rawPaths
            .split("\n")
            .map((p) => p.trim())
            .filter((p) => p.length > 0 && p.startsWith("/"));
          const finalPaths = paths.length > 0
            ? paths
            : g.endpoints.map((e) => typeof e === "string" ? e : (e as Record<string,string>).path);
          return {
            name: g.name,
            category: g.category,
            enabled: true,
            sensitivity: selectedGroups[g.category]?.sensitivity ?? "internal",
            endpoints: finalPaths.map((path) => ({
              path,
              name_field: g.suggested_name_field ?? "id",
              content_fields: g.suggested_content_fields ?? [],
            })),
          };
        });
      const created = await createConnector(token, { name, base_url: baseUrl, auth_type: authType, auth_config: authConfig, spec_url: specUrl ?? undefined, endpoint_groups: groups }) as { id: string };
      setCreatedId(created.id);
      setStep("done");
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to save");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
      <div className="w-full max-w-xl rounded-2xl bg-white shadow-2xl overflow-hidden">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-gray-100 px-6 py-4">
          <h2 className="font-semibold text-gray-900">Add Connector</h2>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600">✕</button>
        </div>

        <div className="px-6 py-5 space-y-5 max-h-[70vh] overflow-y-auto">
          {error && <div className="rounded-lg bg-red-50 border border-red-200 px-4 py-2 text-sm text-red-700">{error}</div>}

          {/* Step: URL + Name */}
          <div>
            <label className="block text-xs font-medium text-gray-500 mb-1">Connector name</label>
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g. Company ERP"
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-gray-500 mb-1">Base URL</label>
            <input
              value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
              placeholder="https://erp.yourcompany.com/api/v1"
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-gray-500 mb-1">
              Spec URL <span className="text-gray-400 font-normal">(OpenAPI JSON — optional, overrides auto-discovery)</span>
            </label>
            <input
              value={specUrl ?? ""}
              onChange={(e) => setSpecUrl(e.target.value || null)}
              placeholder="https://erp.yourcompany.com/api-docs.json"
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500"
            />
          </div>

          {/* Auth type */}
          <div>
            <label className="block text-xs font-medium text-gray-500 mb-1">Authentication</label>
            <select
              value={authType}
              onChange={(e) => { setAuthType(e.target.value); setAuthConfig({}); }}
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500"
            >
              <option value="api_key">API Key</option>
              <option value="bearer">Bearer Token (static)</option>
              <option value="basic">Basic Auth</option>
              <option value="oauth2">OAuth 2.0</option>
              <option value="jwt_login">JWT Login (auto-refresh)</option>
            </select>
          </div>

          {/* Auth fields */}
          {authType === "api_key" && (
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-gray-500 mb-1">Header name</label>
                <input
                  value={authConfig.header ?? "X-API-Key"}
                  onChange={(e) => setAuthConfig((p) => ({ ...p, header: e.target.value }))}
                  placeholder="X-API-Key"
                  className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-gray-500 mb-1">API Key</label>
                <input
                  type="password"
                  value={authConfig.key ?? ""}
                  onChange={(e) => setAuthConfig((p) => ({ ...p, key: e.target.value }))}
                  placeholder="••••••••"
                  className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500"
                />
              </div>
            </div>
          )}
          {authType === "bearer" && (
            <div>
              <label className="block text-xs font-medium text-gray-500 mb-1">Token</label>
              <input
                type="password"
                value={authConfig.token ?? ""}
                onChange={(e) => setAuthConfig((p) => ({ ...p, token: e.target.value }))}
                placeholder="••••••••"
                className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500"
              />
            </div>
          )}
          {authType === "basic" && (
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-gray-500 mb-1">Username</label>
                <input
                  value={authConfig.username ?? ""}
                  onChange={(e) => setAuthConfig((p) => ({ ...p, username: e.target.value }))}
                  className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-gray-500 mb-1">Password</label>
                <input
                  type="password"
                  value={authConfig.password ?? ""}
                  onChange={(e) => setAuthConfig((p) => ({ ...p, password: e.target.value }))}
                  placeholder="••••••••"
                  className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500"
                />
              </div>
            </div>
          )}
          {authType === "jwt_login" && (
            <div className="space-y-3">
              <div>
                <label className="block text-xs font-medium text-gray-500 mb-1">Login path</label>
                <input
                  value={authConfig.login_path ?? "/api/auth/login"}
                  onChange={(e) => setAuthConfig((p) => ({ ...p, login_path: e.target.value }))}
                  placeholder="/api/auth/login"
                  className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500"
                />
                <p className="text-xs text-gray-400 mt-0.5">Path called to get a token — relative to base URL or a full URL</p>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-gray-500 mb-1">Username / email</label>
                  <input
                    value={authConfig.username ?? ""}
                    onChange={(e) => setAuthConfig((p) => ({ ...p, username: e.target.value }))}
                    placeholder="service@company.com"
                    className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-gray-500 mb-1">Password</label>
                  <input
                    type="password"
                    value={authConfig.password ?? ""}
                    onChange={(e) => setAuthConfig((p) => ({ ...p, password: e.target.value }))}
                    placeholder="••••••••"
                    className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500"
                  />
                </div>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-gray-500 mb-1">Username field name</label>
                  <input
                    value={authConfig.username_field ?? "email"}
                    onChange={(e) => setAuthConfig((p) => ({ ...p, username_field: e.target.value }))}
                    placeholder="email"
                    className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500"
                  />
                  <p className="text-xs text-gray-400 mt-0.5">Field name in login body</p>
                </div>
                <div>
                  <label className="block text-xs font-medium text-gray-500 mb-1">Token field in response</label>
                  <input
                    value={authConfig.token_field ?? "accessToken"}
                    onChange={(e) => setAuthConfig((p) => ({ ...p, token_field: e.target.value }))}
                    placeholder="accessToken"
                    className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500"
                  />
                  <p className="text-xs text-gray-400 mt-0.5">Field in login response</p>
                </div>
              </div>
              <div>
                <label className="block text-xs font-medium text-gray-500 mb-1">Extra login fields (JSON)</label>
                <input
                  value={authConfig.login_extra_raw ?? ""}
                  onChange={(e) => {
                    const raw = e.target.value;
                    try {
                      const parsed = raw ? JSON.parse(raw) : {};
                      setAuthConfig((p) => ({ ...p, login_extra_raw: raw, login_extra: parsed }));
                    } catch {
                      setAuthConfig((p) => ({ ...p, login_extra_raw: raw }));
                    }
                  }}
                  placeholder='{"tenantCode": "demo"}'
                  className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm font-mono outline-none focus:border-blue-500"
                />
                <p className="text-xs text-gray-400 mt-0.5">Additional fields required by the login endpoint</p>
              </div>
            </div>
          )}

          {/* Test connection */}
          {step !== "configure" && step !== "done" && (
            <div className="space-y-2">
              <button
                onClick={handleProbe}
                disabled={probing || !baseUrl}
                className="w-full rounded-lg border border-gray-300 py-2.5 text-sm font-medium text-gray-700 hover:bg-gray-50 disabled:opacity-50 transition-colors flex items-center justify-center gap-2"
              >
                {probing ? <><Loader2 className="h-4 w-4 animate-spin" />Testing…</> : "Test connection"}
              </button>
              {probeResult && (
                <div className={clsx("rounded-lg px-4 py-3 text-sm", probeResult.reachable ? "bg-green-50 border border-green-200" : "bg-red-50 border border-red-200")}>
                  {probeResult.reachable ? (
                    <div className="flex items-start gap-2">
                      <CheckCircle2 className="h-4 w-4 text-green-600 mt-0.5 shrink-0" />
                      <div>
                        <p className="font-medium text-green-800">Connected ({probeResult.latency_ms}ms)</p>
                        {probeResult.spec_found
                          ? <p className="text-green-700 text-xs mt-0.5">OpenAPI spec found — {probeResult.endpoint_count} endpoints will be auto-discovered</p>
                          : <p className="text-green-700 text-xs mt-0.5">No OpenAPI spec found — you can add endpoint groups manually below</p>}
                      </div>
                    </div>
                  ) : (
                    <div className="flex items-start gap-2">
                      <XCircle className="h-4 w-4 text-red-600 mt-0.5 shrink-0" />
                      <div>
                        <p className="font-medium text-red-800">Cannot connect</p>
                        {probeResult.error && <p className="text-red-700 text-xs mt-0.5">{probeResult.error}</p>}
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {/* Discover button */}
          {step !== "configure" && step !== "done" && (
            <button
              onClick={handleDiscover}
              disabled={discovering || !baseUrl}
              className="w-full rounded-lg bg-blue-600 py-2.5 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50 transition-colors flex items-center justify-center gap-2"
            >
              {discovering ? <><Loader2 className="h-4 w-4 animate-spin" />Discovering endpoints…</> : "Discover & configure endpoints"}
            </button>
          )}

          {/* Done — show webhook URL */}
          {step === "done" && createdId && (
            <div className="rounded-lg bg-green-50 border border-green-200 px-4 py-4 space-y-3">
              <div className="flex items-center gap-2">
                <CheckCircle2 className="h-5 w-5 text-green-600 shrink-0" />
                <p className="font-medium text-green-800">Connector created — syncing in background</p>
              </div>
              <div>
                <p className="text-xs font-medium text-gray-600 mb-1">Webhook URL (optional — for real-time events)</p>
                <p className="text-xs text-gray-500 mb-2">POST any JSON event to this URL and AgentTrust will index it instantly. Configure it in your software&apos;s webhook settings.</p>
                <div className="flex items-center gap-2">
                  <code className="flex-1 rounded bg-gray-100 px-3 py-1.5 text-xs font-mono text-gray-700 truncate">
                    {typeof window !== "undefined" ? window.location.origin : ""}/api/connectors/{createdId}/webhook
                  </code>
                  <button
                    onClick={() => navigator.clipboard.writeText(`${window.location.origin}/api/connectors/${createdId}/webhook`)}
                    className="rounded border border-gray-200 px-2 py-1.5 text-xs text-gray-500 hover:bg-gray-100 shrink-0"
                  >Copy</button>
                </div>
              </div>
            </div>
          )}

          {/* Configure groups */}
          {step === "configure" && (
            <div>
              <div className="flex items-center justify-between mb-2">
                <p className="text-xs font-semibold text-gray-500 uppercase tracking-wide">
                  {specFound ? `Endpoint groups (discovered from spec)` : "Endpoint groups (add manually)"}
                </p>
                <button onClick={addManualGroup} className="text-xs text-blue-600 hover:underline">+ Add group</button>
              </div>
              {discoveredGroups.length === 0 && (
                <p className="text-sm text-gray-400">No groups discovered. Add them manually.</p>
              )}
              <div className="space-y-2">
                {discoveredGroups.map((g) => (
                  <div key={g.category} className="rounded-lg border border-gray-200 px-4 py-3 space-y-2">
                    <div className="flex items-center gap-3">
                      <input
                        type="checkbox"
                        checked={selectedGroups[g.category]?.enabled ?? true}
                        onChange={(e) => setSelectedGroups((p) => ({ ...p, [g.category]: { ...p[g.category], enabled: e.target.checked } }))}
                        className="h-4 w-4 rounded"
                      />
                      <input
                        value={g.name}
                        onChange={(e) => updateGroupName(g.category, e.target.value)}
                        className="font-medium text-sm text-gray-800 flex-1 border-0 outline-none bg-transparent"
                      />
                      <select
                        value={selectedGroups[g.category]?.sensitivity ?? "internal"}
                        onChange={(e) => setSelectedGroups((p) => ({ ...p, [g.category]: { ...p[g.category], sensitivity: e.target.value } }))}
                        disabled={!selectedGroups[g.category]?.enabled}
                        className="rounded border border-gray-200 px-2 py-1 text-xs outline-none focus:border-blue-500 disabled:opacity-50"
                      >
                        {SENSITIVITY_OPTIONS.map((s) => <option key={s} value={s}>{s}</option>)}
                      </select>
                    </div>
                    <div>
                      <label className="block text-xs text-gray-400 mb-1">API paths (one per line, e.g. /api/invoices)</label>
                      <textarea
                        rows={3}
                        value={groupPaths[g.category] ?? ""}
                        onChange={(e) => setGroupPaths((p) => ({ ...p, [g.category]: e.target.value }))}
                        placeholder="/api/sales-invoices&#10;/api/vendor-invoices"
                        className="w-full rounded border border-gray-200 px-3 py-2 text-xs font-mono outline-none focus:border-blue-500 resize-none"
                      />
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="flex items-center justify-end gap-3 border-t border-gray-100 px-6 py-4">
          {step === "done" ? (
            <button onClick={onCreated} className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 transition-colors">
              Done
            </button>
          ) : (
            <>
              <button onClick={onClose} className="rounded-lg border border-gray-200 px-4 py-2 text-sm font-medium text-gray-600 hover:bg-gray-50 transition-colors">
                Cancel
              </button>
              {step === "configure" && (
                <button
                  onClick={handleSave}
                  disabled={saving}
                  className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50 transition-colors flex items-center gap-2"
                >
                  {saving ? <><Loader2 className="h-4 w-4 animate-spin" />Saving…</> : "Save & sync"}
                </button>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
