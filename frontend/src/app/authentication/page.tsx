"use client";

import { useEffect, useState } from "react";
import {
  createAuthProvider, deleteAuthProvider, listAuthProviders,
  testAuthProvider, updateAuthProvider,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { AuthProvider } from "@/lib/types";

// ── Pre-built templates ───────────────────────────────────────────────────────

const TEMPLATES: Record<string, Partial<AuthProvider>> = {
  azure_ad: {
    name: "Microsoft Azure AD",
    provider_type: "oidc",
    issuer_url: "https://login.microsoftonline.com/{tenant-id}/v2.0",
    scopes: ["openid", "email", "profile"],
    email_claim: "email",
    roles_claim: "roles",
    department_claim: "department",
    default_roles: ["support_agent"],
  },
  okta: {
    name: "Okta",
    provider_type: "oidc",
    issuer_url: "https://{your-domain}.okta.com/oauth2/default",
    scopes: ["openid", "email", "profile", "groups"],
    email_claim: "email",
    roles_claim: "groups",
    default_roles: ["support_agent"],
  },
  google: {
    name: "Google Workspace",
    provider_type: "oidc",
    issuer_url: "https://accounts.google.com",
    scopes: ["openid", "email", "profile"],
    email_claim: "email",
    default_roles: ["support_agent"],
  },
  auth0: {
    name: "Auth0",
    provider_type: "oidc",
    issuer_url: "https://{your-domain}.auth0.com/",
    scopes: ["openid", "email", "profile"],
    email_claim: "email",
    default_roles: ["support_agent"],
  },
  ping: {
    name: "Ping Identity",
    provider_type: "oidc",
    issuer_url: "https://auth.pingone.com/{environment-id}/as",
    scopes: ["openid", "email", "profile"],
    email_claim: "email",
    default_roles: ["support_agent"],
  },
  erp: {
    name: "ERP / Internal System",
    provider_type: "credential_delegation",
    login_url: "https://erp.company.com/api/auth/login",
    username_field: "email",
    password_field: "password",
    email_claim: "email",
    roles_claim: "roles",
    department_claim: "department",
    default_roles: ["support_agent"],
    success_http_codes: [200],
  },
  workday: {
    name: "Workday",
    provider_type: "credential_delegation",
    login_url: "https://wd2.myworkday.com/api/v1/auth/login",
    username_field: "username",
    password_field: "password",
    email_claim: "email",
    default_roles: ["support_agent"],
    success_http_codes: [200],
  },
};

const TEMPLATE_LABELS: Record<string, string> = {
  azure_ad: "Microsoft Azure AD",
  okta: "Okta",
  google: "Google Workspace",
  auth0: "Auth0",
  ping: "Ping Identity",
  erp: "ERP / Internal System",
  workday: "Workday",
};

const PROVIDER_TYPE_LABELS: Record<string, string> = {
  credential_delegation: "ERP / Custom Login",
  oidc: "SSO / OIDC",
};

const BLANK: Partial<AuthProvider> = {
  name: "",
  provider_type: "oidc",
  is_active: true,
  priority: 0,
  domain_filter: [],
  scopes: ["openid", "email", "profile"],
  email_claim: "email",
  default_roles: ["support_agent"],
  success_http_codes: [200],
  extra_body: {},
  extra_params: {},
  request_headers: {},
  role_mapping: {},
};

export default function AuthenticationPage() {
  const { token } = useAuth();
  const [providers, setProviders] = useState<AuthProvider[]>([]);
  const [editing, setEditing] = useState<Partial<AuthProvider> | null>(null);
  const [isNew, setIsNew] = useState(false);
  const [showTemplates, setShowTemplates] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [testEmail, setTestEmail] = useState("");
  const [testPw, setTestPw] = useState("");
  const [testResult, setTestResult] = useState<Record<string, unknown> | null>(null);
  const [testingId, setTestingId] = useState<string | null>(null);

  const load = () => {
    if (!token) return;
    listAuthProviders(token).then((r) => setProviders(r.providers)).catch(() => {});
  };

  useEffect(() => { load(); }, [token]);

  const save = async () => {
    if (!token || !editing) return;
    setSaving(true);
    setError("");
    try {
      if (isNew) await createAuthProvider(token, editing);
      else await updateAuthProvider(token, editing.id!, editing);
      setEditing(null);
      load();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Save failed");
    } finally {
      setSaving(false);
    }
  };

  const remove = async (id: string) => {
    if (!token || !confirm("Delete this authentication provider?")) return;
    await deleteAuthProvider(token, id);
    load();
  };

  const runTest = async (p: AuthProvider) => {
    if (!token) return;
    setTestResult(null);
    setTestingId(p.id);
    const r = await testAuthProvider(token, p.id, testEmail, p.provider_type === "oidc" ? undefined : testPw);
    setTestResult(r as Record<string, unknown>);
  };

  const startFromTemplate = (key: string) => {
    setEditing({ ...BLANK, ...TEMPLATES[key] });
    setIsNew(true);
    setShowTemplates(false);
    setError("");
  };

  const field = (key: keyof AuthProvider, label: string, placeholder?: string, hint?: string) => (
    <div>
      <label className="block text-xs font-medium text-gray-500 mb-1">{label}</label>
      <input
        className="w-full border border-gray-300 rounded px-3 py-2 text-sm"
        value={(editing?.[key] as string) ?? ""}
        placeholder={placeholder}
        onChange={(e) => setEditing((p) => ({ ...p, [key]: e.target.value }))}
      />
      {hint && <p className="text-xs text-gray-400 mt-1">{hint}</p>}
    </div>
  );

  return (
    <div className="p-6 max-w-5xl mx-auto">
      <div className="flex items-center justify-between mb-6">
        <div>
          <h1 className="text-2xl font-bold">Authentication</h1>
          <p className="text-sm text-gray-500 mt-1">
            Configure how users authenticate. Supports any SSO provider (Azure AD, Okta, Google)
            and any system with a login endpoint (ERP, HR, Workday).
          </p>
        </div>
        <button
          onClick={() => setShowTemplates(true)}
          className="bg-blue-600 text-white px-4 py-2 rounded text-sm hover:bg-blue-700"
        >
          + Add Provider
        </button>
      </div>

      {/* How it works */}
      <div className="bg-blue-50 border border-blue-200 rounded-lg p-4 mb-6 text-sm text-blue-800">
        <strong>How login works:</strong> User types their email → AgentTrust checks the domain →
        shows SSO button for OIDC providers or password field for ERP/custom systems.
        Users are auto-provisioned on first login — no manual import needed.
        Roles and department sync from the external system on every login.
      </div>

      {/* Provider list */}
      {providers.length === 0 ? (
        <div className="text-center py-16 text-gray-400 border-2 border-dashed rounded-xl">
          No authentication providers yet.
          <br />
          <button onClick={() => setShowTemplates(true)} className="mt-3 text-blue-600 hover:underline text-sm">
            Add your first provider →
          </button>
        </div>
      ) : (
        <div className="space-y-4">
          {providers.map((p) => (
            <div key={p.id} className="border rounded-xl p-5 bg-white shadow-sm">
              <div className="flex items-start justify-between">
                <div className="space-y-1">
                  <div className="flex items-center gap-2">
                    <span className="font-semibold text-gray-900">{p.name}</span>
                    <span className={`text-xs px-2 py-0.5 rounded-full font-medium ${
                      p.is_active ? "bg-green-100 text-green-700" : "bg-gray-100 text-gray-500"
                    }`}>
                      {p.is_active ? "Active" : "Disabled"}
                    </span>
                    <span className="text-xs px-2 py-0.5 rounded-full bg-blue-100 text-blue-700 font-medium">
                      {PROVIDER_TYPE_LABELS[p.provider_type] ?? p.provider_type}
                    </span>
                    {p.priority !== undefined && (
                      <span className="text-xs text-gray-400">Priority {p.priority}</span>
                    )}
                  </div>

                  {p.provider_type === "oidc" && p.issuer_url && (
                    <div className="text-xs text-gray-500 font-mono">{p.issuer_url}</div>
                  )}
                  {p.provider_type === "credential_delegation" && p.login_url && (
                    <div className="text-xs text-gray-500 font-mono">{p.login_url}</div>
                  )}

                  {p.domain_filter && p.domain_filter.length > 0 && (
                    <div className="flex gap-1 flex-wrap mt-1">
                      {p.domain_filter.map((d) => (
                        <span key={d} className="text-xs bg-gray-100 text-gray-600 px-2 py-0.5 rounded">
                          @{d.replace("@", "")}
                        </span>
                      ))}
                    </div>
                  )}

                  {p.provider_type === "oidc" && p.callback_url && (
                    <div className="mt-2 p-2 bg-amber-50 border border-amber-200 rounded text-xs">
                      <span className="font-medium text-amber-800">Register this redirect URI in your provider:</span>
                      <div className="font-mono text-amber-700 mt-0.5 break-all">{p.callback_url}</div>
                    </div>
                  )}
                </div>

                <div className="flex gap-2 ml-4 shrink-0">
                  <button
                    onClick={() => { setEditing({ ...p }); setIsNew(false); setError(""); }}
                    className="text-xs border px-3 py-1.5 rounded hover:bg-gray-50"
                  >Edit</button>
                  <button
                    onClick={() => remove(p.id)}
                    className="text-xs border border-red-200 text-red-600 px-3 py-1.5 rounded hover:bg-red-50"
                  >Delete</button>
                </div>
              </div>

              {/* Test panel */}
              <div className="mt-3 pt-3 border-t border-gray-100">
                <div className="text-xs font-medium text-gray-500 mb-2">
                  {p.provider_type === "oidc" ? "Test OIDC discovery" : "Test credentials"}
                </div>
                <div className="flex gap-2 items-end flex-wrap">
                  <div>
                    <label className="text-xs text-gray-400 block mb-1">Email</label>
                    <input
                      className="border rounded px-2 py-1 text-sm w-52"
                      placeholder="user@example.com"
                      value={testingId === p.id ? testEmail : ""}
                      onChange={(e) => { setTestingId(p.id); setTestEmail(e.target.value); setTestResult(null); }}
                    />
                  </div>
                  {p.provider_type === "credential_delegation" && (
                    <div>
                      <label className="text-xs text-gray-400 block mb-1">Password</label>
                      <input
                        type="password"
                        className="border rounded px-2 py-1 text-sm w-44"
                        placeholder="••••••••"
                        value={testingId === p.id ? testPw : ""}
                        onChange={(e) => { setTestingId(p.id); setTestPw(e.target.value); setTestResult(null); }}
                      />
                    </div>
                  )}
                  <button
                    onClick={() => runTest(p)}
                    className="bg-gray-800 text-white text-xs px-3 py-1.5 rounded hover:bg-gray-700"
                  >
                    Test
                  </button>
                </div>

                {testingId === p.id && testResult && (
                  <div className={`mt-3 p-3 rounded text-xs font-mono ${
                    (testResult.accepted || testResult.reachable)
                      ? "bg-green-50 border border-green-200 text-green-800"
                      : "bg-red-50 border border-red-200 text-red-700"
                  }`}>
                    <div className="font-semibold mb-1">
                      {testResult.reachable !== undefined
                        ? (testResult.reachable ? "✓ OIDC provider reachable" : "✗ Cannot reach provider")
                        : (testResult.accepted ? "✓ Credentials accepted" : "✗ Credentials rejected")
                      }
                    </div>
                    <pre className="whitespace-pre-wrap break-words">
                      {JSON.stringify(testResult, null, 2)}
                    </pre>
                  </div>
                )}
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Template picker modal */}
      {showTemplates && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50 p-4">
          <div className="bg-white rounded-xl shadow-2xl w-full max-w-lg">
            <div className="p-6">
              <h2 className="text-lg font-bold mb-1">Choose a provider template</h2>
              <p className="text-sm text-gray-500 mb-5">Start from a pre-configured template or build from scratch.</p>
              <div className="grid grid-cols-2 gap-3">
                {Object.entries(TEMPLATE_LABELS).map(([key, label]) => (
                  <button
                    key={key}
                    onClick={() => startFromTemplate(key)}
                    className="text-left p-3 border rounded-lg hover:border-blue-500 hover:bg-blue-50 transition-colors"
                  >
                    <div className="font-medium text-sm">{label}</div>
                    <div className="text-xs text-gray-400 mt-0.5">
                      {TEMPLATES[key].provider_type === "oidc" ? "SSO / OIDC" : "Credential delegation"}
                    </div>
                  </button>
                ))}
                <button
                  onClick={() => { setEditing({ ...BLANK }); setIsNew(true); setShowTemplates(false); }}
                  className="text-left p-3 border border-dashed rounded-lg hover:border-gray-400 transition-colors"
                >
                  <div className="font-medium text-sm text-gray-600">Custom</div>
                  <div className="text-xs text-gray-400 mt-0.5">Configure from scratch</div>
                </button>
              </div>
              <button
                onClick={() => setShowTemplates(false)}
                className="mt-4 text-sm text-gray-500 hover:text-gray-700"
              >
                Cancel
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Edit / Create modal */}
      {editing && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50 p-4">
          <div className="bg-white rounded-xl shadow-2xl w-full max-w-2xl max-h-[92vh] overflow-y-auto">
            <div className="p-6">
              <h2 className="text-lg font-bold mb-5">
                {isNew ? "New Authentication Provider" : `Edit — ${editing.name}`}
              </h2>

              <div className="space-y-5">
                {/* Basic */}
                <div className="grid grid-cols-2 gap-4">
                  {field("name", "Provider name", "Azure AD")}
                  <div>
                    <label className="block text-xs font-medium text-gray-500 mb-1">Type</label>
                    <select
                      className="w-full border border-gray-300 rounded px-3 py-2 text-sm"
                      value={editing.provider_type ?? "oidc"}
                      onChange={(e) => setEditing((p) => ({ ...p, provider_type: e.target.value as AuthProvider["provider_type"] }))}
                    >
                      <option value="oidc">SSO / OIDC (Azure AD, Okta, Google…)</option>
                      <option value="credential_delegation">ERP / Custom Login Endpoint</option>
                    </select>
                  </div>
                </div>

                <div className="grid grid-cols-3 gap-4">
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
                  <div>
                    <label className="block text-xs font-medium text-gray-500 mb-1">Priority</label>
                    <input
                      type="number"
                      className="w-full border border-gray-300 rounded px-3 py-2 text-sm"
                      value={editing.priority ?? 0}
                      onChange={(e) => setEditing((p) => ({ ...p, priority: parseInt(e.target.value) || 0 }))}
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-gray-500 mb-1">Email domains</label>
                    <input
                      className="w-full border border-gray-300 rounded px-3 py-2 text-sm"
                      placeholder="acme.com, acme.org"
                      value={(editing.domain_filter ?? []).join(", ")}
                      onChange={(e) => setEditing((p) => ({
                        ...p,
                        domain_filter: e.target.value.split(",").map((s) => s.trim().replace("@", "")).filter(Boolean),
                      }))}
                    />
                    <p className="text-xs text-gray-400 mt-1">Empty = applies to all users</p>
                  </div>
                </div>

                <hr />

                {/* OIDC fields */}
                {editing.provider_type === "oidc" && (
                  <div className="space-y-4">
                    <h3 className="text-sm font-semibold text-gray-700">OIDC / OAuth2 Configuration</h3>
                    {field("issuer_url", "Issuer URL", "https://login.microsoftonline.com/{tenant}/v2.0",
                      "The base URL of your identity provider. AgentTrust auto-discovers all endpoints from {issuer}/.well-known/openid-configuration")}
                    <div className="grid grid-cols-2 gap-4">
                      {field("client_id", "Client ID", "xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx")}
                      {field("client_secret", "Client Secret", "••••••••••••••••")}
                    </div>
                    <div>
                      <label className="block text-xs font-medium text-gray-500 mb-1">Scopes</label>
                      <input
                        className="w-full border border-gray-300 rounded px-3 py-2 text-sm"
                        value={(editing.scopes ?? []).join(" ")}
                        placeholder="openid email profile"
                        onChange={(e) => setEditing((p) => ({ ...p, scopes: e.target.value.split(/\s+/).filter(Boolean) }))}
                      />
                    </div>
                    <div>
                      <label className="block text-xs font-medium text-gray-500 mb-1">
                        Extra authorization parameters (JSON)
                      </label>
                      <textarea
                        className="w-full border border-gray-300 rounded px-3 py-2 text-sm font-mono"
                        rows={2}
                        value={JSON.stringify(editing.extra_params ?? {}, null, 2)}
                        placeholder={'{\n  "prompt": "select_account"\n}'}
                        onChange={(e) => {
                          try { setEditing((p) => ({ ...p, extra_params: JSON.parse(e.target.value) })); } catch {}
                        }}
                      />
                      <p className="text-xs text-gray-400 mt-1">
                        Added to the OAuth2 authorization URL.
                        Common: <code>prompt=select_account</code> (Azure — force account picker),
                        <code>hd=acme.com</code> (Google — restrict to domain),
                        <code>acr_values=...</code> (Okta — step-up auth).
                      </p>
                    </div>

                    {editing.id && (
                      <div className="p-3 bg-amber-50 border border-amber-200 rounded text-xs">
                        <span className="font-medium text-amber-800">Register this exact redirect URI in your provider:</span>
                        <div className="font-mono text-amber-700 mt-1 break-all">
                          {`http://localhost:8000/v1/auth/providers/${editing.id}/oauth2/callback`}
                        </div>
                      </div>
                    )}
                  </div>
                )}

                {/* Credential delegation fields */}
                {editing.provider_type === "credential_delegation" && (
                  <div className="space-y-4">
                    <h3 className="text-sm font-semibold text-gray-700">Login Endpoint Configuration</h3>
                    {field("login_url", "Login URL", "https://erp.company.com/api/auth/login")}
                    <div className="grid grid-cols-2 gap-4">
                      {field("username_field", "Username field name", "email")}
                      {field("password_field", "Password field name", "password")}
                    </div>

                    <div>
                      <label className="block text-xs font-medium text-gray-500 mb-1">
                        Extra body fields (JSON)
                      </label>
                      <textarea
                        className="w-full border border-gray-300 rounded px-3 py-2 text-sm font-mono"
                        rows={3}
                        value={JSON.stringify(editing.extra_body ?? {}, null, 2)}
                        placeholder={'{\n  "tenant_code": "ACME",\n  "company_id": "001"\n}'}
                        onChange={(e) => {
                          try { setEditing((p) => ({ ...p, extra_body: JSON.parse(e.target.value) })); } catch {}
                        }}
                      />
                      <p className="text-xs text-gray-400 mt-1">
                        Static fields merged into every login request — use for tenant codes, company IDs, API versions, or any required system-specific field.
                      </p>
                    </div>

                    <div>
                      <label className="block text-xs font-medium text-gray-500 mb-1">
                        Request headers (JSON)
                      </label>
                      <textarea
                        className="w-full border border-gray-300 rounded px-3 py-2 text-sm font-mono"
                        rows={2}
                        value={JSON.stringify(editing.request_headers ?? {}, null, 2)}
                        placeholder={'{\n  "X-API-Version": "2024-01"\n}'}
                        onChange={(e) => {
                          try { setEditing((p) => ({ ...p, request_headers: JSON.parse(e.target.value) })); } catch {}
                        }}
                      />
                      <p className="text-xs text-gray-400 mt-1">
                        Custom HTTP headers sent with every login request (e.g. API version headers, custom auth tokens for the system&apos;s own auth layer).
                      </p>
                    </div>

                    <div>
                      <label className="block text-xs font-medium text-gray-500 mb-1">
                        Success HTTP codes
                      </label>
                      <input
                        className="w-full border border-gray-300 rounded px-3 py-2 text-sm"
                        value={(editing.success_http_codes ?? [200]).join(", ")}
                        placeholder="200"
                        onChange={(e) => setEditing((p) => ({
                          ...p,
                          success_http_codes: e.target.value.split(",").map((s) => parseInt(s.trim())).filter(Boolean),
                        }))}
                      />
                      <p className="text-xs text-gray-400 mt-1">HTTP codes that mean login succeeded. Default: 200.</p>
                    </div>
                  </div>
                )}

                <hr />

                {/* Claim mapping */}
                <div className="space-y-4">
                  <h3 className="text-sm font-semibold text-gray-700">Claim Mapping</h3>
                  <p className="text-xs text-gray-400 -mt-2">
                    Map fields from the {editing.provider_type === "oidc" ? "ID token" : "login response"} to AgentTrust user fields. Use dot notation for nested fields (e.g. <code>user.email</code>).
                  </p>
                  <div className="grid grid-cols-3 gap-4">
                    {field("email_claim", "Email field", "email")}
                    {field("roles_claim", "Roles field", "roles")}
                    {field("department_claim", "Department field", "department")}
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
                    <p className="text-xs text-gray-400 mt-1">Used when the provider doesn&apos;t return roles.</p>
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-gray-500 mb-1">Role mapping (JSON)</label>
                    <textarea
                      className="w-full border border-gray-300 rounded px-3 py-2 text-sm font-mono"
                      rows={3}
                      value={JSON.stringify(editing.role_mapping ?? {}, null, 2)}
                      placeholder='{"Finance Manager": "finance_controller", "IT Admin": "admin"}'
                      onChange={(e) => {
                        try { setEditing((p) => ({ ...p, role_mapping: JSON.parse(e.target.value) })); } catch {}
                      }}
                    />
                    <p className="text-xs text-gray-400 mt-1">Map provider role names to AgentTrust roles.</p>
                  </div>
                </div>
              </div>

              {error && <p className="mt-4 text-sm text-red-600">{error}</p>}

              <div className="flex justify-end gap-3 mt-6 pt-4 border-t">
                <button onClick={() => setEditing(null)} className="px-4 py-2 text-sm border rounded hover:bg-gray-50">
                  Cancel
                </button>
                <button
                  onClick={save}
                  disabled={saving}
                  className="px-4 py-2 text-sm bg-blue-600 text-white rounded hover:bg-blue-700 disabled:opacity-60"
                >
                  {saving ? "Saving…" : isNew ? "Create Provider" : "Save Changes"}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
