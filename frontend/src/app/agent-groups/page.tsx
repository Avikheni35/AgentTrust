"use client";

import { Bot, Loader2, Plus, Trash2, Users } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { createAgentGroup, deleteAgentGroup, listAgentGroups } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { AgentGroup } from "@/lib/types";

const ROLE_COLORS: Record<string, string> = {
  coordinator: "bg-blue-100 text-blue-700 dark:bg-blue-900 dark:text-blue-300",
  specialist: "bg-slate-100 text-slate-700 dark:bg-slate-700 dark:text-slate-300",
};

export default function AgentGroupsPage() {
  const { token } = useAuth();
  const [groups, setGroups] = useState<AgentGroup[]>([]);
  const [loading, setLoading] = useState(true);
  const [showCreate, setShowCreate] = useState(false);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!token) return;
    listAgentGroups(token)
      .then(setGroups)
      .catch(() => setError("Failed to load teams"))
      .finally(() => setLoading(false));
  }, [token]);

  async function handleCreate() {
    if (!token || !name.trim()) return;
    setCreating(true);
    setError(null);
    try {
      const g = await createAgentGroup(token, { name: name.trim(), description: description.trim() || undefined });
      setGroups((prev) => [g, ...prev]);
      setShowCreate(false);
      setName("");
      setDescription("");
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to create team");
    } finally {
      setCreating(false);
    }
  }

  async function handleDelete(id: string) {
    if (!token) return;
    if (!confirm("Delete this team?")) return;
    try {
      await deleteAgentGroup(token, id);
      setGroups((prev) => prev.filter((g) => g.id !== id));
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to delete team");
    }
  }

  return (
    <div className="p-6 max-w-5xl mx-auto">
      {/* Header */}
      <div className="flex items-center justify-between mb-6">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 dark:text-slate-100 flex items-center gap-2">
            <Users className="h-6 w-6 text-blue-500" />
            Agent Teams
          </h1>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            Group agents into teams. A coordinator agent plans and delegates subtasks to specialists.
          </p>
        </div>
        <button
          onClick={() => setShowCreate(true)}
          className="flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 transition-colors"
        >
          <Plus className="h-4 w-4" />
          New Team
        </button>
      </div>

      {error && (
        <div className="mb-4 rounded-lg bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 px-4 py-3 text-sm text-red-700 dark:text-red-400">
          {error}
        </div>
      )}

      {/* Create modal */}
      {showCreate && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
          <div className="w-full max-w-md rounded-xl bg-white dark:bg-slate-800 p-6 shadow-xl">
            <h2 className="mb-4 text-lg font-semibold text-slate-900 dark:text-slate-100">Create Agent Team</h2>
            <div className="space-y-4">
              <div>
                <label className="block text-xs font-medium text-slate-600 dark:text-slate-400 mb-1">Team Name *</label>
                <input
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="e.g. Finance Research Team"
                  className="w-full rounded-lg border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-700 px-3 py-2 text-sm text-slate-900 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-blue-500"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-600 dark:text-slate-400 mb-1">Description</label>
                <textarea
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  rows={3}
                  placeholder="What is this team responsible for?"
                  className="w-full rounded-lg border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-700 px-3 py-2 text-sm text-slate-900 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-blue-500 resize-none"
                />
              </div>
            </div>
            <div className="mt-5 flex justify-end gap-3">
              <button
                onClick={() => { setShowCreate(false); setName(""); setDescription(""); }}
                className="rounded-lg px-4 py-2 text-sm text-slate-600 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-700 transition-colors"
              >
                Cancel
              </button>
              <button
                onClick={handleCreate}
                disabled={!name.trim() || creating}
                className="flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50 transition-colors"
              >
                {creating && <Loader2 className="h-4 w-4 animate-spin" />}
                Create Team
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Groups list */}
      {loading ? (
        <div className="flex items-center justify-center py-20">
          <Loader2 className="h-8 w-8 animate-spin text-blue-500" />
        </div>
      ) : groups.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-200 dark:border-slate-700 p-16 text-center">
          <Users className="mx-auto h-12 w-12 text-slate-300 dark:text-slate-600 mb-4" />
          <p className="text-slate-500 dark:text-slate-400 font-medium">No teams yet</p>
          <p className="text-sm text-slate-400 dark:text-slate-500 mt-1">
            Create a team and add agents to let them collaborate on tasks.
          </p>
        </div>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {groups.map((group) => (
            <div
              key={group.id}
              className="relative rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 p-5 hover:shadow-md transition-shadow"
            >
              {/* Delete */}
              <button
                onClick={(e) => { e.preventDefault(); handleDelete(group.id); }}
                className="absolute top-4 right-4 rounded-lg p-1.5 text-slate-400 hover:bg-red-50 hover:text-red-500 dark:hover:bg-red-900/20 transition-colors"
              >
                <Trash2 className="h-4 w-4" />
              </button>

              <Link href={`/agent-groups/${group.id}`} className="block">
                <div className="flex items-center gap-3 mb-3 pr-6">
                  <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-blue-100 dark:bg-blue-900/40">
                    <Users className="h-5 w-5 text-blue-600 dark:text-blue-400" />
                  </div>
                  <div className="min-w-0">
                    <p className="font-semibold text-slate-900 dark:text-slate-100 truncate">{group.name}</p>
                    <p className="text-xs text-slate-400">{group.members.length} member{group.members.length !== 1 ? "s" : ""}</p>
                  </div>
                </div>

                {group.description && (
                  <p className="text-sm text-slate-500 dark:text-slate-400 line-clamp-2 mb-3">
                    {group.description}
                  </p>
                )}

                {/* Members preview */}
                {group.members.length > 0 && (
                  <div className="flex flex-wrap gap-1.5">
                    {group.members.slice(0, 4).map((m) => (
                      <span
                        key={m.id}
                        className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ${ROLE_COLORS[m.role]}`}
                      >
                        <Bot className="h-3 w-3" />
                        {m.agent_name ?? "Agent"}
                        {m.role === "coordinator" && (
                          <span className="text-blue-500 dark:text-blue-400 ml-0.5">★</span>
                        )}
                      </span>
                    ))}
                    {group.members.length > 4 && (
                      <span className="rounded-full bg-slate-100 dark:bg-slate-700 px-2 py-0.5 text-xs text-slate-500">
                        +{group.members.length - 4} more
                      </span>
                    )}
                  </div>
                )}
              </Link>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
