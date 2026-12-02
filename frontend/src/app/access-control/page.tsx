"use client";

import { useEffect, useState } from "react";
import {
  ShieldCheck, ShieldAlert, ShieldOff, Globe, Lock,
  CheckCircle2, XCircle, Clock, AlertTriangle,
  Plus, Trash2, RefreshCw, ChevronDown,
} from "lucide-react";
import clsx from "clsx";
import { useAuth } from "@/lib/auth";
import {
  getPolicyBundle, getRoleMatrix, setRoleAccess, updatePolicyBundle,
  type PolicyBundle,
} from "@/lib/api";

// ── Constants ─────────────────────────────────────────────────────────────────

const SENSITIVITY_LEVELS = ["public", "internal", "confidential", "restricted"] as const;
type Sensitivity = typeof SENSITIVITY_LEVELS[number];

const SENSITIVITY_META: Record<Sensitivity, { label: string; color: string; bg: string; icon: React.ElementType; impact: string }> = {
  public:       { label: "Public",       color: "text-emerald-600", bg: "bg-emerald-50 dark:bg-emerald-950",  icon: Globe,       impact: "No restrictions — anonymous data, documentation, public-facing content" },
  internal:     { label: "Internal",     color: "text-blue-600",    bg: "bg-blue-50 dark:bg-blue-950",        icon: ShieldCheck, impact: "Employees only — internal docs, Slack, ticketing, general business data" },
  confidential: { label: "Confidential", color: "text-amber-600",   bg: "bg-amber-50 dark:bg-amber-950",      icon: ShieldAlert, impact: "Need-to-know — financials, customer PII, HR records, vendor contracts" },
  restricted:   { label: "Restricted",   color: "text-red-600",     bg: "bg-red-50 dark:bg-red-950",          icon: Lock,        impact: "Strictly controlled — payroll, M&A data, executive comms, audit logs" },
};

const DECISIONS = ["ALLOW", "DENY", "REQUIRE_APPROVAL"] as const;
const DECISION_META = {
  ALLOW:            { label: "Allow",            color: "text-emerald-600", bg: "bg-emerald-100", icon: CheckCircle2 },
  DENY:             { label: "Deny",             color: "text-red-600",     bg: "bg-red-100",     icon: XCircle },
  REQUIRE_APPROVAL: { label: "Require Approval", color: "text-amber-600",   bg: "bg-amber-100",   icon: Clock },
};

const DEFAULT_ROLES = ["admin", "hr_manager", "finance_controller", "support_agent", "guest"];

// ── Helpers ───────────────────────────────────────────────────────────────────

function SensitivityPill({ value }: { value: string }) {
  const meta = SENSITIVITY_META[value as Sensitivity];
  if (!meta) return <span className="text-sm text-slate-400">{value}</span>;
  const Icon = meta.icon;
  return (
    <span className={clsx("inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium", meta.bg, meta.color)}>
      <Icon className="h-3 w-3" />{meta.label}
    </span>
  );
}

function DecisionBadge({ value }: { value: string }) {
  const meta = DECISION_META[value as keyof typeof DECISION_META];
  if (!meta) return <span className="text-sm">{value}</span>;
  const Icon = meta.icon;
  return (
    <span className={clsx("inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium", meta.bg, meta.color)}>
      <Icon className="h-3 w-3" />{meta.label}
    </span>
  );
}

// ── Main Page ─────────────────────────────────────────────────────────────────

