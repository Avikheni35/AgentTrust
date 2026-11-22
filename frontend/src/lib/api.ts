import type { ApprovalTask, AuditEvent, Document, QueryResponse } from "./types";

const BASE = "/api";

async function request<T>(
  path: string,
  token: string,
  options: RequestInit = {}
): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
      ...(options.headers ?? {}),
    },
  });

  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail ?? "Request failed");
  }
  return res.json();
}

// ── Query ─────────────────────────────────────────────────────────────────────

export async function query(
  token: string,
  question: string,
  opts?: { sourceSystems?: string[]; approvedTaskId?: string }
): Promise<QueryResponse> {
  return request("/query", token, {
    method: "POST",
    body: JSON.stringify({
      question,
      source_systems: opts?.sourceSystems,
      approved_task_id: opts?.approvedTaskId,
    }),
  });
}

// ── Documents ─────────────────────────────────────────────────────────────────

export async function listDocuments(token: string): Promise<Document[]> {
  return request("/documents", token);
}

export async function uploadDocument(
  token: string,
  file: File,
  meta: { sensitivity: string; department?: string; access_roles?: string }
): Promise<{ document_id: string; chunk_count: number }> {
  const form = new FormData();
  form.append("file", file);
  form.append("sensitivity", meta.sensitivity);
  if (meta.department) form.append("department", meta.department);
  if (meta.access_roles) form.append("access_roles", meta.access_roles);

  const res = await fetch(`${BASE}/documents/upload`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
    body: form,
  });
  if (!res.ok) throw new Error("Upload failed");
  return res.json();
}

export async function deleteDocument(token: string, id: string): Promise<void> {
  await request(`/documents/${id}`, token, { method: "DELETE" });
}

export async function updateSensitivity(token: string, id: string, sensitivity: string): Promise<void> {
  await request(`/documents/${id}/sensitivity`, token, {
    method: "PATCH",
    body: JSON.stringify({ sensitivity }),
  });
}

// ── Approvals ─────────────────────────────────────────────────────────────────

export async function listApprovals(token: string, status?: string): Promise<ApprovalTask[]> {
  const qs = status ? `?task_status=${status}` : "";
  return request(`/approvals${qs}`, token);
}

export async function listMyRequests(token: string): Promise<ApprovalTask[]> {
  return request("/approvals/mine", token);
}

export async function decide(
  token: string,
  approvalId: string,
  decision: "approved" | "rejected" | "escalated",
  comment?: string
): Promise<void> {
  await request(`/approvals/${approvalId}/decide`, token, {
    method: "POST",
    body: JSON.stringify({ decision, comment }),
  });
}

// ── Connectors ────────────────────────────────────────────────────────────────

export async function discoverConnector(
  token: string,
  base_url: string,
  auth_type: string,
  auth_config: Record<string, string>
) {
  return request("/connectors/discover", token, {
    method: "POST",
    body: JSON.stringify({ base_url, auth_type, auth_config }),
  });
}

export async function listConnectors(token: string) {
  return request<import("./types").Connector[]>("/connectors", token);
}

export async function createConnector(token: string, body: {
  name: string;
  base_url: string;
  auth_type: string;
  auth_config: Record<string, string>;
  spec_url?: string;
  sync_schedule?: string;
  endpoint_groups: {
    name: string; category: string; enabled: boolean;
    sensitivity: string; department?: string;
    endpoints: { path: string; name_field: string; content_fields: string[] }[];
  }[];
}) {
  return request("/connectors", token, { method: "POST", body: JSON.stringify(body) });
}

export async function getConnector(token: string, id: string) {
  return request<import("./types").Connector>(`/connectors/${id}`, token);
}

