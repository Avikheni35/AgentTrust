"use client";

import { useEffect, useState } from "react";
import {
  createAuthAdapter, deleteAuthAdapter, listAuthAdapters,
  testAuthAdapter, updateAuthAdapter,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { AuthAdapter } from "@/lib/types";

const BLANK: Partial<AuthAdapter> = {
  name: "",
  is_active: true,
  login_url: "",
  username_field: "email",
  password_field: "password",
  email_response_field: "email",
  roles_response_field: "roles",
  department_response_field: "department",
  default_roles: ["support_agent"],
  success_http_codes: [200],
  extra_body: {},
  request_headers: {},
};

export default function AuthAdaptersPage() {
  const { token } = useAuth();
  const [adapters, setAdapters] = useState<AuthAdapter[]>([]);
  const [editing, setEditing] = useState<Partial<AuthAdapter> | null>(null);
  const [isNew, setIsNew] = useState(false);
  const [testEmail, setTestEmail] = useState("");
  const [testPw, setTestPw] = useState("");
  const [testResult, setTestResult] = useState<unknown>(null);
  const [testingId, setTestingId] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  const load = () => {
    if (!token) return;
    listAuthAdapters(token).then((r) => setAdapters(r.adapters)).catch(() => {});
  };

  useEffect(() => { load(); }, [token]);

  const save = async () => {
    if (!token || !editing) return;
    setSaving(true);
    setError("");
    try {
      if (isNew) {
        await createAuthAdapter(token, editing);
      } else {
        await updateAuthAdapter(token, editing.id!, editing);
      }
      setEditing(null);
      load();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Save failed");
    } finally {
      setSaving(false);
    }
  };

  const remove = async (id: string) => {
    if (!token || !confirm("Delete this auth adapter?")) return;
    await deleteAuthAdapter(token, id);
    load();
  };

  const runTest = async (id: string) => {
    if (!token) return;
    setTestResult(null);
    setTestingId(id);
    const r = await testAuthAdapter(token, id, testEmail, testPw);
    setTestResult(r);
  };

  const field = (key: keyof AuthAdapter, label: string, placeholder?: string) => (
    <div>
      <label className="block text-xs font-medium text-gray-500 mb-1">{label}</label>
      <input
        className="w-full border border-gray-300 rounded px-3 py-2 text-sm"
        value={(editing?.[key] as string) ?? ""}
        placeholder={placeholder}
        onChange={(e) => setEditing((p) => ({ ...p, [key]: e.target.value }))}
      />
    </div>
  );

  return (
    <div className="p-6 max-w-5xl mx-auto">
      <div className="flex items-center justify-between mb-6">
        <div>
          <h1 className="text-2xl font-bold">Auth Adapters</h1>
          <p className="text-sm text-gray-500 mt-1">
            Let users log in with credentials from any external system (ERP, HR, LDAP gateway).
            Their password is never stored in AgentTrust.
          </p>
        </div>
        <button
          onClick={() => { setEditing({ ...BLANK }); setIsNew(true); setError(""); }}
          className="bg-blue-600 text-white px-4 py-2 rounded text-sm hover:bg-blue-700"
        >
          + Add Adapter
        </button>
      </div>

      {/* How it works callout */}
      <div className="bg-blue-50 border border-blue-200 rounded-lg p-4 mb-6 text-sm text-blue-800">
        <strong>How it works:</strong> When a user logs in, AgentTrust first checks for a local password.
        If none exists, it forwards the credentials to each active adapter in order.
        The first adapter that accepts them provisions the user automatically — roles and department sync on every login.
      </div>

      {/* Adapter list */}
      {adapters.length === 0 ? (
        <div className="text-center py-16 text-gray-400 border-2 border-dashed rounded-xl">
          No auth adapters configured. Add one to let your ERP or HR system users log in directly.
        </div>
      ) : (
        <div className="space-y-4">
          {adapters.map((a) => (
            <div key={a.id} className="border rounded-xl p-5 bg-white shadow-sm">
              <div className="flex items-start justify-between mb-3">
                <div>
                  <div className="flex items-center gap-2">
                    <span className="font-semibold text-gray-900">{a.name}</span>
                    <span className={`text-xs px-2 py-0.5 rounded-full font-medium ${
                      a.is_active ? "bg-green-100 text-green-700" : "bg-gray-100 text-gray-500"
                    }`}>
                      {a.is_active ? "Active" : "Disabled"}
                    </span>
                  </div>
                  <div className="text-xs text-gray-500 mt-1 font-mono">{a.login_url}</div>
                  <div className="text-xs text-gray-400 mt-1">
                    Default roles: {a.default_roles?.join(", ")} ·
                    Fields: <span className="font-mono">{a.username_field}</span> / <span className="font-mono">{a.password_field}</span>
                  </div>
                </div>
                <div className="flex gap-2">
                  <button
                    onClick={() => { setEditing({ ...a }); setIsNew(false); setError(""); }}
                    className="text-xs border px-3 py-1.5 rounded hover:bg-gray-50"
                  >
                    Edit
                  </button>
                  <button
                    onClick={() => remove(a.id)}
                    className="text-xs border border-red-200 text-red-600 px-3 py-1.5 rounded hover:bg-red-50"
                  >
                    Delete
                  </button>
                </div>
              </div>

              {/* Inline test panel */}
              <div className="mt-3 pt-3 border-t border-gray-100">
                <div className="text-xs font-medium text-gray-500 mb-2">Test credentials</div>
                <div className="flex gap-2 items-end flex-wrap">
                  <div>
                    <label className="text-xs text-gray-400 block mb-1">Email</label>
                    <input
                      className="border rounded px-2 py-1 text-sm w-52"
                      placeholder="user@example.com"
                      value={testingId === a.id ? testEmail : ""}
                      onChange={(e) => { setTestingId(a.id); setTestEmail(e.target.value); setTestResult(null); }}
                    />
                  </div>
                  <div>
                    <label className="text-xs text-gray-400 block mb-1">Password</label>
                    <input
                      type="password"
                      className="border rounded px-2 py-1 text-sm w-44"
                      placeholder="••••••••"
                      value={testingId === a.id ? testPw : ""}
                      onChange={(e) => { setTestingId(a.id); setTestPw(e.target.value); setTestResult(null); }}
                    />
                  </div>
                  <button
                    onClick={() => runTest(a.id)}
                    className="bg-gray-800 text-white text-xs px-3 py-1.5 rounded hover:bg-gray-700"
                  >
                    Test
                  </button>
                </div>

                {testingId === a.id && testResult && (
                  <div className={`mt-3 p-3 rounded text-xs font-mono ${
                    (testResult as { accepted?: boolean }).accepted
                      ? "bg-green-50 border border-green-200 text-green-800"
                      : "bg-red-50 border border-red-200 text-red-700"
                  }`}>
                    <div className="font-semibold mb-1">
                      {(testResult as { accepted?: boolean }).accepted ? "✓ Accepted" : "✗ Rejected"} ·{" "}
                      HTTP {(testResult as { http_status?: number }).http_status ?? "—"}
                    </div>
                    <pre className="whitespace-pre-wrap break-words">
                      {JSON.stringify((testResult as { response_preview?: unknown }).response_preview ?? testResult, null, 2)}
                    </pre>
                  </div>
                )}
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Edit / Create modal */}
      {editing && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50 p-4">
          <div className="bg-white rounded-xl shadow-2xl w-full max-w-2xl max-h-[90vh] overflow-y-auto">
            <div className="p-6">
              <h2 className="text-lg font-bold mb-5">
                {isNew ? "New Auth Adapter" : `Edit — ${editing.name}`}
              </h2>

              <div className="space-y-4">
                <div className="grid grid-cols-2 gap-4">
                  {field("name", "Adapter name", "Acme ERP")}
                  <div>
                    <label className="block text-xs font-medium text-gray-500 mb-1">Status</label>
                    <select
                      className="w-full border border-gray-300 rounded px-3 py-2 text-sm"
                      value={editing.is_active ? "active" : "disabled"}
                      onChange={(e) => setEditing((p) => ({ ...p, is_active: e.target.value === "active" }))}
                    >
                      <option value="active">Active</option>
                      <option value="disabled">Disabled</option>
                    </select>
                  </div>
                </div>

                {field("login_url", "Login URL", "https://erp.company.com/api/auth/login")}

                <div className="grid grid-cols-2 gap-4">
                  {field("username_field", "Username field name", "email")}
                  {field("password_field", "Password field name", "password")}
                </div>

                <div className="grid grid-cols-3 gap-4">
                  {field("email_response_field", "Email in response", "email")}
                  {field("roles_response_field", "Roles in response", "roles")}
                  {field("department_response_field", "Department in response", "department")}
                </div>

                <div>
                  <label className="block text-xs font-medium text-gray-500 mb-1">Default roles (comma-separated)</label>
                  <input
                    className="w-full border border-gray-300 rounded px-3 py-2 text-sm"
                    value={(editing.default_roles ?? []).join(", ")}
                    placeholder="support_agent"
                    onChange={(e) => setEditing((p) => ({
                      ...p,
                      default_roles: e.target.value.split(",").map((s) => s.trim()).filter(Boolean),
                    }))}
                  />
                  <p className="text-xs text-gray-400 mt-1">
                    Used when the external system&apos;s response doesn&apos;t include roles.
                  </p>
                </div>

                <div>
                  <label className="block text-xs font-medium text-gray-500 mb-1">
                    Extra body fields (JSON)
                  </label>
                  <textarea
                    className="w-full border border-gray-300 rounded px-3 py-2 text-sm font-mono"
                    rows={3}
                    value={JSON.stringify(editing.extra_body ?? {}, null, 2)}
                    placeholder='{"tenantCode": "acme"}'
                    onChange={(e) => {
                      try { setEditing((p) => ({ ...p, extra_body: JSON.parse(e.target.value) })); } catch {}
                    }}
                  />
                  <p className="text-xs text-gray-400 mt-1">Merged into every credential request.</p>
                </div>
              </div>

              {error && <p className="mt-4 text-sm text-red-600">{error}</p>}

              <div className="flex justify-end gap-3 mt-6 pt-4 border-t">
                <button
                  onClick={() => setEditing(null)}
                  className="px-4 py-2 text-sm border rounded hover:bg-gray-50"
                >
                  Cancel
                </button>
                <button
                  onClick={save}
                  disabled={saving}
                  className="px-4 py-2 text-sm bg-blue-600 text-white rounded hover:bg-blue-700 disabled:opacity-60"
                >
                  {saving ? "Saving…" : isNew ? "Create Adapter" : "Save Changes"}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
