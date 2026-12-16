"use client";

import clsx from "clsx";
import { ChevronDown, ChevronUp, Loader2, PlayCircle, Plus, Pencil, Trash2, ShieldAlert, ToggleLeft, ToggleRight } from "lucide-react";
import { useEffect, useState } from "react";
import { createPolicy, deletePolicy, listPolicies, simulatePolicy, updatePolicy, type PolicySimulateResult } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { Policy, PolicyCondition } from "@/lib/types";

const DECISION_STYLES: Record<string, string> = {
  allow:            "bg-green-100 text-green-700",
  deny:             "bg-red-100 text-red-700",
  require_approval: "bg-amber-100 text-amber-700",
};

const DECISION_LABELS: Record<string, string> = {
  allow:            "Allow",
  deny:             "Deny",
  require_approval: "Require approval",
};

const OPERATORS = ["equals", "not_equals", "greater_than", "less_than", "in", "not_in", "contains"];
const USER_FIELDS = ["role", "department", "region"];

type ConditionRow = { source: "action_data" | "user"; field: string; operator: string; value: string };

function emptyCondition(): ConditionRow {
  return { source: "action_data", field: "", operator: "equals", value: "" };
}

export default function PoliciesPage() {
  const { token } = useAuth();
  const [policies, setPolicies] = useState<Policy[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [showModal, setShowModal] = useState(false);
  const [editing, setEditing] = useState<Policy | null>(null);
  const [toggling, setToggling] = useState<Record<string, boolean>>({});
  const [simulatingId, setSimulatingId] = useState<string | null>(null);
  const [openSimulate, setOpenSimulate] = useState<string | null>(null);

  async function refresh() {
    if (!token) return;
    setLoading(true);
    try { setPolicies(await listPolicies(token)); }
    catch (e: unknown) { setError(e instanceof Error ? e.message : "Failed to load"); }
    finally { setLoading(false); }
  }

  useEffect(() => { refresh(); }, [token]); // eslint-disable-line

  async function handleToggle(p: Policy) {
    if (!token) return;
    setToggling((prev) => ({ ...prev, [p.id]: true }));
    try {
      const updated = await updatePolicy(token, p.id, { is_active: !p.is_active });
      setPolicies((prev) => prev.map((x) => (x.id === updated.id ? updated : x)));
    } catch (e: unknown) { setError(e instanceof Error ? e.message : "Failed to update"); }
    finally { setToggling((prev) => ({ ...prev, [p.id]: false })); }
  }

  async function handleDelete(id: string, name: string) {
    if (!token || !confirm(`Delete policy "${name}"?`)) return;
    try {
      await deletePolicy(token, id);
      setPolicies((prev) => prev.filter((p) => p.id !== id));
    } catch (e: unknown) { setError(e instanceof Error ? e.message : "Delete failed"); }
  }

  return (
    <div className="max-w-5xl mx-auto px-6 py-8">
      <div className="mb-6 flex items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold text-gray-900">Policies</h1>
          <p className="text-sm text-gray-500">
            Rules evaluated before every agent action — allow, deny, or route to approval.
          </p>
        </div>
        <button
          onClick={() => { setEditing(null); setShowModal(true); }}
          className="flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 transition-colors"
        >
          <Plus className="h-4 w-4" />
          New policy
        </button>
      </div>

      {error && (
        <div className="mb-4 rounded-lg bg-red-50 border border-red-200 px-4 py-2 text-sm text-red-700">{error}</div>
      )}

      {loading ? (
        <div className="flex items-center justify-center py-20">
          <Loader2 className="h-6 w-6 animate-spin text-gray-400" />
        </div>
      ) : policies.length === 0 ? (
        <div className="rounded-xl border-2 border-dashed border-gray-200 py-20 text-center">
          <ShieldAlert className="mx-auto mb-3 h-10 w-10 text-gray-300" />
          <p className="text-sm font-medium text-gray-500">No policies yet</p>
          <p className="text-xs text-gray-400 mt-1">Create your first policy to control what agents can do</p>
        </div>
      ) : (
        <div className="flex flex-col gap-3">
          {policies.map((p) => (
            <div key={p.id} className="rounded-xl border border-gray-200 bg-white px-5 py-4">
              <div className="flex items-start gap-4">
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-3 flex-wrap">
                    <span className="font-medium text-gray-900">{p.name}</span>
                    <span className={clsx("rounded-full px-2.5 py-0.5 text-xs font-medium", DECISION_STYLES[p.decision] ?? "bg-gray-100 text-gray-600")}>
                      {DECISION_LABELS[p.decision] ?? p.decision}
                    </span>
                    {!p.is_active && (
                      <span className="rounded-full px-2.5 py-0.5 text-xs font-medium bg-gray-100 text-gray-400">
                        Inactive
                      </span>
                    )}
                  </div>

                  {p.description && (
                    <p className="mt-0.5 text-sm text-gray-500 truncate">{p.description}</p>
                  )}

                  <div className="mt-1.5 flex items-center gap-3 text-xs text-gray-400 flex-wrap">
                    <span>Action: <span className="text-gray-600 font-mono">{p.rules.action || "any"}</span></span>
                    <span>·</span>
                    <span>{p.rules.conditions.length} condition{p.rules.conditions.length !== 1 ? "s" : ""}</span>
                    <span>·</span>
                    <span>Priority {p.priority}</span>
                    <span>·</span>
                    <span>v{p.version}</span>
                    {p.decision === "require_approval" && p.approver_role && (
                      <><span>·</span><span>Approver: <span className="text-gray-600">{p.approver_role}</span></span></>
                    )}
                  </div>
                </div>

                <div className="flex items-center gap-2 shrink-0">
                  <button
                    onClick={() => setOpenSimulate(openSimulate === p.id ? null : p.id)}
                    title="Simulate"
                    className="rounded-lg border border-gray-200 p-1.5 text-gray-400 hover:bg-violet-50 hover:text-violet-600 transition-colors"
                  >
                    {openSimulate === p.id ? <ChevronUp className="h-4 w-4" /> : <PlayCircle className="h-4 w-4" />}
                  </button>
                  <button
                    onClick={() => handleToggle(p)}
                    disabled={toggling[p.id]}
                    title={p.is_active ? "Deactivate" : "Activate"}
                    className="text-gray-400 hover:text-blue-600 disabled:opacity-50 transition-colors"
                  >
                    {toggling[p.id]
                      ? <Loader2 className="h-5 w-5 animate-spin" />
                      : p.is_active
                      ? <ToggleRight className="h-5 w-5 text-blue-600" />
                      : <ToggleLeft className="h-5 w-5" />}
                  </button>
                  <button
                    onClick={() => { setEditing(p); setShowModal(true); }}
                    className="rounded-lg border border-gray-200 p-1.5 text-gray-400 hover:bg-blue-50 hover:text-blue-600 transition-colors"
                  >
                    <Pencil className="h-4 w-4" />
                  </button>
                  <button
                    onClick={() => handleDelete(p.id, p.name)}
                    className="rounded-lg border border-gray-200 p-1.5 text-gray-400 hover:bg-red-50 hover:text-red-600 transition-colors"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              </div>

              {openSimulate === p.id && token && (
                <SimulatePanel
                  token={token}
                  policy={p}
                  defaultAction={p.rules.action}
                  simulating={simulatingId === p.id}
                  setSimulating={(v) => setSimulatingId(v ? p.id : null)}
                />
              )}
            </div>
          ))}
        </div>
      )}

      {showModal && (
        <PolicyModal
          token={token!}
          initial={editing}
          onClose={() => setShowModal(false)}
          onSaved={(p) => {
            if (editing) {
              setPolicies((prev) => prev.map((x) => (x.id === p.id ? p : x)));
            } else {
              setPolicies((prev) => [p, ...prev]);
            }
            setShowModal(false);
          }}
        />
      )}
    </div>
  );
}

// ── Simulate Panel ────────────────────────────────────────────────────────────

function SimulatePanel({ token, policy, defaultAction, simulating, setSimulating }: {
  token: string;
  policy: Policy;
  defaultAction: string;
  simulating: boolean;
  setSimulating: (v: boolean) => void;
}) {
  const [action, setAction] = useState(defaultAction);
  const [actionDataRaw, setActionDataRaw] = useState("{}");
  const [userRoles, setUserRoles] = useState("");
  const [userDept, setUserDept] = useState("");
  const [userRegion, setUserRegion] = useState("");
  const [result, setResult] = useState<PolicySimulateResult | null>(null);
  const [err, setErr] = useState<string | null>(null);

  async function run() {
    setResult(null);
    setErr(null);
    setSimulating(true);
    try {
      let action_data: Record<string, unknown> = {};
      try { action_data = JSON.parse(actionDataRaw); } catch { setErr("action_data must be valid JSON"); setSimulating(false); return; }
      const res = await simulatePolicy(token, policy.id, {
        action: action.trim() || policy.rules.action,
        action_data,
        user_roles: userRoles ? userRoles.split(",").map((r) => r.trim()).filter(Boolean) : [],
        user_department: userDept.trim() || undefined,
        user_region: userRegion.trim() || undefined,
      });
      setResult(res);
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : "Simulation failed");
    } finally {
      setSimulating(false);
    }
  }

  const decisionColors: Record<string, string> = {
    allow: "bg-green-50 border-green-200 text-green-800",
    deny: "bg-red-50 border-red-200 text-red-800",
    require_approval: "bg-amber-50 border-amber-200 text-amber-800",
  };

  return (
    <div className="mt-3 border-t border-gray-100 pt-3">
      <p className="mb-2 text-xs font-semibold text-violet-600 uppercase tracking-wide">Dry-run simulation</p>
      <div className="grid grid-cols-2 gap-2 text-xs">
        <div>
          <label className="block text-gray-400 mb-0.5">Action</label>
          <input value={action} onChange={(e) => setAction(e.target.value)}
            placeholder="e.g. approve_invoice"
            className="w-full rounded border border-gray-200 px-2 py-1 outline-none focus:border-violet-400" />
        </div>
        <div>
          <label className="block text-gray-400 mb-0.5">User roles (comma-sep)</label>
          <input value={userRoles} onChange={(e) => setUserRoles(e.target.value)}
            placeholder="e.g. admin, finance_controller"
            className="w-full rounded border border-gray-200 px-2 py-1 outline-none focus:border-violet-400" />
        </div>
        <div>
          <label className="block text-gray-400 mb-0.5">Department</label>
          <input value={userDept} onChange={(e) => setUserDept(e.target.value)}
            placeholder="e.g. finance"
            className="w-full rounded border border-gray-200 px-2 py-1 outline-none focus:border-violet-400" />
        </div>
        <div>
          <label className="block text-gray-400 mb-0.5">Region</label>
          <input value={userRegion} onChange={(e) => setUserRegion(e.target.value)}
            placeholder="e.g. EMEA"
            className="w-full rounded border border-gray-200 px-2 py-1 outline-none focus:border-violet-400" />
        </div>
        <div className="col-span-2">
          <label className="block text-gray-400 mb-0.5">action_data (JSON)</label>
          <textarea value={actionDataRaw} onChange={(e) => setActionDataRaw(e.target.value)}
            rows={2}
            className="w-full rounded border border-gray-200 px-2 py-1 font-mono outline-none focus:border-violet-400 resize-none" />
        </div>
      </div>
      <div className="mt-2 flex items-center gap-3">
        <button onClick={run} disabled={simulating}
          className="flex items-center gap-1.5 rounded-lg bg-violet-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-violet-700 disabled:opacity-50 transition-colors">
          {simulating ? <Loader2 className="h-3 w-3 animate-spin" /> : <PlayCircle className="h-3 w-3" />}
          Run simulation
        </button>
      </div>
      {err && <p className="mt-2 text-xs text-red-600">{err}</p>}
      {result && (
        <div className={clsx("mt-2 rounded-lg border px-3 py-2 text-xs", decisionColors[result.decision] ?? "bg-gray-50 border-gray-200 text-gray-700")}>
          <span className="font-semibold uppercase">{result.matched ? "MATCH" : "NO MATCH"}</span>
          {" · "}
          <span className="font-semibold">{result.decision}</span>
          {" — "}
          {result.reason}
          {result.approver_role && <span className="ml-1">(approver: {result.approver_role})</span>}
        </div>
      )}
    </div>
  );
}

