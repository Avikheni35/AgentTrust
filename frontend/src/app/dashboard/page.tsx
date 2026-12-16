"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { getMetrics, type DashboardMetrics } from "@/lib/api";
import { useAuth } from "@/lib/auth";

interface ChecklistStep { id: string; label: string; done: boolean; href: string }
interface Checklist { steps: ChecklistStep[]; completed: number; total: number; percent: number; company_name: string }

function OnboardingChecklist({ token }: { token: string }) {
  const [cl, setCl] = useState<Checklist | null>(null);

  useEffect(() => {
    fetch("/api/setup/checklist", { headers: { Authorization: `Bearer ${token}` } })
      .then(r => r.json()).then(setCl).catch(() => {});
  }, [token]);

  if (!cl || cl.percent === 100) return null;

  return (
    <div className="mb-6 rounded-xl border border-blue-200 bg-blue-50 p-5">
      <div className="flex items-center justify-between mb-3">
        <div>
          <h2 className="text-sm font-semibold text-blue-900">Getting Started</h2>
          <p className="text-xs text-blue-600">{cl.completed} of {cl.total} steps complete</p>
        </div>
        <div className="flex items-center gap-2">
          <div className="h-2 w-32 rounded-full bg-blue-200">
            <div className="h-2 rounded-full bg-blue-600 transition-all" style={{ width: `${cl.percent}%` }} />
          </div>
          <span className="text-xs font-semibold text-blue-700">{cl.percent}%</span>
        </div>
      </div>
      <div className="grid grid-cols-2 md:grid-cols-3 gap-2">
        {cl.steps.map(s => (
          <Link key={s.id} href={s.href}
            className={`flex items-center gap-2 rounded-lg px-3 py-2 text-xs transition-colors ${
              s.done ? "bg-blue-100 text-blue-700 line-through opacity-60" : "bg-white text-slate-700 hover:bg-blue-100 border border-blue-100"
            }`}>
            <span>{s.done ? "✓" : "○"}</span>
            {s.label}
          </Link>
        ))}
      </div>
    </div>
  );
}