export default function AccessControlPage() {
  const { token } = useAuth();
  const [bundle, setBundle] = useState<PolicyBundle | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState<string | null>(null);
  const [tab, setTab] = useState<"matrix" | "approvals" | "rules">("matrix");
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);

  // Rule builder state
  const [newRule, setNewRule] = useState({ role: "*", tool: "*", sensitivity: "*", decision: "DENY" });
  const [newRole, setNewRole] = useState("");

  useEffect(() => {
    if (!token) return;
    load();
  }, [token]);

  async function load() {
    setLoading(true);
    try {
      const b = await getPolicyBundle(token!);
      setBundle(b);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to load");
    } finally {
      setLoading(false);
    }
  }

  async function handleSetAccess(role: string, sensitivity: string) {
    if (!token || !bundle) return;
    setSaving(`${role}-${sensitivity}`);
    try {
      const updated = await setRoleAccess(token, role, sensitivity);
      setBundle(updated);
      flash("Saved");
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Save failed");
    } finally {
      setSaving(null);
    }
  }

  async function handleSetApprover(sensitivity: string, approverRole: string) {
    if (!token || !bundle) return;
    setSaving(`approver-${sensitivity}`);
    try {
      const updated = await updatePolicyBundle(token, {
        approval_roles: { ...bundle.approval_roles, [sensitivity]: approverRole || "" },
      });
      setBundle(updated);
      flash("Saved");
    } catch {
      setError("Save failed");
    } finally {
      setSaving(null);
    }
  }

  async function handleAddRule() {
    if (!token || !bundle) return;
    setSaving("add-rule");
    try {
      const updated = await updatePolicyBundle(token, {
        rules: [...bundle.rules, newRule],
      });
      setBundle(updated);
      setNewRule({ role: "*", tool: "*", sensitivity: "*", decision: "DENY" });
      flash("Rule added");
    } catch {
      setError("Save failed");
    } finally {
      setSaving(null);
    }
  }

  async function handleRemoveRule(idx: number) {
    if (!token || !bundle) return;
    const updated = await updatePolicyBundle(token, {
      rules: bundle.rules.filter((_, i) => i !== idx),
    });
    setBundle(updated);
    flash("Rule removed");
  }

  async function handleAddRole() {
    if (!token || !bundle || !newRole.trim()) return;
    const updated = await setRoleAccess(token, newRole.trim(), "public");
    setBundle(updated);
    setNewRole("");
    flash("Role added");
  }

  async function handleRemoveRole(role: string) {
    if (!token || !bundle) return;
    const { [role]: _, ...rest } = bundle.role_access;
    const updated = await updatePolicyBundle(token, { role_access: rest });
    setBundle(updated);
    flash("Role removed");
  }

  function flash(msg: string) {
    setSaved(msg);
    setTimeout(() => setSaved(null), 2000);
  }

  const roles = bundle ? Object.keys(bundle.role_access) : DEFAULT_ROLES;

  if (loading) {
    return (
      <div className="flex h-full items-center justify-center">
        <RefreshCw className="h-5 w-5 animate-spin text-slate-400" />
      </div>
    );
  }

  return (
    <div className="flex flex-col h-full bg-slate-50 dark:bg-slate-950">
      {/* Header */}
      <div className="bg-white dark:bg-slate-900 border-b border-slate-200 dark:border-slate-800 px-6 py-4">
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-lg font-semibold text-slate-900 dark:text-white">Access Control</h1>
            <p className="text-sm text-slate-500 mt-0.5">
              Define who can access what data. Rules are enforced locally inside each bridge.
            </p>
          </div>
          <div className="flex items-center gap-3">
            {bundle && (
              <span className="text-xs text-slate-400 bg-slate-100 dark:bg-slate-800 px-2 py-1 rounded-full">
                Bundle v{bundle.version}
              </span>
            )}
            {saved && (
              <span className="flex items-center gap-1 text-xs text-emerald-600 font-medium">
                <CheckCircle2 className="h-3.5 w-3.5" />{saved}
              </span>
            )}
            {error && (
              <span className="flex items-center gap-1 text-xs text-red-600">
                <AlertTriangle className="h-3.5 w-3.5" />{error}
              </span>
            )}
          </div>
        </div>

        {/* Tabs */}
        <div className="flex gap-1 mt-4">
          {(["matrix", "approvals", "rules"] as const).map((t) => (
            <button
              key={t}
              onClick={() => setTab(t)}
              className={clsx(
                "px-4 py-1.5 text-sm font-medium rounded-md transition-colors capitalize",
                tab === t
                  ? "bg-blue-600 text-white"
                  : "text-slate-500 hover:text-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800"
              )}
            >
              {t === "matrix" ? "Role Access Matrix" : t === "approvals" ? "Approval Routing" : "Custom Rules"}
            </button>
          ))}
        </div>
      </div>

      <div className="flex-1 overflow-y-auto p-6">

        {/* ── Tab: Role Access Matrix ───────────────────────────────────────── */}
        {tab === "matrix" && bundle && (
          <div className="space-y-6">
            <div className="bg-white dark:bg-slate-900 rounded-xl border border-slate-200 dark:border-slate-800 overflow-hidden">
              <div className="p-4 border-b border-slate-100 dark:border-slate-800">
                <p className="text-sm text-slate-500">
                  Set the maximum data sensitivity level each role can access. The bridge enforces this locally on every query.
                </p>
              </div>

              {/* Matrix table */}
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-slate-100 dark:border-slate-800">
                      <th className="text-left px-5 py-3 font-medium text-slate-500 w-48">Role</th>
                      {SENSITIVITY_LEVELS.map((s) => {
                        const meta = SENSITIVITY_META[s];
                        const Icon = meta.icon;
                        return (
                          <th key={s} className="text-center px-4 py-3 font-medium">
                            <div className="relative group inline-flex flex-col items-center">
                              <span className={clsx("inline-flex items-center gap-1.5 cursor-help", meta.color)}>
                                <Icon className="h-3.5 w-3.5" />{meta.label}
                              </span>
                              <div className="absolute bottom-full left-1/2 -translate-x-1/2 mb-2 hidden group-hover:block z-10 w-56 rounded-lg bg-slate-900 text-white text-xs px-3 py-2 shadow-lg pointer-events-none">
                                {meta.impact}
                                <div className="absolute top-full left-1/2 -translate-x-1/2 border-4 border-transparent border-t-slate-900" />
                              </div>
                            </div>
                          </th>
                        );
                      })}
                      <th className="w-10" />
                    </tr>
                  </thead>
                  <tbody>
                    {roles.map((role) => {
                      const currentLevel = bundle.role_access[role] || "public";
                      const currentIdx = SENSITIVITY_LEVELS.indexOf(currentLevel as Sensitivity);
                      return (
                        <tr key={role} className="border-b border-slate-50 dark:border-slate-800/50 hover:bg-slate-50 dark:hover:bg-slate-800/30 transition-colors">
                          <td className="px-5 py-3">
                            <span className="font-mono text-xs bg-slate-100 dark:bg-slate-800 px-2 py-1 rounded text-slate-700 dark:text-slate-300">
                              {role}
                            </span>
                          </td>
                          {SENSITIVITY_LEVELS.map((s, sIdx) => {
                            const isSelected = s === currentLevel;
                            const isAllowed = sIdx <= currentIdx;
                            const isSaving = saving === `${role}-${s}`;
                            return (
                              <td key={s} className="text-center px-4 py-3">
                                <button
                                  onClick={() => handleSetAccess(role, s)}
                                  disabled={isSaving}
                                  className={clsx(
                                    "mx-auto flex items-center justify-center w-8 h-8 rounded-full border-2 transition-all",
                                    isSelected
                                      ? clsx("border-current", SENSITIVITY_META[s].color, SENSITIVITY_META[s].bg)
                                      : isAllowed
                                      ? "border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800"
                                      : "border-transparent bg-transparent opacity-30",
                                    isSaving && "opacity-50 cursor-not-allowed"
                                  )}
                                  title={`${s}: ${SENSITIVITY_META[s as Sensitivity]?.impact ?? ""}`}
                                >
                                  {isSelected ? (
                                    <CheckCircle2 className={clsx("h-4 w-4", SENSITIVITY_META[s].color)} />
                                  ) : isAllowed ? (
                                    <div className="w-2 h-2 rounded-full bg-slate-300 dark:bg-slate-600" />
                                  ) : (
                                    <div className="w-2 h-2 rounded-full bg-slate-100 dark:bg-slate-800" />
                                  )}
                                </button>
                              </td>
                            );
                          })}
                          <td className="pr-4">
                            {role !== "admin" && role !== "*" && (
                              <button
                                onClick={() => handleRemoveRole(role)}
                                className="text-slate-300 hover:text-red-500 transition-colors"
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                              </button>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              {/* Add role */}
              <div className="p-4 border-t border-slate-100 dark:border-slate-800 flex gap-2">
                <input
                  value={newRole}
                  onChange={(e) => setNewRole(e.target.value)}
                  placeholder="New role name (e.g. procurement_manager)"
                  className="flex-1 text-sm border border-slate-200 dark:border-slate-700 rounded-lg px-3 py-1.5 bg-white dark:bg-slate-800 text-slate-900 dark:text-white placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-blue-500"
                  onKeyDown={(e) => e.key === "Enter" && handleAddRole()}
                />
                <button
                  onClick={handleAddRole}
                  className="flex items-center gap-1.5 px-3 py-1.5 text-sm bg-blue-600 text-white rounded-lg hover:bg-blue-700 transition-colors"
                >
                  <Plus className="h-3.5 w-3.5" /> Add Role
                </button>
              </div>
            </div>

            {/* Legend */}
            <div className="bg-blue-50 dark:bg-blue-950/40 border border-blue-100 dark:border-blue-900 rounded-xl p-4 text-sm text-blue-700 dark:text-blue-300">
              <strong>How it works:</strong> Click a column to set that role's maximum access level.
              The filled circle (●) is the current max. Everything to the left is also accessible.
              A bridge fetches this bundle once on startup and enforces it locally — no cloud call per query.
            </div>
          </div>
        )}

        {/* ── Tab: Approval Routing ─────────────────────────────────────────── */}
        {tab === "approvals" && bundle && (
          <div className="space-y-4">
            <div className="bg-white dark:bg-slate-900 rounded-xl border border-slate-200 dark:border-slate-800 overflow-hidden">
              <div className="p-4 border-b border-slate-100 dark:border-slate-800">
                <p className="text-sm text-slate-500">
                  When a role tries to access data above their limit, who must approve it?
                  Leave blank to deny without offering an approval path.
                </p>
              </div>
              <div className="divide-y divide-slate-50 dark:divide-slate-800">
                {SENSITIVITY_LEVELS.filter(s => s !== "public").map((s) => {
                  const meta = SENSITIVITY_META[s];
                  const Icon = meta.icon;
                  const currentApprover = bundle.approval_roles?.[s] || "";
                  const isSaving = saving === `approver-${s}`;
                  return (
                    <div key={s} className="flex items-center justify-between px-5 py-4 gap-4">
                      <div className="flex items-center gap-3 min-w-0">
                        <span className={clsx("flex items-center justify-center w-9 h-9 rounded-lg flex-shrink-0", meta.bg)}>
                          <Icon className={clsx("h-4 w-4", meta.color)} />
                        </span>
                        <div>
                          <div className={clsx("text-sm font-medium", meta.color)}>{meta.label} data</div>
                          <div className="text-xs text-slate-400">When access is blocked, route to:</div>
                        </div>
                      </div>
                      <div className="flex items-center gap-3">
                        <select
                          value={currentApprover}
                          onChange={(e) => handleSetApprover(s, e.target.value)}
                          disabled={isSaving}
                          className="text-sm border border-slate-200 dark:border-slate-700 rounded-lg px-3 py-1.5 bg-white dark:bg-slate-800 text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-blue-500"
                        >
                          <option value="">— No approval path (deny) —</option>
                          {roles.map((r) => (
                            <option key={r} value={r}>{r}</option>
                          ))}
                        </select>
                        {isSaving && <RefreshCw className="h-3.5 w-3.5 animate-spin text-slate-400" />}
                        {currentApprover && (
                          <span className="text-xs text-slate-400">
                            → <span className="font-mono">{currentApprover}</span> approves
                          </span>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>

            <div className="bg-amber-50 dark:bg-amber-950/40 border border-amber-100 dark:border-amber-900 rounded-xl p-4 text-sm text-amber-700 dark:text-amber-300">
              <strong>Approval flow:</strong> When triggered, the bridge sends a request to the cloud inbox.
              The approver sees it in the Approvals tab and clicks Approve or Deny.
              The user can then retry their query and it goes through automatically.
            </div>
          </div>
        )}

        {/* ── Tab: Custom Rules ─────────────────────────────────────────────── */}
        {tab === "rules" && bundle && (
          <div className="space-y-4">
            <div className="bg-white dark:bg-slate-900 rounded-xl border border-slate-200 dark:border-slate-800 overflow-hidden">
              <div className="p-4 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between">
                <div>
                  <div className="text-sm font-medium text-slate-700 dark:text-slate-200">Override Rules</div>
                  <p className="text-xs text-slate-400 mt-0.5">
                    Specific rules override the access matrix. Evaluated first, most specific wins.
                  </p>
                </div>
              </div>

              {/* Existing rules */}
              {bundle.rules.length === 0 ? (
                <div className="text-center py-10 text-slate-400 text-sm">
                  No custom rules — the access matrix applies to all queries.
                </div>
              ) : (
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-slate-100 dark:border-slate-800 text-xs text-slate-400 uppercase tracking-wider">
                      <th className="text-left px-5 py-2.5">Role</th>
                      <th className="text-left px-4 py-2.5">Tool</th>
                      <th className="text-left px-4 py-2.5">Sensitivity</th>
                      <th className="text-left px-4 py-2.5">Decision</th>
                      <th className="w-10" />
                    </tr>
                  </thead>
                  <tbody>
                    {bundle.rules.map((rule, idx) => (
                      <tr key={idx} className="border-b border-slate-50 dark:border-slate-800/50 hover:bg-slate-50 dark:hover:bg-slate-800/30 transition-colors">
                        <td className="px-5 py-3">
                          <span className="font-mono text-xs bg-slate-100 dark:bg-slate-800 px-2 py-0.5 rounded">
                            {rule.role}
                          </span>
                        </td>
                        <td className="px-4 py-3">
                          <span className="font-mono text-xs text-slate-500">{rule.tool}</span>
                        </td>
                        <td className="px-4 py-3">
                          {rule.sensitivity === "*" ? (
                            <span className="text-xs text-slate-400">any</span>
                          ) : (
                            <SensitivityPill value={rule.sensitivity} />
                          )}
                        </td>
                        <td className="px-4 py-3">
                          <DecisionBadge value={rule.decision} />
                        </td>
                        <td className="pr-4">
                          <button onClick={() => handleRemoveRule(idx)}
                            className="text-slate-300 hover:text-red-500 transition-colors">
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}

              {/* Add rule form */}
              <div className="p-4 border-t border-slate-100 dark:border-slate-800 bg-slate-50 dark:bg-slate-800/50">
                <div className="text-xs font-medium text-slate-500 uppercase tracking-wider mb-3">Add Rule</div>
                <div className="flex flex-wrap gap-2 items-end">
                  <div className="flex flex-col gap-1">
                    <label className="text-xs text-slate-400">Role</label>
                    <select value={newRule.role} onChange={(e) => setNewRule({ ...newRule, role: e.target.value })}
                      className="text-sm border border-slate-200 dark:border-slate-700 rounded-lg px-3 py-1.5 bg-white dark:bg-slate-800 text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-blue-500">
                      <option value="*">* (any role)</option>
                      {roles.map((r) => <option key={r} value={r}>{r}</option>)}
                    </select>
                  </div>
                  <div className="flex flex-col gap-1">
                    <label className="text-xs text-slate-400">Tool name</label>
                    <input value={newRule.tool} onChange={(e) => setNewRule({ ...newRule, tool: e.target.value })}
                      placeholder="* or get_salaries"
                      className="text-sm border border-slate-200 dark:border-slate-700 rounded-lg px-3 py-1.5 bg-white dark:bg-slate-800 text-slate-900 dark:text-white placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-blue-500 w-40" />
                  </div>
                  <div className="flex flex-col gap-1">
                    <label className="text-xs text-slate-400">Sensitivity</label>
                    <select value={newRule.sensitivity} onChange={(e) => setNewRule({ ...newRule, sensitivity: e.target.value })}
                      className="text-sm border border-slate-200 dark:border-slate-700 rounded-lg px-3 py-1.5 bg-white dark:bg-slate-800 text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-blue-500">
                      <option value="*">* (any)</option>
                      {SENSITIVITY_LEVELS.map((s) => <option key={s} value={s}>{s}</option>)}
                    </select>
                  </div>
                  <div className="flex flex-col gap-1">
                    <label className="text-xs text-slate-400">Decision</label>
                    <select value={newRule.decision} onChange={(e) => setNewRule({ ...newRule, decision: e.target.value })}
                      className="text-sm border border-slate-200 dark:border-slate-700 rounded-lg px-3 py-1.5 bg-white dark:bg-slate-800 text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-blue-500">
                      {DECISIONS.map((d) => <option key={d} value={d}>{d}</option>)}
                    </select>
                  </div>
                  <button onClick={handleAddRule} disabled={saving === "add-rule"}
                    className="flex items-center gap-1.5 px-4 py-1.5 text-sm bg-blue-600 text-white rounded-lg hover:bg-blue-700 transition-colors disabled:opacity-50 self-end">
                    <Plus className="h-3.5 w-3.5" /> Add Rule
                  </button>
                </div>
              </div>
            </div>

            {/* Examples */}
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-sm">
              {[
                { label: "Block salary access for support agents", rule: { role: "support_agent", tool: "get_salaries", sensitivity: "*", decision: "DENY" } },
                { label: "Always approve invoice writes", rule: { role: "*", tool: "create_invoice", sensitivity: "*", decision: "REQUIRE_APPROVAL" } },
                { label: "Allow finance_controller all confidential", rule: { role: "finance_controller", tool: "*", sensitivity: "confidential", decision: "ALLOW" } },
              ].map(({ label, rule }) => (
                <button key={label} onClick={() => setNewRule(rule)}
                  className="text-left p-3 rounded-lg border border-dashed border-slate-200 dark:border-slate-700 hover:border-blue-400 hover:bg-blue-50 dark:hover:bg-blue-950/40 transition-colors text-slate-500 dark:text-slate-400 text-xs">
                  <span className="text-blue-600 dark:text-blue-400 font-medium block mb-1">Use as template →</span>
                  {label}
                </button>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