// ── Policy Modal ──────────────────────────────────────────────────────────────

function PolicyModal({ token, initial, onClose, onSaved }: {
  token: string;
  initial: Policy | null;
  onClose: () => void;
  onSaved: (p: Policy) => void;
}) {
  const isEdit = initial !== null;

  const [name, setName] = useState(initial?.name ?? "");
  const [description, setDescription] = useState(initial?.description ?? "");
  const [action, setAction] = useState(initial?.rules.action ?? "");
  const [decision, setDecision] = useState<string>(initial?.decision ?? "allow");
  const [approverRole, setApproverRole] = useState(initial?.approver_role ?? "");
  const [priority, setPriority] = useState(String(initial?.priority ?? 10));
  const [conditions, setConditions] = useState<ConditionRow[]>(
    initial?.rules.conditions.length
      ? initial.rules.conditions.map((c) => ({
          source: c.source,
          field: c.field,
          operator: c.operator,
          value: Array.isArray(c.value) ? c.value.join(", ") : String(c.value),
        }))
      : [emptyCondition()]
  );
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function addCondition() {
    setConditions((p) => [...p, emptyCondition()]);
  }

  function removeCondition(i: number) {
    setConditions((p) => p.filter((_, idx) => idx !== i));
  }

  function updateCondition(i: number, patch: Partial<ConditionRow>) {
    setConditions((p) => p.map((c, idx) => idx === i ? { ...c, ...patch } : c));
  }

  async function handleSave() {
    if (!name.trim()) { setError("Name is required."); return; }
    setSaving(true);
    setError(null);
    try {
      const parsedConditions = conditions
        .filter((c) => c.field.trim())
        .map((c) => {
          let value: unknown = c.value;
          if (c.operator === "in" || c.operator === "not_in") {
            value = c.value.split(",").map((v) => v.trim()).filter(Boolean);
          } else if (!isNaN(Number(c.value)) && c.value.trim() !== "") {
            value = Number(c.value);
          }
          return { source: c.source, field: c.field, operator: c.operator, value };
        });

      const body = {
        name,
        description: description || undefined,
        rules: { action: action.trim(), conditions: parsedConditions },
        decision,
        approver_role: decision === "require_approval" ? (approverRole || undefined) : undefined,
        priority: parseInt(priority) || 10,
      };

      const saved = isEdit
        ? await updatePolicy(token, initial!.id, body)
        : await createPolicy(token, body);

      onSaved(saved);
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
          <h2 className="font-semibold text-gray-900">{isEdit ? "Edit policy" : "New policy"}</h2>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600">✕</button>
        </div>

        <div className="px-6 py-5 space-y-4 max-h-[70vh] overflow-y-auto">
          {error && (
            <div className="rounded-lg bg-red-50 border border-red-200 px-4 py-2 text-sm text-red-700">{error}</div>
          )}

          <div className="grid grid-cols-2 gap-3">
            <div className="col-span-2">
              <label className="block text-xs font-medium text-gray-500 mb-1">Name</label>
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. Block high-value invoice approvals"
                className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500"
              />
            </div>
            <div className="col-span-2">
              <label className="block text-xs font-medium text-gray-500 mb-1">Description</label>
              <input
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="Optional description"
                className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500"
              />
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-medium text-gray-500 mb-1">Action type</label>
              <input
                value={action}
                onChange={(e) => setAction(e.target.value)}
                placeholder="e.g. approve_invoice (blank = any)"
                className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-500 mb-1">Priority</label>
              <input
                type="number"
                value={priority}
                onChange={(e) => setPriority(e.target.value)}
                min={1}
                className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500"
              />
              <p className="text-xs text-gray-400 mt-0.5">Higher = evaluated first</p>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-medium text-gray-500 mb-1">Decision</label>
              <select
                value={decision}
                onChange={(e) => setDecision(e.target.value)}
                className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500"
              >
                <option value="allow">Allow</option>
                <option value="deny">Deny</option>
                <option value="require_approval">Require approval</option>
              </select>
            </div>
            {decision === "require_approval" && (
              <div>
                <label className="block text-xs font-medium text-gray-500 mb-1">Approver role</label>
                <input
                  value={approverRole}
                  onChange={(e) => setApproverRole(e.target.value)}
                  placeholder="e.g. finance_controller"
                  className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500"
                />
              </div>
            )}
          </div>

          {/* Conditions */}
          <div>
            <div className="flex items-center justify-between mb-2">
              <label className="text-xs font-semibold text-gray-500 uppercase tracking-wide">
                Conditions
              </label>
              <button onClick={addCondition} className="text-xs text-blue-600 hover:underline">
                + Add condition
              </button>
            </div>
            <p className="text-xs text-gray-400 mb-2">
              All conditions must match. Leave conditions empty to match any action.
            </p>
            <div className="space-y-2">
              {conditions.map((cond, i) => (
                <div key={i} className="rounded-lg border border-gray-200 px-3 py-2.5 space-y-2">
                  <div className="grid grid-cols-2 gap-2">
                    <div>
                      <label className="block text-xs text-gray-400 mb-0.5">Source</label>
                      <select
                        value={cond.source}
                        onChange={(e) => updateCondition(i, {
                          source: e.target.value as "action_data" | "user",
                          field: "",
                        })}
                        className="w-full rounded border border-gray-200 px-2 py-1 text-xs outline-none focus:border-blue-500"
                      >
                        <option value="action_data">Action data</option>
                        <option value="user">User</option>
                      </select>
                    </div>
                    <div>
                      <label className="block text-xs text-gray-400 mb-0.5">Field</label>
                      {cond.source === "user" ? (
                        <select
                          value={cond.field}
                          onChange={(e) => updateCondition(i, { field: e.target.value })}
                          className="w-full rounded border border-gray-200 px-2 py-1 text-xs outline-none focus:border-blue-500"
                        >
                          <option value="">Select…</option>
                          {USER_FIELDS.map((f) => <option key={f} value={f}>{f}</option>)}
                        </select>
                      ) : (
                        <input
                          value={cond.field}
                          onChange={(e) => updateCondition(i, { field: e.target.value })}
                          placeholder="e.g. amount"
                          className="w-full rounded border border-gray-200 px-2 py-1 text-xs outline-none focus:border-blue-500"
                        />
                      )}
                    </div>
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <div>
                      <label className="block text-xs text-gray-400 mb-0.5">Operator</label>
                      <select
                        value={cond.operator}
                        onChange={(e) => updateCondition(i, { operator: e.target.value })}
                        className="w-full rounded border border-gray-200 px-2 py-1 text-xs outline-none focus:border-blue-500"
                      >
                        {OPERATORS.map((op) => <option key={op} value={op}>{op}</option>)}
                      </select>
                    </div>
                    <div>
                      <label className="block text-xs text-gray-400 mb-0.5">
                        Value{(cond.operator === "in" || cond.operator === "not_in") ? " (comma-separated)" : ""}
                      </label>
                      <input
                        value={cond.value}
                        onChange={(e) => updateCondition(i, { value: e.target.value })}
                        placeholder={cond.operator === "in" || cond.operator === "not_in" ? "val1, val2" : "value"}
                        className="w-full rounded border border-gray-200 px-2 py-1 text-xs outline-none focus:border-blue-500"
                      />
                    </div>
                  </div>
                  {conditions.length > 1 && (
                    <div className="flex justify-end">
                      <button
                        onClick={() => removeCondition(i)}
                        className="text-xs text-red-400 hover:text-red-600"
                      >
                        Remove
                      </button>
                    </div>
                  )}
                </div>
              ))}
            </div>
          </div>
        </div>

        <div className="flex items-center justify-end gap-3 border-t border-gray-100 px-6 py-4">
          <button
            onClick={onClose}
            className="rounded-lg border border-gray-200 px-4 py-2 text-sm font-medium text-gray-600 hover:bg-gray-50 transition-colors"
          >
            Cancel
          </button>
          <button
            onClick={handleSave}
            disabled={saving}
            className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50 transition-colors flex items-center gap-2"
          >
            {saving ? <><Loader2 className="h-4 w-4 animate-spin" />Saving…</> : isEdit ? "Save changes" : "Create policy"}
          </button>
        </div>
      </div>
    </div>
  );
}
