"use client";

import { Check, Copy, Key, Loader2, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { createMcpToken, listMcpTokens, revokeMcpToken } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { McpToken, McpTokenCreated } from "@/lib/types";

// ── Issue Token Modal ─────────────────────────────────────────────────────────

function IssueTokenModal({
  token,
  onClose,
  onIssued,
}: {
  token: string;
  onClose: () => void;
  onIssued: (created: McpTokenCreated) => void;
}) {
  const [name, setName] = useState("");
  const [expiresAt, setExpiresAt] = useState("");
  const [scopes, setScopes] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleIssue() {
    if (!name.trim()) {
      setError("Token name is required.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const created = await createMcpToken(token, {
        name: name.trim(),
        expires_at: expiresAt ? new Date(expiresAt).toISOString() : null,
        scopes: scopes
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
      });
      onIssued(created);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to create token");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
      <div className="w-full max-w-md rounded-2xl bg-white shadow-2xl overflow-hidden">
        <div className="flex items-center justify-between border-b border-gray-100 px-6 py-4">
          <h2 className="font-semibold text-gray-900">Issue MCP Token</h2>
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

          <div>
            <label className="block text-xs font-medium text-gray-500 mb-1">
              Name <span className="text-red-500">*</span>
            </label>
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500"
              placeholder="Claude Desktop — prod"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-gray-500 mb-1">
              Expires at{" "}
              <span className="text-gray-400 font-normal">(leave blank for no expiry)</span>
            </label>
            <input
              type="datetime-local"
              value={expiresAt}
              onChange={(e) => setExpiresAt(e.target.value)}
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-gray-500 mb-1">
              Scopes{" "}
              <span className="text-gray-400 font-normal">(comma-separated, optional)</span>
            </label>
            <input
              value={scopes}
              onChange={(e) => setScopes(e.target.value)}
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500"
              placeholder="read, finance"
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
            onClick={handleIssue}
            disabled={saving}
            className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50 flex items-center gap-2"
          >
            {saving ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" /> Issuing…
              </>
            ) : (
              "Issue Token"
            )}
          </button>
        </div>
      </div>
    </div>
  );
}

// ── Token Reveal Modal ────────────────────────────────────────────────────────

function TokenRevealModal({
  created,
  onClose,
}: {
  created: McpTokenCreated;
  onClose: () => void;
}) {
  const [copied, setCopied] = useState(false);

  function handleCopy() {
    navigator.clipboard.writeText(created.token);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
      <div className="w-full max-w-lg rounded-2xl bg-white shadow-2xl overflow-hidden">
        <div className="flex items-center justify-between border-b border-gray-100 px-6 py-4">
          <h2 className="font-semibold text-gray-900">Token Issued — {created.name}</h2>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600">
            ✕
          </button>
        </div>

        <div className="px-6 py-5 space-y-4">
          <div className="rounded-lg bg-yellow-50 border border-yellow-200 px-4 py-3 text-sm text-yellow-800">
            <strong>Copy this token now.</strong> It will not be shown again after you close this
            dialog.
          </div>

          <div>
            <label className="block text-xs font-medium text-gray-500 mb-1">Your MCP token</label>
            <div className="flex items-center gap-2">
              <code className="flex-1 rounded-lg bg-gray-100 px-3 py-2 text-xs font-mono text-gray-800 break-all">
                {created.token}
              </code>
              <button
                onClick={handleCopy}
                className="shrink-0 rounded-lg border border-gray-200 px-3 py-2 text-xs font-medium text-gray-600 hover:bg-gray-100 flex items-center gap-1.5"
              >
                {copied ? (
                  <>
                    <Check className="h-3.5 w-3.5 text-green-600" />
                    Copied
                  </>
                ) : (
                  <>
                    <Copy className="h-3.5 w-3.5" />
                    Copy
                  </>
                )}
              </button>
            </div>
          </div>

          <div className="rounded-lg bg-gray-50 border border-gray-200 px-4 py-3 text-xs text-gray-600 space-y-1">
            <p className="font-medium text-gray-700">Claude Desktop config</p>
            <pre className="text-gray-600 whitespace-pre-wrap font-mono">{`{
  "mcpServers": {
    "agenttrust": {
      "url": "/api/mcp/<tenant_id>",
      "headers": {
        "Authorization": "Bearer ${created.token}"
      }
    }
  }
}`}</pre>
          </div>
        </div>

        <div className="flex items-center justify-end border-t border-gray-100 px-6 py-4">
          <button
            onClick={onClose}
            className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700"
          >
            Done
          </button>
        </div>
      </div>
    </div>
  );
}