export default function DashboardPage() {
  const { token } = useAuth();
  const [data, setData] = useState<DashboardMetrics | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  async function load() {
    if (!token) return;
    try {
      const data = await getMetrics(token);
      setData(data);
      setError(null);
    } catch {
      setError("Failed to load metrics");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
    const id = setInterval(() => void load(), 30_000);
    return () => clearInterval(id);
  }, [token]); // eslint-disable-line react-hooks/exhaustive-deps

  if (loading) return <Shell><p className="text-slate-400 text-sm">Loading metrics…</p></Shell>;
  if (error || !data) return <Shell><p className="text-red-400 text-sm">{error ?? "No data"}</p></Shell>;

  const maxHour = Math.max(...data.queries_by_hour.map((h) => h.count), 1);
  const maxDay  = Math.max(...data.queries_by_day.map((d) => d.count), 1);
  const totalDecisions = (data.queries_today + data.denied_today + data.approval_required_today) || 1;

  return (
    <Shell>
      <div className="flex items-center justify-between mb-6">
        <h1 className="text-xl font-semibold text-slate-900">Dashboard</h1>
        <span className="text-xs text-slate-400">Auto-refreshes every 30 s</span>
      </div>

      {token && <OnboardingChecklist token={token} />}

      {/* KPI tiles */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-8">
        <Kpi label="Queries today"       value={data.queries_today}       accent="blue"   />
        <Kpi label="Avg latency"         value={`${data.avg_latency_ms} ms`} accent="violet" />
        <Kpi label="Pending approvals"   value={data.approvals_pending}   accent="amber"  badge={data.approvals_pending > 0} />
        <Kpi label="Indexed documents"   value={data.indexed_documents}   accent="green"  />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 mb-6">
        {/* Queries by hour */}
        <div className="lg:col-span-2 bg-white rounded-xl border border-slate-200 p-5">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-sm font-semibold text-slate-700">Queries — last 24 h</h2>
            <span className="text-xs text-slate-400">{data.queries_today} total</span>
          </div>
          <div className="flex items-end gap-0.5 h-28">
            {data.queries_by_hour.map((h) => (
              <div key={h.hour} className="flex-1 h-full flex items-end group relative">
                <div
                  className="w-full rounded-t bg-blue-500 transition-all duration-200 group-hover:bg-blue-400"
                  style={{ height: `${Math.max(Math.round((h.count / maxHour) * 100), h.count ? 3 : 0)}%` }}
                />
                <div className="absolute -top-7 left-1/2 -translate-x-1/2 hidden group-hover:flex bg-slate-800 text-white text-xs rounded px-1.5 py-0.5 whitespace-nowrap z-10">
                  {h.hour}: {h.count}
                </div>
              </div>
            ))}
          </div>
          <div className="flex justify-between mt-1 text-xs text-slate-400">
            <span>{data.queries_by_hour[0]?.hour}</span>
            <span>{data.queries_by_hour[11]?.hour}</span>
            <span>{data.queries_by_hour[23]?.hour}</span>
          </div>
        </div>

        {/* Policy breakdown */}
        <div className="bg-white rounded-xl border border-slate-200 p-5">
          <h2 className="text-sm font-semibold text-slate-700 mb-4">Policy decisions (24 h)</h2>
          <div className="space-y-3">
            <PolicyBar label="Allowed"          pct={data.policy_breakdown.allow}            color="bg-green-500"  count={data.queries_today} />
            <PolicyBar label="Denied"           pct={data.policy_breakdown.deny}             color="bg-red-500"    count={data.denied_today} />
            <PolicyBar label="Needs approval"   pct={data.policy_breakdown.require_approval} color="bg-amber-400"  count={data.approval_required_today} />
          </div>
          <p className="mt-4 text-xs text-slate-400">{totalDecisions} total decision{totalDecisions !== 1 ? "s" : ""}</p>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* 7-day trend */}
        <div className="bg-white rounded-xl border border-slate-200 p-5">
          <h2 className="text-sm font-semibold text-slate-700 mb-4">7-day query trend</h2>
          <div className="flex items-end gap-1 h-20">
            {data.queries_by_day.map((d) => (
              <div key={d.day} className="flex-1 h-full flex flex-col items-center justify-end gap-1">
                <div
                  className="w-full rounded-t bg-violet-500"
                  style={{ height: `${Math.max(Math.round((d.count / maxDay) * 100), d.count ? 4 : 0)}%` }}
                />
                <span className="text-xs text-slate-400 shrink-0">{d.day}</span>
              </div>
            ))}
          </div>
        </div>

        {/* Recent activity */}
        <div className="lg:col-span-2 bg-white rounded-xl border border-slate-200 p-5">
          <h2 className="text-sm font-semibold text-slate-700 mb-4">Recent activity</h2>
          {data.recent_events.length === 0 ? (
            <p className="text-slate-400 text-sm">No events yet</p>
          ) : (
            <ul className="divide-y divide-slate-100">
              {data.recent_events.map((ev, i) => (
                <li key={i} className="py-2 flex items-start gap-3">
                  <EventDot type={ev.event_type} />
                  <div className="flex-1 min-w-0">
                    <p className="text-sm text-slate-700 truncate">{ev.payload_summary}</p>
                    <p className="text-xs text-slate-400">{formatTime(ev.created_at)}</p>
                  </div>
                  <span className="text-xs text-slate-400 shrink-0">{friendlyType(ev.event_type)}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </Shell>
  );
}

// ── Sub-components ─────────────────────────────────────────────────────────────

function Shell({ children }: { children: React.ReactNode }) {
  return (
    <main className="flex-1 overflow-y-auto bg-slate-50 p-6 min-h-screen">
      {children}
    </main>
  );
}

type Accent = "blue" | "violet" | "amber" | "green";

const accentMap: Record<Accent, { icon: string; bg: string; text: string }> = {
  blue:   { icon: "💬", bg: "bg-blue-50",   text: "text-blue-700"   },
  violet: { icon: "⚡", bg: "bg-violet-50", text: "text-violet-700" },
  amber:  { icon: "⏳", bg: "bg-amber-50",  text: "text-amber-700"  },
  green:  { icon: "📄", bg: "bg-green-50",  text: "text-green-700"  },
};

function Kpi({
  label, value, accent, badge,
}: {
  label: string;
  value: string | number;
  accent: Accent;
  badge?: boolean;
}) {
  const a = accentMap[accent];
  return (
    <div className={`rounded-xl border border-slate-200 bg-white p-4 flex flex-col gap-2`}>
      <div className="flex items-center justify-between">
        <span className="text-xs text-slate-500 font-medium">{label}</span>
        {badge && (
          <span className="text-xs bg-amber-100 text-amber-700 font-semibold px-1.5 py-0.5 rounded-full">!</span>
        )}
      </div>
      <span className={`text-2xl font-bold ${a.text}`}>{value}</span>
    </div>
  );
}

function PolicyBar({ label, pct, color, count }: { label: string; pct: number; color: string; count: number }) {
  return (
    <div>
      <div className="flex justify-between text-xs mb-1">
        <span className="text-slate-600">{label}</span>
        <span className="text-slate-400">{count} ({pct}%)</span>
      </div>
      <div className="h-2 rounded-full bg-slate-100 overflow-hidden">
        <div className={`h-full rounded-full ${color} transition-all duration-500`} style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}

function EventDot({ type }: { type: string }) {
  const cls = type === "query_denied"
    ? "bg-red-500"
    : type === "query_pending_approval"
    ? "bg-amber-400"
    : type.startsWith("approval_")
    ? "bg-green-500"
    : "bg-blue-500";
  return <div className={`mt-1.5 w-2 h-2 rounded-full shrink-0 ${cls}`} />;
}

function friendlyType(type: string): string {
  const map: Record<string, string> = {
    query: "Query",
    query_denied: "Denied",
    query_pending_approval: "Approval",
    approval_approved: "Approved",
    approval_rejected: "Rejected",
    retrieval_complete: "Retrieval",
    policy_evaluation: "Policy",
  };
  return map[type] ?? type.replace(/_/g, " ");
}

function formatTime(iso: string): string {
  try {
    return new Date(iso).toLocaleString(undefined, {
      month: "short", day: "numeric",
      hour: "2-digit", minute: "2-digit",
    });
  } catch {
    return iso;
  }
}
