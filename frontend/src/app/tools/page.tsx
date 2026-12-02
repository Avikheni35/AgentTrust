"use client";

import { useEffect, useState, useCallback } from "react";
import { useAuth } from "@/lib/auth";
import { getBridgeStatus, forceBridgeReconnect } from "@/lib/api";
import type { BridgeTool } from "@/lib/types";
import {
  Activity,
  AlertCircle,
  ChevronDown,
  ChevronRight,
  Eye,
  Loader2,
  Pencil,
  RefreshCw,
  RotateCcw,
  Wifi,
  WifiOff,
  Zap,
} from "lucide-react";
import clsx from "clsx";

const SENSITIVITY_COLORS: Record<string, string> = {
  public:       "bg-green-50 text-green-700 border-green-200",
  internal:     "bg-blue-50 text-blue-700 border-blue-200",
  confidential: "bg-amber-50 text-amber-700 border-amber-200",
  restricted:   "bg-red-50 text-red-700 border-red-200",
};

const METHOD_COLORS: Record<string, string> = {
  GET:    "bg-emerald-50 text-emerald-700",
  POST:   "bg-blue-50 text-blue-700",
  PUT:    "bg-amber-50 text-amber-700",
  PATCH:  "bg-orange-50 text-orange-700",
  DELETE: "bg-red-50 text-red-700",
};

const CATEGORY_ICONS: Record<string, string> = {
  finance:     "💰",
  sales:       "📈",
  sales_invoices: "🧾",
  vendor_invoices: "📄",
  hr:          "👥",
  inventory:   "📦",
  procurement: "🛒",
  support:     "🎧",
  reporting:   "📊",
  mis_analytics: "📊",
  customers:   "🏢",
  payments:    "💳",
  journal:     "📔",
  fiscal_years: "📅",
  payroll:     "💵",
  general:     "⚙️",
};

