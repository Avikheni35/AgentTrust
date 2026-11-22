import type { ApprovalTask, QueryResponse } from "./types";

export async function queryApi(
  token: string,
  apiUrl: string,
  question: string,
  options: { approvedTaskId?: string } = {}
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