export async function updateConnector(token: string, id: string, body: {
  name?: string;
  base_url?: string;
  auth_type?: string;
  auth_config?: Record<string, unknown>;
  sync_schedule?: string;
  endpoint_groups?: {
    name: string; category: string; enabled: boolean;
    sensitivity: string; department?: string;
    endpoints: { path: string; name_field: string; content_fields: string[] }[];
  }[];
}) {
  return request(`/connectors/${id}`, token, { method: "PATCH", body: JSON.stringify(body) });
}

export async function triggerSync(token: string, id: string) {
  return request(`/connectors/${id}/sync`, token, { method: "POST" });
}

export async function getConnectorLogs(token: string, id: string) {
  return request<import("./types").ConnectorSyncLog[]>(`/connectors/${id}/logs`, token);
}

export async function deleteConnector(token: string, id: string) {
  await request(`/connectors/${id}`, token, { method: "DELETE" });
}

// ── Policies ──────────────────────────────────────────────────────────────────

export async function listPolicies(token: string): Promise<import("./types").Policy[]> {
  return request("/policies", token);
}

export async function createPolicy(token: string, body: {
  name: string;
  description?: string;
  rules: { action: string; conditions: { source: string; field: string; operator: string; value: unknown }[] };
  decision: string;
  approver_role?: string;
  priority: number;
}): Promise<import("./types").Policy> {
  return request("/policies", token, { method: "POST", body: JSON.stringify(body) });
}

export async function updatePolicy(token: string, id: string, body: {
  name?: string;
  description?: string;
  rules?: { action: string; conditions: { source: string; field: string; operator: string; value: unknown }[] };
  decision?: string;
  approver_role?: string | null;
  priority?: number;
  is_active?: boolean;
}): Promise<import("./types").Policy> {
  return request(`/policies/${id}`, token, { method: "PATCH", body: JSON.stringify(body) });
}

export async function deletePolicy(token: string, id: string): Promise<void> {
  await request(`/policies/${id}`, token, { method: "DELETE" });
}

// ── Policy Bundle (Access Control) ───────────────────────────────────────────

export interface PolicyBundle {
  version: number;
  role_access: Record<string, string>;
  approval_roles: Record<string, string>;
  rules: { role: string; tool: string; sensitivity: string; decision: string }[];
  default_decision: string;
}

export async function getPolicyBundle(token: string): Promise<PolicyBundle> {
  return request("/policy-bundle", token);
}

export async function getRoleMatrix(token: string): Promise<{
  role_access: Record<string, string>;
  approval_roles: Record<string, string>;
  sensitivity_levels: string[];
}> {
  return request("/policy-bundle/roles", token);
}

export async function setRoleAccess(token: string, role: string, max_sensitivity: string): Promise<PolicyBundle> {
  return request("/policy-bundle/role-access", token, {
    method: "POST",
    body: JSON.stringify({ role, max_sensitivity }),
  });
}

export async function updatePolicyBundle(token: string, body: {
  role_access?: Record<string, string>;
  rules?: { role: string; tool: string; sensitivity: string; decision: string }[];
  approval_roles?: Record<string, string>;
  default_decision?: string;
}): Promise<PolicyBundle> {
  return request("/policy-bundle", token, { method: "PUT", body: JSON.stringify(body) });
}

export async function getBridgeStatus(token: string) {
  return request<{ registered: boolean; total_tools: number; enabled_tools: number; api_title: string }>("/bridges", token);
}

// ── Audit ─────────────────────────────────────────────────────────────────────

export async function listAuditEvents(
  token: string,
  params?: { event_type?: string; limit?: number; offset?: number }
): Promise<AuditEvent[]> {
  const qs = new URLSearchParams();
  if (params?.event_type) qs.set("event_type", params.event_type);
  if (params?.limit)      qs.set("limit", String(params.limit));
  if (params?.offset)     qs.set("offset", String(params.offset));
  return request(`/audit/receipts?${qs}`, token);
}

export async function verifyAuditChain(token: string) {
  return request<{ chain_valid: boolean }>("/audit/verify", token);
}