export default function ToolsPage() {
  const { token, roles } = useAuth();
  const [tools, setTools] = useState<BridgeTool[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [tunnelConnected, setTunnelConnected] = useState<boolean | null>(null);
  const [expandedCategories, setExpandedCategories] = useState<Set<string>>(new Set());
  const [refreshing, setRefreshing] = useState(false);
  const [reconnecting, setReconnecting] = useState(false);
  const [reconnectMsg, setReconnectMsg] = useState<string | null>(null);

  const isAdmin = roles.includes("admin");

  const load = useCallback(async (silent = false) => {
    if (!token) return;
    if (!silent) setLoading(true);
    else setRefreshing(true);
    setError(null);
    try {
      const res = await getBridgeStatus(token);
      setTools(res.tools ?? []);
      // Infer tunnel connected from tool count — if tools are registered the tunnel was up
      setTunnelConnected((res.tool_count ?? 0) > 0);
      // Also check bridge local status (best effort)
      try {
        const br = await fetch("http://localhost:7700/status");
        if (br.ok) {
          const bd = await br.json();
          setTunnelConnected(bd.tunnel_connected ?? false);
        }
      } catch { /* bridge may not be reachable from browser */ }
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to load bridge status");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [token]);

  useEffect(() => { load(); }, [load]);

  async function handleReconnect() {
    if (!token) return;
    setReconnecting(true);
    setReconnectMsg(null);
    try {
      const res = await forceBridgeReconnect(token);
      setReconnectMsg(res.message);
      setTimeout(() => load(true), 2000);
    } catch (e: unknown) {
      setReconnectMsg(e instanceof Error ? e.message : "Reconnect failed");
    } finally {
      setReconnecting(false);
    }
  }

  // Group tools by category
  const grouped = tools.reduce<Record<string, BridgeTool[]>>((acc, t) => {
    (acc[t.category] = acc[t.category] ?? []).push(t);
    return acc;
  }, {});

  const categories = Object.keys(grouped).sort();
  const enabledCount = tools.filter((t) => t.enabled).length;

  function toggleCategory(cat: string) {
    setExpandedCategories((prev) => {
      const next = new Set(prev);
      next.has(cat) ? next.delete(cat) : next.add(cat);
      return next;
    });
  }

  function expandAll() {
    setExpandedCategories(new Set(categories));
  }

  if (!isAdmin) {
    return (
      <div className="flex flex-1 items-center justify-center p-8 text-gray-500 text-sm">
        Admin access required to view bridge tools.
      </div>
    );
  }

  return (
    <div className="flex flex-1 flex-col min-h-0 bg-gray-50">
      {/* Header */}
      <div className="bg-white border-b border-gray-200 px-6 py-4 flex items-center justify-between shrink-0">
        <div>
          <h1 className="text-lg font-semibold text-gray-900">Bridge Tools</h1>
          <p className="text-sm text-gray-500 mt-0.5">
            Live API tools discovered from your connected systems
          </p>
        </div>
        <div className="flex items-center gap-2">
          {reconnectMsg && (
            <span className="text-xs text-gray-500">{reconnectMsg}</span>
          )}
          <button
            onClick={handleReconnect}
            disabled={reconnecting}
            title="Force bridge to reconnect and re-sync policy"
            className="flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-1.5 text-sm text-amber-700 hover:bg-amber-100 disabled:opacity-50 transition-colors"
          >
            <RotateCcw className={clsx("h-3.5 w-3.5", reconnecting && "animate-spin")} />
            Reconnect
          </button>
          <button
            onClick={() => load(true)}
            disabled={refreshing}
            className="flex items-center gap-2 rounded-lg border border-gray-200 px-3 py-1.5 text-sm text-gray-600 hover:bg-gray-50 disabled:opacity-50 transition-colors"
          >
            <RefreshCw className={clsx("h-3.5 w-3.5", refreshing && "animate-spin")} />
            Refresh
          </button>
        </div>
      </div>

      <div className="flex-1 overflow-y-auto p-6 space-y-4">
        {/* Status banner */}
        <div className={clsx(
          "flex items-center gap-3 rounded-xl border px-4 py-3",
          tunnelConnected
            ? "bg-emerald-50 border-emerald-200"
            : tunnelConnected === false
              ? "bg-red-50 border-red-200"
              : "bg-gray-50 border-gray-200"
        )}>
          {tunnelConnected === null ? (
            <Loader2 className="h-4 w-4 animate-spin text-gray-400" />
          ) : tunnelConnected ? (
            <Wifi className="h-4 w-4 text-emerald-600 shrink-0" />
          ) : (
            <WifiOff className="h-4 w-4 text-red-500 shrink-0" />
          )}
          <div className="flex-1">
            <span className={clsx(
              "font-medium text-sm",
              tunnelConnected ? "text-emerald-800" : tunnelConnected === false ? "text-red-700" : "text-gray-600"
            )}>
              {tunnelConnected === null
                ? "Checking bridge status…"
                : tunnelConnected
                  ? "Bridge tunnel connected"
                  : "Bridge not connected"}
            </span>
            {tunnelConnected === false && (
              <p className="text-xs text-red-600 mt-0.5">
                Start the bridge container to enable live tool access.
              </p>
            )}
          </div>
          {tools.length > 0 && (
            <div className="flex items-center gap-4 text-xs text-gray-500 shrink-0">
              <span className="flex items-center gap-1">
                <Zap className="h-3.5 w-3.5 text-blue-500" />
                <strong className="text-gray-800">{enabledCount}</strong> enabled
              </span>
              <span className="flex items-center gap-1">
                <Activity className="h-3.5 w-3.5 text-gray-400" />
                <strong className="text-gray-800">{tools.length}</strong> total
              </span>
            </div>
          )}
        </div>

        {loading ? (
          <div className="flex justify-center py-16">
            <Loader2 className="h-6 w-6 animate-spin text-gray-400" />
          </div>
        ) : error ? (
          <div className="flex items-center gap-2 rounded-xl bg-red-50 border border-red-200 px-4 py-3 text-sm text-red-700">
            <AlertCircle className="h-4 w-4 shrink-0" />
            {error}
          </div>
        ) : tools.length === 0 ? (
          <div className="rounded-xl border border-dashed border-gray-300 bg-white px-6 py-12 text-center">
            <WifiOff className="h-8 w-8 text-gray-300 mx-auto mb-3" />
            <p className="text-sm font-medium text-gray-600">No tools registered</p>
            <p className="text-xs text-gray-400 mt-1 max-w-xs mx-auto">
              Start the AgentTrust Bridge container. It discovers tools from your API spec and registers them here.
            </p>
          </div>
        ) : (
          <>
            {/* Controls */}
            <div className="flex items-center justify-between">
              <p className="text-xs text-gray-500">
                {categories.length} categories · {tools.length} tools
              </p>
              <button onClick={expandAll} className="text-xs text-blue-600 hover:underline">
                Expand all
              </button>
            </div>

            {/* Category groups */}
            <div className="space-y-2">
              {categories.map((cat) => {
                const catTools = grouped[cat];
                const enabled = catTools.filter((t) => t.enabled).length;
                const expanded = expandedCategories.has(cat);
                const icon = CATEGORY_ICONS[cat] ?? "🔧";
                const catLabel = cat.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());

                return (
                  <div key={cat} className="rounded-xl border border-gray-200 bg-white overflow-hidden">
                    {/* Category header */}
                    <button
                      onClick={() => toggleCategory(cat)}
                      className="w-full flex items-center gap-3 px-4 py-3 hover:bg-gray-50 transition-colors text-left"
                    >
                      {expanded
                        ? <ChevronDown className="h-4 w-4 text-gray-400 shrink-0" />
                        : <ChevronRight className="h-4 w-4 text-gray-400 shrink-0" />}
                      <span className="text-base">{icon}</span>
                      <span className="font-medium text-sm text-gray-800 flex-1">{catLabel}</span>
                      <span className="text-xs text-gray-400">
                        {enabled}/{catTools.length} enabled
                      </span>
                    </button>

                    {/* Tools list */}
                    {expanded && (
                      <div className="border-t border-gray-100 divide-y divide-gray-50">
                        {catTools.map((tool) => (
                          <ToolRow key={tool.name} tool={tool} />
                        ))}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </>
        )}
      </div>
    </div>
  );
}

function ToolRow({ tool }: { tool: BridgeTool }) {
  const [expanded, setExpanded] = useState(false);

  return (
    <div className={clsx("px-4 py-3 transition-colors", !tool.enabled && "opacity-50")}>
      <div className="flex items-start gap-3">
        {/* Method badge */}
        <span className={clsx(
          "rounded px-1.5 py-0.5 text-xs font-mono font-semibold shrink-0 mt-0.5",
          METHOD_COLORS[tool.method] ?? "bg-gray-100 text-gray-600"
        )}>
          {tool.method}
        </span>

        {/* Name + description */}
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="text-sm font-medium text-gray-800 font-mono">{tool.name}</span>
            <span className={clsx(
              "rounded-full border px-2 py-0.5 text-xs font-medium",
              SENSITIVITY_COLORS[tool.sensitivity] ?? "bg-gray-50 text-gray-600 border-gray-200"
            )}>
              {tool.sensitivity}
            </span>
            {tool.is_write && (
              <span className="flex items-center gap-0.5 rounded-full bg-orange-50 border border-orange-200 px-2 py-0.5 text-xs text-orange-600">
                <Pencil className="h-2.5 w-2.5" />write
              </span>
            )}
            {!tool.enabled && (
              <span className="rounded-full bg-gray-100 px-2 py-0.5 text-xs text-gray-400">
                disabled
              </span>
            )}
          </div>
          <p className="text-xs text-gray-500 mt-0.5 truncate">{tool.description}</p>
          <code className="text-xs text-gray-400">{tool.path}</code>
        </div>

        {/* Params toggle */}
        {(tool.params ?? []).length > 0 && (
          <button
            onClick={() => setExpanded((p) => !p)}
            className="shrink-0 flex items-center gap-1 text-xs text-gray-400 hover:text-gray-600 transition-colors mt-0.5"
          >
            <Eye className="h-3.5 w-3.5" />
            {tool.params!.length} param{tool.params!.length !== 1 ? "s" : ""}
          </button>
        )}
      </div>

      {/* Params expanded */}
      {expanded && tool.params && (
        <div className="mt-2 ml-14 rounded-lg bg-gray-50 border border-gray-100 divide-y divide-gray-100">
          {tool.params.map((p) => (
            <div key={p.name} className="flex items-center gap-3 px-3 py-1.5 text-xs">
              <span className="font-mono font-medium text-gray-700 w-32 shrink-0 truncate">{p.name}</span>
              <span className="text-gray-400 w-16 shrink-0">{p.type}</span>
              <span className="text-gray-400 w-14 shrink-0">{p.location}</span>
              {p.required && <span className="text-red-500">required</span>}
              {p.description && <span className="text-gray-400 truncate">{p.description}</span>}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
