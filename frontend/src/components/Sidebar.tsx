"use client";

import clsx from "clsx";
import {
  BarChart2,
  Bot,
  ClipboardList,
  FileText,
  Key,
  KeyRound,
  LayoutDashboard,
  Link2,
  LogOut,
  MessageSquare,
  Moon,
  ShieldAlert,
  ShieldCheck,
  ShieldOff,
  Sun,
  Unplug,
  UserCheck,
  Users,
  Webhook,
  Wrench,
} from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { usePathname } from "next/navigation";
import { listApprovals } from "@/lib/api";
import { useAuth } from "@/lib/auth";

const nav = [
  { href: "/dashboard",  label: "Dashboard",   icon: BarChart2 },
  { href: "/chat",       label: "Ask AI",      icon: MessageSquare },
  { href: "/approvals",  label: "Approvals",   icon: ClipboardList },
  { href: "/documents",  label: "Documents",   icon: FileText },
  { href: "/agents",          label: "Agents",         icon: Bot },
  { href: "/agent-groups",    label: "Agent Teams",    icon: Users },
  { href: "/external-agents", label: "External Agents", icon: Link2 },
  { href: "/connectors",      label: "Connectors",      icon: Unplug },
  { href: "/tools",      label: "Bridge Tools", icon: Wrench },
  { href: "/mcp-tokens",          label: "MCP Tokens",    icon: Key },
  { href: "/identity-providers", label: "Identity",       icon: UserCheck },
  { href: "/authentication",     label: "Authentication", icon: KeyRound },
  { href: "/policies",        label: "Policies",       icon: ShieldAlert },
  { href: "/access-control", label: "Access Control", icon: ShieldOff },
  { href: "/audit",           label: "Audit Log",      icon: LayoutDashboard },
  { href: "/webhooks",        label: "Webhooks",       icon: Webhook },
];

const UPLOAD_ROLES = new Set(["admin", "it_admin", "hr_manager", "finance_controller", "procurement_manager"]);
const CONNECTOR_ROLES = new Set(["admin", "it_admin"]);
const POLICY_ROLES = new Set(["admin"]);

export function Sidebar() {
  const pathname = usePathname();
  const { token, userEmail, roles, logout } = useAuth();
  const canUpload = roles.some((r) => UPLOAD_ROLES.has(r));
  const canConnectors = roles.some((r) => CONNECTOR_ROLES.has(r));
  const canPolicies = roles.some((r) => POLICY_ROLES.has(r));
  const [pendingApprovals, setPendingApprovals] = useState(0);
  const [dark, setDark] = useState(() =>
    typeof window !== "undefined" && document.documentElement.classList.contains("dark")
  );

  function toggleDark() {
    const next = !dark;
    setDark(next);
    document.documentElement.classList.toggle("dark", next);
    try { localStorage.setItem("at_theme", next ? "dark" : "light"); } catch {}
  }

  useEffect(() => {
    if (!token) return;
    listApprovals(token, "pending")
      .then((tasks) => setPendingApprovals(tasks.length))
      .catch(() => {});
    const id = setInterval(() => {
      listApprovals(token, "pending")
        .then((tasks) => setPendingApprovals(tasks.length))
        .catch(() => {});
    }, 60_000);
    return () => clearInterval(id);
  }, [token]);

  const visibleNav = nav.filter(({ href }) => {
    if (href === "/documents") return canUpload;
    if (href === "/agents") return canConnectors;
    if (href === "/agent-groups") return canConnectors;
    if (href === "/external-agents") return canConnectors;
    if (href === "/connectors") return canConnectors;
    if (href === "/tools") return canConnectors;
    if (href === "/mcp-tokens") return canPolicies;
    if (href === "/identity-providers") return canPolicies;
    if (href === "/authentication") return canPolicies;
    if (href === "/policies") return canPolicies;
    if (href === "/access-control") return canPolicies;
    if (href === "/webhooks") return canPolicies;
    return true;
  });

  return (
    <aside className="flex h-screen w-56 flex-col bg-slate-900 text-slate-100 shrink-0">
      {/* Logo */}
      <div className="flex items-center gap-2 px-5 py-5 border-b border-slate-700">
        <ShieldCheck className="h-6 w-6 text-blue-400" />
        <span className="font-semibold text-white tracking-tight">AgentTrust</span>
      </div>

      {/* Navigation */}
      <nav className="flex-1 overflow-y-auto py-4 space-y-1 px-3">
        {visibleNav.map(({ href, label, icon: Icon }) => (
          <Link
            key={href}
            href={href}
            className={clsx(
              "flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors",
              pathname.startsWith(href)
                ? "bg-blue-600 text-white"
                : "text-slate-400 hover:bg-slate-800 hover:text-slate-100"
            )}
          >
            <Icon className="h-4 w-4 shrink-0" />
            <span className="flex-1">{label}</span>
            {href === "/approvals" && pendingApprovals > 0 && (
              <span className="ml-auto flex h-4 w-4 items-center justify-center rounded-full bg-red-500 text-[10px] font-bold text-white leading-none">
                {pendingApprovals > 9 ? "9+" : pendingApprovals}
              </span>
            )}
          </Link>
        ))}
      </nav>

      {/* User */}
      <div className="border-t border-slate-700 p-4">
        <div className="mb-3 truncate text-xs text-slate-400">{userEmail}</div>
        <div className="flex items-center gap-2">
          <button
            onClick={logout}
            className="flex flex-1 items-center gap-2 rounded-lg px-3 py-2 text-sm text-slate-400 hover:bg-slate-800 hover:text-slate-100 transition-colors"
          >
            <LogOut className="h-4 w-4" />
            Sign out
          </button>
          <button
            onClick={toggleDark}
            title={dark ? "Switch to light mode" : "Switch to dark mode"}
            className="rounded-lg p-2 text-slate-400 hover:bg-slate-800 hover:text-slate-100 transition-colors"
          >
            {dark ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
          </button>
        </div>
      </div>
    </aside>
  );
}
