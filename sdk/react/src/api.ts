import type { ApprovalTask, QueryResponse } from "./types";

export async function loginApi(
  apiUrl: string,
  email: string,
  password: string
): Promise<{ access_token: string; email: string; roles: string[]; tenant_id: string }> {
  const base = apiUrl.replace(/\/$/, "");
  const res = await fetch(`${base}/api/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  if (!res.ok) {
    const err = (await res.json().catch(() => ({}))) as { detail?: string };
    throw new Error(err.detail ?? `HTTP ${res.status}`);
  }
  return res.json() as Promise<{ access_token: string; email: string; roles: string[]; tenant_id: string }>;
}

export async function queryApi(
  token: string,
  apiUrl: string,
  question: string,
  options: {
    approvedTaskId?: string;
    sourceSystems?: string[];
    departments?: string[];
    maxSources?: number;
  } = {}
): Promise<QueryResponse> {
  const base = apiUrl.replace(/\/$/, "");
  const res = await fetch(`${base}/api/query`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify({
      question,
      approved_task_id: options.approvedTaskId ?? null,
      source_systems: options.sourceSystems ?? null,
      departments: options.departments ?? null,
      max_sources: options.maxSources ?? 8,
    }),
  });
  if (!res.ok) {
    const err = (await res.json().catch(() => ({}))) as { detail?: string };
    throw new Error(err.detail ?? `HTTP ${res.status}`);
  }
  return res.json() as Promise<QueryResponse>;
}

export async function listMyRequestsApi(
  token: string,
  apiUrl: string
): Promise<ApprovalTask[]> {
  const base = apiUrl.replace(/\/$/, "");
  const res = await fetch(`${base}/api/approvals/mine`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!res.ok) return [];
  return res.json() as Promise<ApprovalTask[]>;
}