// ── Main Page ─────────────────────────────────────────────────────────────────

export default function McpTokensPage() {
  const { token } = useAuth();
  const [tokens, setTokens] = useState<McpToken[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [showIssue, setShowIssue] = useState(false);
  const [revealToken, setRevealToken] = useState<McpTokenCreated | null>(null);

  async function refresh() {
    if (!token) return;
    setLoading(true);
    try {
      setTokens(await listMcpTokens(token));
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to load tokens");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    refresh();
  }, [token]); // eslint-disable-line

  async function handleRevoke(t: McpToken) {
    if (!token || !confirm(`Revoke token "${t.name}"? It will stop working immediately.`)) return;
    try {
      await revokeMcpToken(token, t.id);
      setTokens((prev) => prev.filter((x) => x.id !== t.id));
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Revoke failed");
    }
  }

  function formatDate(s: string | null) {
    if (!s) return "Never";
    return new Date(s).toLocaleString();
  }

  return (
    <div className="max-w-5xl mx-auto px-6 py-8">
      {/* Header */}
      <div className="mb-6 flex items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold text-gray-900">MCP Tokens</h1>
          <p className="text-sm text-gray-500 mt-0.5">
            Issue long-lived tokens for Claude Desktop, CI agents, and other MCP clients.
          </p>
        </div>
        <button
          onClick={() => setShowIssue(true)}
          className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 flex items-center gap-2 shrink-0"
        >
          <Key className="h-4 w-4" /> Issue Token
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
      ) : tokens.length === 0 ? (
        <div className="rounded-xl border-2 border-dashed border-gray-200 py-20 text-center">
          <Key className="mx-auto h-10 w-10 text-gray-300 mb-3" />
          <p className="text-sm font-medium text-gray-500">No MCP tokens yet</p>
          <p className="text-xs text-gray-400 mt-1">
            Issue a token to let Claude Desktop connect to your MCP gateway.
          </p>
        </div>
      ) : (
        <div className="rounded-xl border border-gray-200 bg-white overflow-hidden">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-gray-100 bg-gray-50 text-left">
                <th className="px-4 py-3 text-xs font-medium text-gray-500">Name</th>
                <th className="px-4 py-3 text-xs font-medium text-gray-500">Prefix</th>
                <th className="px-4 py-3 text-xs font-medium text-gray-500">Created by</th>
                <th className="px-4 py-3 text-xs font-medium text-gray-500">Expires</th>
                <th className="px-4 py-3 text-xs font-medium text-gray-500">Last used</th>
                <th className="px-4 py-3 text-xs font-medium text-gray-500">Scopes</th>
                <th className="px-4 py-3"></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {tokens.map((t) => (
                <tr key={t.id} className="hover:bg-gray-50">
                  <td className="px-4 py-3 font-medium text-gray-900">{t.name}</td>
                  <td className="px-4 py-3">
                    <code className="rounded bg-gray-100 px-1.5 py-0.5 text-xs font-mono text-gray-700">
                      {t.token_prefix}…
                    </code>
                  </td>
                  <td className="px-4 py-3 text-gray-500 text-xs">{t.created_by}</td>
                  <td className="px-4 py-3 text-gray-500 text-xs">{formatDate(t.expires_at)}</td>
                  <td className="px-4 py-3 text-gray-500 text-xs">{formatDate(t.last_used_at)}</td>
                  <td className="px-4 py-3 text-gray-500 text-xs">
                    {t.scopes.length ? t.scopes.join(", ") : "—"}
                  </td>
                  <td className="px-4 py-3 text-right">
                    <button
                      onClick={() => handleRevoke(t)}
                      className="rounded-lg p-1.5 text-gray-400 hover:text-red-600 hover:bg-red-50"
                      title="Revoke token"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Usage Examples */}
      <div className="mt-8 rounded-xl border border-gray-200 bg-white overflow-hidden">
        <div className="border-b border-gray-100 px-5 py-4">
          <h2 className="text-sm font-semibold text-gray-900">How to use your MCP token</h2>
          <p className="text-xs text-gray-500 mt-0.5">Connect any MCP-compatible AI client to your AgentTrust gateway in under 2 minutes</p>
        </div>

        <div className="divide-y divide-gray-100">
          {/* Claude Desktop */}
          <div className="px-5 py-5">
            <div className="flex items-center gap-2 mb-3">
              <span className="inline-flex items-center rounded-full bg-indigo-50 px-2.5 py-0.5 text-xs font-semibold text-indigo-700">Claude Desktop</span>
              <span className="text-xs text-gray-400">~/.config/claude/claude_desktop_config.json</span>
            </div>
            <pre className="rounded-lg bg-gray-950 text-gray-100 text-xs p-4 overflow-x-auto leading-5">{`{
  "mcpServers": {
    "agenttrust": {
      "url": "http://localhost:7700/mcp",
      "headers": {
        "Authorization": "Bearer at_mcp_••••••••••••"
      }
    }
  }
}`}</pre>
            <p className="mt-2 text-xs text-gray-400">Replace <code className="bg-gray-100 px-1 rounded text-gray-600">at_mcp_••••••••••••</code> with your issued token. Restart Claude Desktop — your restaurant tools appear automatically.</p>
          </div>

          {/* Python SDK */}
          <div className="px-5 py-5">
            <div className="flex items-center gap-2 mb-3">
              <span className="inline-flex items-center rounded-full bg-green-50 px-2.5 py-0.5 text-xs font-semibold text-green-700">Python SDK</span>
              <span className="text-xs text-gray-400">pip install agenttrust</span>
            </div>
            <pre className="rounded-lg bg-gray-950 text-gray-100 text-xs p-4 overflow-x-auto leading-5">{`from agenttrust import AgentTrust

at = AgentTrust(
    base_url="http://localhost:8000",
    token="at_mcp_••••••••••••"
)

result = at.run(
    agent_id="order-assistant",
    request="What tables are available for 4 people at 7 PM?"
)`}</pre>
          </div>

          {/* curl / REST */}
          <div className="px-5 py-5">
            <div className="flex items-center gap-2 mb-3">
              <span className="inline-flex items-center rounded-full bg-amber-50 px-2.5 py-0.5 text-xs font-semibold text-amber-700">MCP / REST</span>
              <span className="text-xs text-gray-400">Any HTTP client or CI pipeline</span>
            </div>
            <pre className="rounded-lg bg-gray-950 text-gray-100 text-xs p-4 overflow-x-auto leading-5">{`curl -X POST https://your-domain/v1/mcp/<tenant_id> \\
  -H "Authorization: Bearer at_mcp_••••••••••••" \\
  -H "Content-Type: application/json" \\
  -d '{
    "jsonrpc": "2.0",
    "method": "tools/list",
    "id": 1
  }'`}</pre>
            <p className="mt-2 text-xs text-gray-400">Every call is authenticated, policy-checked, and written to the immutable audit log automatically.</p>
          </div>
        </div>
      </div>

      {/* Modals */}
      {showIssue && (
        <IssueTokenModal
          token={token!}
          onClose={() => setShowIssue(false)}
          onIssued={(created) => {
            setShowIssue(false);
            setRevealToken(created);
            setTokens((prev) => [created, ...prev]);
          }}
        />
      )}
      {revealToken && (
        <TokenRevealModal created={revealToken} onClose={() => setRevealToken(null)} />
      )}
    </div>
  );
}
