"use client";

import { useEffect, useState, useCallback } from "react";
import { useAuth } from "@/lib/auth";
import {
  listIdentityProviders,
  createIdentityProvider,
  updateIdentityProvider,
  deleteIdentityProvider,
  testIdentityProvider,
} from "@/lib/api";
import type { IdentityProvider } from "@/lib/types";
import {
  AlertCircle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Loader2,
  Plus,
  ShieldCheck,
  Trash2,
  XCircle,
  Zap,
} from "lucide-react";
import clsx from "clsx";

// ── Empty form ────────────────────────────────────────────────────────────────

const EMPTY: Partial<IdentityProvider> = {
  name: "",
  is_active: true,
  check_url: "",
  http_method: "GET",
  request_headers: {},
  request_body: {},
  success_http_codes: [200],
  active_field: "",
  active_value: "",
  fail_open: true,
};

// ── Component ─────────────────────────────────────────────────────────────────

export default function IdentityProvidersPage() {
  const { token, roles } = useAuth();
  const isAdmin = roles.includes("admin");

  const [providers, setProviders] = useState<IdentityProvider[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [showForm, setShowForm] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [form, setForm] = useState<Partial<IdentityProvider>>(EMPTY);
  const [saving, setSaving] = useState(false);
  const [testEmail, setTestEmail] = useState("");
  const [testingId, setTestingId] = useState<string | null>(null);
  const [testResult, setTestResult] = useState<{ id: string; found: boolean; preview: unknown } | null>(null);
  const [expandedId, setExpandedId] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    setError(null);
    try {
      const res = await listIdentityProviders(token);
      setProviders(res.providers);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to load");
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => { load(); }, [load]);

  if (!isAdmin) {
    return (
      <div className="flex flex-1 items-center justify-center p-8 text-gray-500 text-sm">
        Admin access required.
      </div>
    );
  }

  async function handleSave() {
    if (!token || !form.name || !form.check_url) return;
    setSaving(true);
    try {
      if (editingId) {
        const updated = await updateIdentityProvider(token, editingId, form);
        setProviders((p) => p.map((x) => (x.id === editingId ? updated : x)));
      } else {
        const created = await createIdentityProvider(token, form);
        setProviders((p) => [...p, created]);
      }
      setShowForm(false);
      setEditingId(null);
      setForm(EMPTY);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Save failed");
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete(id: string) {
    if (!token) return;
    try {
      await deleteIdentityProvider(token, id);
      setProviders((p) => p.filter((x) => x.id !== id));
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Delete failed");
    }
  }

  async function handleTest(id: string) {
    if (!token || !testEmail.trim()) return;
    setTestingId(id);
    setTestResult(null);
    try {
      const res = await testIdentityProvider(token, id, testEmail.trim());
      setTestResult({ id, found: res.found, preview: res.response_preview });
    } catch (e: unknown) {
      setTestResult({ id, found: false, preview: { error: e instanceof Error ? e.message : "Test failed" } });
    } finally {
      setTestingId(null);
    }
  }

  function startEdit(p: IdentityProvider) {
    setForm({ ...p });
    setEditingId(p.id);
    setShowForm(true);
  }

  function set(field: keyof IdentityProvider, value: unknown) {
    setForm((f) => ({ ...f, [field]: value }));
  }

  return (
    <div className="flex flex-1 flex-col min-h-0 bg-gray-50">
      {/* Header */}
      <div className="bg-white border-b border-gray-200 px-6 py-4 flex items-center justify-between shrink-0">
        <div>
          <h1 className="text-lg font-semibold text-gray-900 flex items-center gap-2">
            <ShieldCheck className="h-5 w-5 text-blue-500" />
            Identity Providers
          </h1>
          <p className="text-sm text-gray-500 mt-0.5">
            Connect any external system to verify users at login — HR, Workday, SAP, LDAP, or a custom API.
          </p>
        </div>
        <button
          onClick={() => { setShowForm(true); setEditingId(null); setForm(EMPTY); }}
          className="flex items-center gap-2 rounded-lg bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-700 transition-colors"
        >
          <Plus className="h-3.5 w-3.5" />
          Add Provider
        </button>
      </div>

      <div className="flex-1 overflow-y-auto p-6 space-y-4">
        {error && (
          <div className="flex items-center gap-2 rounded-xl bg-red-50 border border-red-200 px-4 py-3 text-sm text-red-700">
            <AlertCircle className="h-4 w-4 shrink-0" />
            {error}
          </div>
        )}

        {/* How it works callout */}
        <div className="rounded-xl border border-blue-100 bg-blue-50 px-4 py-3 text-sm text-blue-800">
          <strong>How it works:</strong> When a user logs in, AgentTrust checks all active providers.
          If none confirm the user, access is denied. Use <code className="bg-blue-100 px-1 rounded">{"{email}"}</code> in
          the URL or body to inject the user's email.
          {" "}If no providers are configured, all Keycloak users are allowed.
        </div>

        {/* Form */}
        {showForm && (
          <div className="rounded-xl border border-gray-200 bg-white p-5 space-y-4">
            <h2 className="font-medium text-gray-800">
              {editingId ? "Edit Provider" : "New Identity Provider"}
            </h2>

            <div className="grid grid-cols-2 gap-4">
              <Field label="Provider Name *">
                <input
                  value={form.name ?? ""}
                  onChange={(e) => set("name", e.target.value)}
                  placeholder="e.g. Acme ERP, Workday, SAP HR"
                  className={inputCls}
                />
              </Field>
              <Field label="HTTP Method">
                <select value={form.http_method ?? "GET"} onChange={(e) => set("http_method", e.target.value)} className={inputCls}>
                  <option>GET</option>
                  <option>POST</option>
                </select>
              </Field>
            </div>

            <Field label={`Check URL * — use {email} as placeholder`}>
              <input
                value={form.check_url ?? ""}
                onChange={(e) => set("check_url", e.target.value)}
                placeholder="http://hr-system/api/users/{email}"
                className={inputCls}
              />
            </Field>

            {form.http_method === "POST" && (
              <Field label="Request Body (JSON — use {email} in values)">
                <textarea
                  rows={3}
                  value={JSON.stringify(form.request_body ?? {}, null, 2)}
                  onChange={(e) => {
                    try { set("request_body", JSON.parse(e.target.value)); } catch { /* invalid JSON — keep editing */ }
                  }}
                  className={`${inputCls} font-mono text-xs`}
                />
              </Field>
            )}

            <div className="grid grid-cols-3 gap-4">
              <Field label="Request Headers (JSON)">
                <textarea
                  rows={2}
                  value={JSON.stringify(form.request_headers ?? {}, null, 2)}
                  onChange={(e) => {
                    try { set("request_headers", JSON.parse(e.target.value)); } catch { /* keep editing */ }
                  }}
                  className={`${inputCls} font-mono text-xs`}
                />
              </Field>
              <Field label="Success HTTP Codes (comma-separated)">
                <input
                  value={(form.success_http_codes ?? [200]).join(", ")}
                  onChange={(e) =>
                    set("success_http_codes", e.target.value.split(",").map((s) => parseInt(s.trim())).filter(Boolean))
                  }
                  placeholder="200"
                  className={inputCls}
                />
              </Field>
              <div className="space-y-3">
                <Field label="Active Field (optional dot path)">
                  <input
                    value={form.active_field ?? ""}
                    onChange={(e) => set("active_field", e.target.value || null)}
                    placeholder="status or data.user.active"
                    className={inputCls}
                  />
                </Field>
                <Field label="Active Value">
                  <input
                    value={form.active_value ?? ""}
                    onChange={(e) => set("active_value", e.target.value || null)}
                    placeholder="active"
                    className={inputCls}
                  />
                </Field>
              </div>
            </div>

            <div className="flex items-center gap-6">
              <label className="flex items-center gap-2 text-sm text-gray-700 cursor-pointer">
                <input
                  type="checkbox"
                  checked={form.is_active ?? true}
                  onChange={(e) => set("is_active", e.target.checked)}
                  className="rounded"
                />
                Active
              </label>
              <label className="flex items-center gap-2 text-sm text-gray-700 cursor-pointer">
                <input
                  type="checkbox"
                  checked={form.fail_open ?? true}
                  onChange={(e) => set("fail_open", e.target.checked)}
                  className="rounded"
                />
                Fail open (allow user if provider is unreachable)
              </label>
            </div>

            <div className="flex gap-2 pt-1">
              <button
                onClick={handleSave}
                disabled={saving || !form.name || !form.check_url}
                className="flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50 transition-colors"
              >
                {saving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                {editingId ? "Save changes" : "Create provider"}
              </button>
              <button
                onClick={() => { setShowForm(false); setEditingId(null); setForm(EMPTY); }}
                className="rounded-lg border border-gray-200 px-4 py-2 text-sm text-gray-600 hover:bg-gray-50 transition-colors"
              >
                Cancel
              </button>
            </div>
          </div>
        )}

        {/* Providers list */}
        {loading ? (
          <div className="flex justify-center py-16">
            <Loader2 className="h-6 w-6 animate-spin text-gray-400" />
          </div>
        ) : providers.length === 0 && !showForm ? (
          <div className="rounded-xl border border-dashed border-gray-300 bg-white px-6 py-12 text-center">
            <ShieldCheck className="h-8 w-8 text-gray-300 mx-auto mb-3" />
            <p className="text-sm font-medium text-gray-600">No identity providers configured</p>
            <p className="text-xs text-gray-400 mt-1 max-w-xs mx-auto">
              All Keycloak users can currently access the system. Add a provider to restrict access to known employees.
            </p>
          </div>
        ) : (
          <div className="space-y-2">
            {providers.map((p) => {
              const expanded = expandedId === p.id;
              const isTestTarget = testResult?.id === p.id;
              return (
                <div key={p.id} className="rounded-xl border border-gray-200 bg-white overflow-hidden">
                  <div className="flex items-center gap-3 px-4 py-3">
                    <button onClick={() => setExpandedId(expanded ? null : p.id)} className="shrink-0 text-gray-400 hover:text-gray-600">
                      {expanded ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
                    </button>

                    <div
                      className={clsx("h-2 w-2 rounded-full shrink-0", p.is_active ? "bg-green-500" : "bg-gray-300")}
                    />

                    <div className="flex-1 min-w-0">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="font-medium text-sm text-gray-800">{p.name}</span>
                        <span className="rounded bg-gray-100 px-1.5 py-0.5 text-xs font-mono text-gray-600">
                          {p.http_method}
                        </span>
                        {!p.is_active && (
                          <span className="rounded-full bg-gray-100 px-2 py-0.5 text-xs text-gray-400">disabled</span>
                        )}
                        {p.fail_open && (
                          <span className="rounded-full bg-amber-50 border border-amber-200 px-2 py-0.5 text-xs text-amber-700">fail-open</span>
                        )}
                      </div>
                      <code className="text-xs text-gray-400 truncate block">{p.check_url}</code>
                    </div>

                    <div className="flex items-center gap-1 shrink-0">
                      <button
                        onClick={() => startEdit(p)}
                        className="rounded px-2 py-1 text-xs text-gray-500 hover:bg-gray-100 transition-colors"
                      >
                        Edit
                      </button>
                      <button
                        onClick={() => handleDelete(p.id)}
                        className="rounded p-1 text-gray-400 hover:text-red-500 hover:bg-red-50 transition-colors"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>

                  {/* Expanded — test panel */}
                  {expanded && (
                    <div className="border-t border-gray-100 px-4 py-3 space-y-3 bg-gray-50">
                      <div className="text-xs text-gray-500 space-y-1">
                        {p.active_field && (
                          <p>Response check: <code className="bg-white border border-gray-200 rounded px-1">{p.active_field}</code> = <code className="bg-white border border-gray-200 rounded px-1">{p.active_value ?? "any"}</code></p>
                        )}
                        <p>Success codes: {p.success_http_codes.join(", ")}</p>
                      </div>

                      <div className="flex items-center gap-2">
                        <input
                          value={testEmail}
                          onChange={(e) => setTestEmail(e.target.value)}
                          placeholder="test@example.com"
                          className="flex-1 rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                        />
                        <button
                          onClick={() => handleTest(p.id)}
                          disabled={testingId === p.id || !testEmail.trim()}
                          className="flex items-center gap-1.5 rounded-lg bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50 transition-colors"
                        >
                          {testingId === p.id ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <Zap className="h-3.5 w-3.5" />
                          )}
                          Test
                        </button>
                      </div>

                      {isTestTarget && testResult && (
                        <div className={clsx(
                          "flex items-start gap-2 rounded-lg border px-3 py-2 text-sm",
                          testResult.found
                            ? "bg-green-50 border-green-200 text-green-800"
                            : "bg-red-50 border-red-200 text-red-800"
                        )}>
                          {testResult.found
                            ? <CheckCircle2 className="h-4 w-4 shrink-0 mt-0.5" />
                            : <XCircle className="h-4 w-4 shrink-0 mt-0.5" />}
                          <div>
                            <p className="font-medium">{testResult.found ? "User found — access would be granted" : "User not found — access would be denied"}</p>
                            {testResult.preview && (
                              <pre className="mt-1 text-xs opacity-70 whitespace-pre-wrap">
                                {JSON.stringify(testResult.preview, null, 2)}
                              </pre>
                            )}
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="space-y-1">
      <label className="block text-xs font-medium text-gray-600">{label}</label>
      {children}
    </div>
  );
}

const inputCls =
  "w-full rounded-lg border border-gray-200 bg-white px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500";
