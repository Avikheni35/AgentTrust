"use client";

import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";

const TOKEN_KEY = "at_token";

interface AuthContextValue {
  token: string | null;
  userEmail: string | null;
  roles: string[];
  tenantId: string | null;
  logout: () => void;
  ready: boolean;
}

const AuthContext = createContext<AuthContextValue>({
  token: null,
  userEmail: null,
  roles: [],
  tenantId: null,
  logout: () => {},
  ready: false,
});

function parseJwt(token: string): Record<string, unknown> | null {
  try {
    const b64 = token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/");
    return JSON.parse(atob(b64));
  } catch {
    return null;
  }
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [token, setToken] = useState<string | null>(null);
  const [userEmail, setUserEmail] = useState<string | null>(null);
  const [roles, setRoles] = useState<string[]>([]);
  const [tenantId, setTenantId] = useState<string | null>(null);
  const [ready, setReady] = useState(false);
  const refreshTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const applyToken = useCallback((raw: string) => {
    const payload = parseJwt(raw);
    if (!payload) return false;
    setToken(raw);
    setUserEmail(payload.email as string ?? null);
    setRoles((payload.roles as string[]) ?? []);
    setTenantId((payload.tenant_id as string) ?? "default");
    localStorage.setItem(TOKEN_KEY, raw);

    // Schedule a silent token refresh 5 min before expiry
    const exp = payload.exp as number;
    if (exp) {
      const msLeft = exp * 1000 - Date.now() - 5 * 60 * 1000;
      if (refreshTimer.current) clearTimeout(refreshTimer.current);
      if (msLeft > 0) {
        refreshTimer.current = setTimeout(async () => {
          try {
            const currentToken = localStorage.getItem(TOKEN_KEY);
            if (!currentToken) return;
            const res = await fetch("/api/auth/refresh", {
              method: "POST",
              headers: { Authorization: `Bearer ${currentToken}` },
            });
            if (res.ok) {
              const data = await res.json();
              applyToken(data.access_token);
            } else {
              doLogout();
            }
          } catch {
            doLogout();
          }
        }, msLeft);
      }
    }
    return true;
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const doLogout = useCallback(() => {
    localStorage.removeItem(TOKEN_KEY);
    setToken(null);
    setUserEmail(null);
    setRoles([]);
    setTenantId(null);
    if (refreshTimer.current) clearTimeout(refreshTimer.current);
  }, []);

  useEffect(() => {
    const stored = localStorage.getItem(TOKEN_KEY);
    if (stored) {
      const payload = parseJwt(stored);
      const exp = payload?.exp as number | undefined;
      if (exp && exp * 1000 > Date.now()) {
        applyToken(stored);
      } else {
        localStorage.removeItem(TOKEN_KEY);
      }
    }
    setReady(true);
  }, [applyToken]);

  // Setup wizard is public — allow access without a token
  const isSetupPage = typeof window !== "undefined" && window.location.pathname.startsWith("/setup");

  return (
    <AuthContext.Provider value={{ token, userEmail, roles, tenantId, logout: doLogout, ready }}>
      {ready ? (
        token || isSetupPage ? children : <LoginScreen onSuccess={applyToken} />
      ) : (
        isSetupPage ? children : <LoadingScreen />
      )}
    </AuthContext.Provider>
  );
}

// ── Login screen ──────────────────────────────────────────────────────────────

type SSOProvider = { id: string; name: string; provider_type: string };

function LoginScreen({ onSuccess }: { onSuccess: (token: string) => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [step, setStep] = useState<"email" | "password">("email");
  const [ssoProviders, setSsoProviders] = useState<SSOProvider[]>([]);
  const [showPasswordField, setShowPasswordField] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // After user types identifier and moves on, check which providers handle this domain
  async function handleEmailNext(e: React.FormEvent) {
    e.preventDefault();
    if (!email.trim()) return;
    setLoading(true);
    setError(null);
    try {
      // Only do domain-based SSO lookup for email-format identifiers
      if (email.includes("@")) {
        const domain = email.split("@")[1];
        const res = await fetch(`/api/auth/providers/for-domain?domain=${encodeURIComponent(domain)}`);
        const data = await res.json();
        const providers: SSOProvider[] = data.providers ?? [];
        const oidcProviders = providers.filter((p) => p.provider_type === "oidc");
        const hasCredentialProvider = providers.some((p) => p.provider_type === "credential_delegation");
        setSsoProviders(oidcProviders);
        setShowPasswordField(oidcProviders.length === 0 || hasCredentialProvider);
      } else {
        // Phone number or non-email identifier — go straight to password step
        setSsoProviders([]);
        setShowPasswordField(true);
      }
      setStep("password");
    } catch {
      // On error (no providers configured), fall back to password
      setShowPasswordField(true);
      setStep("password");
    } finally {
      setLoading(false);
    }
  }

  async function handlePasswordSubmit(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError(null);
    try {
      const res = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password }),
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.detail ?? "Login failed");
      }
      const data = await res.json();
      onSuccess(data.access_token);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Login failed");
    } finally {
      setLoading(false);
    }
  }

  async function handleSSOLogin(providerId: string) {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`/api/auth/providers/${providerId}/oauth2/start`);
      const data = await res.json();
      if (data.redirect_url) {
        window.location.href = data.redirect_url;
      }
    } catch {
      setError("Could not start SSO login. Please try again.");
      setLoading(false);
    }
  }

  return (
    <div className="flex h-screen items-center justify-center bg-slate-900">
      <div className="w-full max-w-sm space-y-6 px-6">
        <div className="text-center">
          <div className="mx-auto mb-4 flex h-12 w-12 items-center justify-center rounded-xl bg-blue-600">
            <svg className="h-6 w-6 text-white" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 12l2 2 4-4m5.618-4.016A11.955 11.955 0 0112 2.944a11.955 11.955 0 01-8.618 3.04A12.02 12.02 0 003 9c0 5.591 3.824 10.29 9 11.622 5.176-1.332 9-6.03 9-11.622 0-1.042-.133-2.052-.382-3.016z" />
            </svg>
          </div>
          <h1 className="text-xl font-semibold text-white">AgentTrust</h1>
          <p className="mt-1 text-sm text-slate-400">Sign in to your workspace</p>
        </div>

        {error && (
          <div className="rounded-lg bg-red-900/40 border border-red-700 px-3 py-2 text-sm text-red-300">
            {error}
          </div>
        )}

        {/* Step 1 — enter email */}
        {step === "email" && (
          <form onSubmit={handleEmailNext} className="space-y-4">
            <div className="space-y-1">
              <label className="block text-xs font-medium text-slate-400">Email or phone number</label>
              <input
                type="text"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
                autoFocus
                placeholder="you@company.com or 9876543210"
                className="w-full rounded-lg bg-slate-800 border border-slate-700 px-3 py-2.5 text-sm text-white placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-blue-500"
              />
            </div>
            <button
              type="submit"
              disabled={loading}
              className="w-full rounded-lg bg-blue-600 py-2.5 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50 transition-colors flex items-center justify-center gap-2"
            >
              {loading ? "Checking…" : "Continue"}
            </button>
          </form>
        )}

        {/* Step 2 — SSO buttons + optional password */}
        {step === "password" && (
          <div className="space-y-3">
            <div className="flex items-center gap-2">
              <button
                onClick={() => { setStep("email"); setSsoProviders([]); setShowPasswordField(false); setError(null); }}
                className="text-slate-400 hover:text-white"
              >
                ←
              </button>
              <span className="text-sm text-slate-300 truncate">{email}</span>
            </div>

            {/* OIDC SSO buttons */}
            {ssoProviders.map((p) => (
              <button
                key={p.id}
                onClick={() => handleSSOLogin(p.id)}
                disabled={loading}
                className="w-full rounded-lg border border-slate-600 bg-slate-800 py-2.5 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-50 transition-colors flex items-center justify-center gap-2"
              >
                <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M10 6H6a2 2 0 00-2 2v10a2 2 0 002 2h10a2 2 0 002-2v-4M14 4h6m0 0v6m0-6L10 14" />
                </svg>
                Continue with {p.name}
              </button>
            ))}

            {/* Password form for local/credential_delegation */}
            {showPasswordField && (
              <form onSubmit={handlePasswordSubmit} className="space-y-3">
                {ssoProviders.length > 0 && (
                  <div className="relative">
                    <div className="absolute inset-0 flex items-center"><div className="w-full border-t border-slate-700" /></div>
                    <div className="relative flex justify-center text-xs"><span className="bg-slate-900 px-2 text-slate-500">or sign in with password</span></div>
                  </div>
                )}
                <div className="space-y-1">
                  <label className="block text-xs font-medium text-slate-400">Password</label>
                  <input
                    type="password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    required
                    autoFocus
                    placeholder="••••••••"
                    className="w-full rounded-lg bg-slate-800 border border-slate-700 px-3 py-2.5 text-sm text-white placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-blue-500"
                  />
                </div>
                <button
                  type="submit"
                  disabled={loading}
                  className="w-full rounded-lg bg-blue-600 py-2.5 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50 transition-colors flex items-center justify-center gap-2"
                >
                  {loading && (
                    <svg className="h-4 w-4 animate-spin" fill="none" viewBox="0 0 24 24">
                      <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                      <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
                    </svg>
                  )}
                  {loading ? "Signing in…" : "Sign in"}
                </button>
              </form>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

function LoadingScreen() {
  return (
    <div className="flex h-screen items-center justify-center bg-slate-900">
      <div className="text-center">
        <div className="mx-auto mb-4 h-10 w-10 animate-spin rounded-full border-4 border-blue-500 border-t-transparent" />
        <p className="text-slate-400 text-sm">Loading AgentTrust…</p>
      </div>
    </div>
  );
}

export const useAuth = () => useContext(AuthContext);
