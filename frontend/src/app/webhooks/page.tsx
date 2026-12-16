"use client";

import {
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Globe,
  Loader2,
  Plus,
  Send,
  Trash2,
  ToggleLeft,
  ToggleRight,
  Webhook,
  XCircle,
} from "lucide-react";
import { useEffect, useState } from "react";
import {
  createWebhook,
  deleteWebhook,
  listWebhookDeliveries,
  listWebhooks,
  testWebhook,
  updateWebhook,
  type WebhookConfig,
  type WebhookDeliveryLog,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";

const SUPPORTED_EVENTS = [
  "approval_required",
  "approval_decided",
  "query_denied",
  "query_completed",
  "agent_run_completed",
  "group_run_completed",
];

const PROVIDER_LABELS: Record<string, string> = {
  generic: "Generic JSON",
  slack: "Slack",
  teams: "Microsoft Teams",
  pagerduty: "PagerDuty",
};

const PROVIDER_COLORS: Record<string, string> = {
  generic: "bg-slate-100 text-slate-700 dark:bg-slate-700 dark:text-slate-300",
  slack: "bg-purple-100 text-purple-700 dark:bg-purple-900 dark:text-purple-300",
  teams: "bg-blue-100 text-blue-700 dark:bg-blue-900 dark:text-blue-300",
  pagerduty: "bg-green-100 text-green-700 dark:bg-green-900 dark:text-green-300",
};

export default function WebhooksPage() {
  const { token, roles } = useAuth();
  const isAdmin = roles.includes("admin");

  const [webhooks, setWebhooks] = useState<WebhookConfig[]>([]);
  const [loading, setLoading] = useState(true);
  const [showCreate, setShowCreate] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // create form state
  const [name, setName] = useState("");
  const [provider, setProvider] = useState<string>("generic");
  const [url, setUrl] = useState("");
  const [signingSecret, setSigningSecret] = useState("");
  const [selectedEvents, setSelectedEvents] = useState<string[]>([]);
  const [creating, setCreating] = useState(false);

  const [testingId, setTestingId] = useState<string | null>(null);
  const [testedId, setTestedId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [togglingId, setTogglingId] = useState<string | null>(null);
  const [openHistory, setOpenHistory] = useState<string | null>(null);
  const [historyMap, setHistoryMap] = useState<Record<string, WebhookDeliveryLog[]>>({});
  const [loadingHistory, setLoadingHistory] = useState<string | null>(null);

  useEffect(() => {
    if (!token) return;
    listWebhooks(token)
      .then(setWebhooks)
      .catch(() => setError("Failed to load webhooks"))
      .finally(() => setLoading(false));
  }, [token]);

  function toggleEvent(ev: string) {
    setSelectedEvents((prev) =>
      prev.includes(ev) ? prev.filter((e) => e !== ev) : [...prev, ev]
    );
  }

  async function handleCreate() {
    if (!token || !name.trim() || !url.trim() || selectedEvents.length === 0) return;
    setCreating(true);
    setError(null);
    try {
      const w = await createWebhook(token, {
        name: name.trim(),
        provider,
        url,
        events: selectedEvents,
        signing_secret: signingSecret.trim() || undefined,
      });
      setWebhooks((prev) => [w, ...prev]);
      setShowCreate(false);
      setName("");
      setUrl("");
      setSigningSecret("");
      setSelectedEvents([]);
      setProvider("generic");
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to create webhook");
    } finally {
      setCreating(false);
    }
  }

  async function handleDelete(id: string) {
    if (!token) return;
    setDeletingId(id);
    try {
      await deleteWebhook(token, id);
      setWebhooks((prev) => prev.filter((w) => w.id !== id));
    } catch {
      setError("Failed to delete webhook");
    } finally {
      setDeletingId(null);
    }
  }

  async function handleToggle(w: WebhookConfig) {
    if (!token) return;
    setTogglingId(w.id);
    try {
      const updated = await updateWebhook(token, w.id, { is_active: !w.is_active });
      setWebhooks((prev) => prev.map((x) => (x.id === w.id ? updated : x)));
    } catch {
      setError("Failed to update webhook");
    } finally {
      setTogglingId(null);
    }
  }

  async function handleShowHistory(id: string) {
    if (openHistory === id) { setOpenHistory(null); return; }
    setOpenHistory(id);
    if (historyMap[id]) return;
    setLoadingHistory(id);
    try {
      const logs = await listWebhookDeliveries(token!, id, 20);
      setHistoryMap((prev) => ({ ...prev, [id]: logs }));
    } catch {
      setHistoryMap((prev) => ({ ...prev, [id]: [] }));
    } finally {
      setLoadingHistory(null);
    }
  }

  async function handleTest(id: string) {
    if (!token) return;
    setTestingId(id);
    setTestedId(null);
    try {
      await testWebhook(token, id);
      setTestedId(id);
      setTimeout(() => setTestedId(null), 3000);
    } catch {
      setError("Test delivery failed");
    } finally {
      setTestingId(null);
    }
  }

  return (
    <div className="p-6 max-w-4xl">
      <div className="mb-6 flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 dark:text-white flex items-center gap-2">
            <Webhook className="h-6 w-6 text-blue-500" />
            Webhook Integrations
          </h1>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            Receive real-time events in Slack, Teams, PagerDuty, or any HTTP endpoint.
          </p>
        </div>
        {isAdmin && (
          <button
            onClick={() => setShowCreate((v) => !v)}
            className="flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 transition-colors"
          >
            <Plus className="h-4 w-4" />
            New Webhook
          </button>
        )}
      </div>

      {error && (
        <div className="mb-4 rounded-lg bg-red-50 dark:bg-red-900/30 p-3 text-sm text-red-700 dark:text-red-300">
          {error}
        </div>
      )}

      {/* Create form */}
      {showCreate && isAdmin && (
        <div className="mb-6 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 p-5">
          <h2 className="mb-4 font-semibold text-slate-800 dark:text-white">New Webhook</h2>
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
                Name
              </label>
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. Slack Approvals Channel"
                className="w-full rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-700 px-3 py-2 text-sm text-slate-900 dark:text-white placeholder-slate-400 focus:outline-none focus:ring-2 focus:ring-blue-500"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
                Provider
              </label>
              <select
                value={provider}
                onChange={(e) => setProvider(e.target.value)}
                className="w-full rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-700 px-3 py-2 text-sm text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-blue-500"
              >
                {Object.entries(PROVIDER_LABELS).map(([k, v]) => (
                  <option key={k} value={k}>{v}</option>
                ))}
              </select>
            </div>
            <div className="sm:col-span-2">
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
                Webhook URL
              </label>
              <input
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                placeholder="https://hooks.slack.com/services/..."
                className="w-full rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-700 px-3 py-2 text-sm font-mono text-slate-900 dark:text-white placeholder-slate-400 focus:outline-none focus:ring-2 focus:ring-blue-500"
              />
            </div>
            <div className="sm:col-span-2">
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
                Signing Secret <span className="text-slate-400">(optional — adds HMAC-SHA256 header)</span>
              </label>
              <input
                type="password"
                value={signingSecret}
                onChange={(e) => setSigningSecret(e.target.value)}
                placeholder="Leave blank to skip signing"
                className="w-full rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-700 px-3 py-2 text-sm text-slate-900 dark:text-white placeholder-slate-400 focus:outline-none focus:ring-2 focus:ring-blue-500"
              />
            </div>
          </div>

          <div className="mt-4">
            <label className="mb-2 block text-xs font-medium text-slate-600 dark:text-slate-400">
              Events to subscribe
            </label>
            <div className="flex flex-wrap gap-2">
              {SUPPORTED_EVENTS.map((ev) => (
                <button
                  key={ev}
                  onClick={() => toggleEvent(ev)}
                  className={`rounded-full border px-3 py-1 text-xs font-medium transition-colors ${
                    selectedEvents.includes(ev)
                      ? "border-blue-500 bg-blue-50 dark:bg-blue-900/40 text-blue-700 dark:text-blue-300"
                      : "border-slate-300 dark:border-slate-600 text-slate-500 dark:text-slate-400 hover:border-blue-400"
                  }`}
                >
                  {ev}
                </button>
              ))}
            </div>
          </div>

          <div className="mt-4 flex gap-3">
            <button
              onClick={handleCreate}
              disabled={creating || !name.trim() || !url.trim() || selectedEvents.length === 0}
              className="flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50 transition-colors"
            >
              {creating && <Loader2 className="h-4 w-4 animate-spin" />}
              Create Webhook
            </button>
            <button
              onClick={() => setShowCreate(false)}
              className="rounded-lg border border-slate-300 dark:border-slate-600 px-4 py-2 text-sm text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700 transition-colors"
            >
              Cancel
            </button>
          </div>
        </div>
      )}

      {/* Webhook list */}
      {loading ? (
        <div className="flex justify-center py-16">
          <Loader2 className="h-6 w-6 animate-spin text-slate-400" />
        </div>
      ) : webhooks.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-300 dark:border-slate-700 p-12 text-center">
          <Globe className="mx-auto mb-3 h-10 w-10 text-slate-300 dark:text-slate-600" />
          <p className="text-sm font-medium text-slate-500 dark:text-slate-400">No webhooks configured</p>
          <p className="mt-1 text-xs text-slate-400 dark:text-slate-500">
            Add a webhook to push trust events to Slack, Teams, or any URL.
          </p>
        </div>
      ) : (
        <div className="space-y-3">
          {webhooks.map((w) => (
            <div
              key={w.id}
              className={`rounded-xl border bg-white dark:bg-slate-800 p-4 transition-colors ${
                w.is_active
                  ? "border-slate-200 dark:border-slate-700"
                  : "border-slate-200 dark:border-slate-700 opacity-60"
              }`}
            >
              <div className="flex items-start gap-3">
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="font-semibold text-slate-900 dark:text-white text-sm">{w.name}</span>
                    <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${PROVIDER_COLORS[w.provider] ?? PROVIDER_COLORS.generic}`}>
                      {PROVIDER_LABELS[w.provider] ?? w.provider}
                    </span>
                    {!w.is_active && (
                      <span className="rounded-full bg-slate-100 dark:bg-slate-700 px-2 py-0.5 text-xs text-slate-500">
                        disabled
                      </span>
                    )}
                    {w.has_signing_secret && (
                      <span className="rounded-full bg-green-100 dark:bg-green-900/40 px-2 py-0.5 text-xs text-green-700 dark:text-green-300">
                        signed
                      </span>
                    )}
                  </div>
                  <p className="mt-1 font-mono text-xs text-slate-400 dark:text-slate-500 truncate">
                    {w.url_preview}
                  </p>
                  <div className="mt-2 flex flex-wrap gap-1">
                    {(w.events || []).map((ev) => (
                      <span
                        key={ev}
                        className="rounded bg-slate-100 dark:bg-slate-700 px-2 py-0.5 text-xs text-slate-600 dark:text-slate-300"
                      >
                        {ev}
                      </span>
                    ))}
                  </div>
                </div>

                {isAdmin && (
                  <div className="flex items-center gap-1 shrink-0">
                    <button
                      title="Delivery history"
                      onClick={() => handleShowHistory(w.id)}
                      className="rounded-lg p-2 text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-700 hover:text-slate-600 transition-colors"
                    >
                      {loadingHistory === w.id ? (
                        <Loader2 className="h-4 w-4 animate-spin" />
                      ) : openHistory === w.id ? (
                        <ChevronUp className="h-4 w-4" />
                      ) : (
                        <ChevronDown className="h-4 w-4" />
                      )}
                    </button>
                    <button
                      title="Send test event"
                      onClick={() => handleTest(w.id)}
                      disabled={testingId === w.id}
                      className="rounded-lg p-2 text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-700 hover:text-blue-600 transition-colors disabled:opacity-50"
                    >
                      {testingId === w.id ? (
                        <Loader2 className="h-4 w-4 animate-spin" />
                      ) : testedId === w.id ? (
                        <CheckCircle2 className="h-4 w-4 text-green-500" />
                      ) : (
                        <Send className="h-4 w-4" />
                      )}
                    </button>
                    <button
                      title={w.is_active ? "Disable" : "Enable"}
                      onClick={() => handleToggle(w)}
                      disabled={togglingId === w.id}
                      className="rounded-lg p-2 text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-700 transition-colors disabled:opacity-50"
                    >
                      {togglingId === w.id ? (
                        <Loader2 className="h-4 w-4 animate-spin" />
                      ) : w.is_active ? (
                        <ToggleRight className="h-5 w-5 text-green-500" />
                      ) : (
                        <ToggleLeft className="h-5 w-5 text-slate-400" />
                      )}
                    </button>
                    <button
                      title="Delete"
                      onClick={() => handleDelete(w.id)}
                      disabled={deletingId === w.id}
                      className="rounded-lg p-2 text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-700 hover:text-red-600 transition-colors disabled:opacity-50"
                    >
                      {deletingId === w.id ? (
                        <Loader2 className="h-4 w-4 animate-spin" />
                      ) : (
                        <Trash2 className="h-4 w-4" />
                      )}
                    </button>
                  </div>
                )}
              </div>

              {openHistory === w.id && (
                <div className="mt-3 border-t border-slate-100 dark:border-slate-700 pt-3">
                  <p className="mb-2 text-xs font-semibold text-slate-500 uppercase tracking-wide">Last 20 deliveries</p>
                  {!historyMap[w.id] || historyMap[w.id].length === 0 ? (
                    <p className="text-xs text-slate-400">No delivery attempts yet.</p>
                  ) : (
                    <div className="space-y-1">
                      {historyMap[w.id].map((lg) => (
                        <div key={lg.id} className="flex items-center gap-2 text-xs">
                          {lg.success ? (
                            <CheckCircle2 className="h-3.5 w-3.5 text-green-500 shrink-0" />
                          ) : (
                            <XCircle className="h-3.5 w-3.5 text-red-500 shrink-0" />
                          )}
                          <span className={`font-mono ${lg.http_status && lg.http_status < 400 ? "text-green-600" : "text-red-600"}`}>
                            {lg.http_status ?? "—"}
                          </span>
                          <span className="text-slate-500">{lg.event_type}</span>
                          <span className="text-slate-400">{lg.duration_ms != null ? `${lg.duration_ms}ms` : ""}</span>
                          <span className="text-slate-400 ml-auto">{lg.created_at ? new Date(lg.created_at).toLocaleTimeString() : ""}</span>
                          {lg.error_detail && (
                            <span className="text-red-500 truncate max-w-[200px]" title={lg.error_detail}>{lg.error_detail}</span>
                          )}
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
    </div>
  );
}
