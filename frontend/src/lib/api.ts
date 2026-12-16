import type { Agent, AgentGroup, AgentRun, ApprovalTask, AuditEvent, AuthAdapter, AuthProvider, CheckpointRecord, Document, ExternalAgent, GroupRun, IdentityProvider, McpToken, McpTokenCreated, QueryResponse } from "./types";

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
  if (res.status === 204) return undefined as T;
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
      enable_bridge: true,
    }),
  });
}

// ── Metrics ───────────────────────────────────────────────────────────────────

export interface DashboardMetrics {
  queries_today: number;
  denied_today: number;
  approval_required_today: number;
  avg_latency_ms: number;
  approvals_pending: number;
  indexed_documents: number;
  queries_by_hour: { hour: string; count: number }[];
  queries_by_day: { day: string; count: number }[];
  policy_breakdown: { allow: number; deny: number; require_approval: number };
  recent_events: { event_type: string; user_id: string | null; payload_summary: string; created_at: string }[];
}

export async function getMetrics(token: string): Promise<DashboardMetrics> {
  return request("/metrics", token);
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
  auth_config: Record<string, string>,
  spec_url?: string | null
) {
  return request("/connectors/discover", token, {
    method: "POST",
    body: JSON.stringify({ base_url, auth_type, auth_config, spec_url: spec_url ?? undefined }),
  });
}

export async function listConnectors(token: string) {
  return request<import("./types").Connector[]>("/connectors", token);
}

export async function getBridgeStatus(token: string) {
  return request<{ tool_count: number; tools: import("./types").BridgeTool[]; tenant_id: string }>("/bridge/status", token);
}

export async function forceBridgeReconnect(token: string): Promise<{ status: string; message: string }> {
  return request("/bridge-tunnel/reconnect", token, { method: "POST" });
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
  custom_prompt?: string;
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

export async function probeConnector(
  token: string,
  base_url: string,
  auth_type: string,
  auth_config: Record<string, unknown>,
) {
  return request("/connectors/probe", token, {
    method: "POST",
    body: JSON.stringify({ base_url, auth_type, auth_config }),
  });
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


// ── Agents ────────────────────────────────────────────────────────────────────

export async function listAgents(token: string): Promise<Agent[]> {
  return request("/agents", token);
}

export async function createAgent(token: string, body: {
  name: string; version?: string; owner: string; purpose: string;
  allowed_tools?: string[]; forbidden_actions?: string[]; required_approvals?: string[];
  data_scope?: string[]; risk_class?: string; max_tokens_per_call?: number;
}): Promise<Agent> {
  return request("/agents", token, { method: "POST", body: JSON.stringify(body) });
}

export async function updateAgent(token: string, id: string, body: Partial<{
  name: string; version: string; owner: string; purpose: string;
  allowed_tools: string[]; forbidden_actions: string[]; required_approvals: string[];
  data_scope: string[]; risk_class: string; max_tokens_per_call: number; is_active: boolean;
}>): Promise<Agent> {
  return request(`/agents/${id}`, token, { method: "PATCH", body: JSON.stringify(body) });
}

export async function deleteAgent(token: string, id: string): Promise<void> {
  await request(`/agents/${id}`, token, { method: "DELETE" });
}

export async function runAgent(token: string, id: string, body: {
  request: string; planned_action?: Record<string, unknown> | null;
}): Promise<AgentRun> {
  return request(`/agents/${id}/run`, token, { method: "POST", body: JSON.stringify(body) });
}

export async function listAgentRuns(token: string, agentId: string, limit = 20): Promise<{ runs: AgentRun[] }> {
  return request(`/agents/${agentId}/runs?limit=${limit}`, token);
}

// ── MCP Tokens ────────────────────────────────────────────────────────────────

export async function listMcpTokens(token: string): Promise<McpToken[]> {
  return request("/mcp-tokens", token);
}

export async function createMcpToken(token: string, body: {
  name: string; expires_at?: string | null; scopes?: string[];
}): Promise<McpTokenCreated> {
  return request("/mcp-tokens", token, { method: "POST", body: JSON.stringify(body) });
}

export async function revokeMcpToken(token: string, id: string): Promise<void> {
  await request(`/mcp-tokens/${id}`, token, { method: "DELETE" });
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

export async function exportAuditCsv(
  token: string,
  params?: { start?: string; end?: string; event_type?: string }
): Promise<Blob> {
  const qs = new URLSearchParams({ format: "csv", ...(params ?? {}) });
  const res = await fetch(`${BASE}/audit/export?${qs}`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!res.ok) throw new Error("Export failed");
  return res.blob();
}

// ── Webhooks ──────────────────────────────────────────────────────────────────

export interface WebhookConfig {
  id: string;
  name: string;
  provider: "generic" | "slack" | "teams" | "pagerduty";
  events: string[];
  is_active: boolean;
  url_preview: string;
  has_signing_secret: boolean;
  created_by: string | null;
  created_at: string | null;
}

export interface WebhookCreate {
  name: string;
  provider?: "generic" | "slack" | "teams" | "pagerduty";
  url: string;
  events: string[];
  signing_secret?: string;
}

export const listWebhooks = (token: string) =>
  request<WebhookConfig[]>("/webhooks", token);

export const createWebhook = (token: string, body: WebhookCreate) =>
  request<WebhookConfig>("/webhooks", token, { method: "POST", body: JSON.stringify(body) });

export const updateWebhook = (token: string, id: string, body: Partial<WebhookCreate> & { is_active?: boolean }) =>
  request<WebhookConfig>(`/webhooks/${id}`, token, { method: "PATCH", body: JSON.stringify(body) });

export const deleteWebhook = (token: string, id: string) =>
  request<void>(`/webhooks/${id}`, token, { method: "DELETE" });

export const testWebhook = (token: string, id: string) =>
  request<{ success: boolean; http_status?: number; error?: string }>(`/webhooks/${id}/test`, token, { method: "POST" });

export interface WebhookDeliveryLog {
  id: string;
  webhook_id: string;
  event_type: string;
  http_status: number | null;
  duration_ms: number | null;
  success: boolean;
  error_detail: string | null;
  payload_preview: string | null;
  created_at: string | null;
}

export const listWebhookDeliveries = (token: string, webhookId: string, limit = 50) =>
  request<WebhookDeliveryLog[]>(`/webhooks/${webhookId}/deliveries?limit=${limit}`, token);

export const listFailedDeliveries = (token: string, limit = 50) =>
  request<WebhookDeliveryLog[]>(`/webhooks/deliveries/failed?limit=${limit}`, token);

export interface PolicySimulateRequest {
  action: string;
  action_data?: Record<string, unknown>;
  user_roles?: string[];
  user_department?: string;
  user_region?: string;
}

export interface PolicySimulateResult {
  matched: boolean;
  decision: string;
  reason: string;
  approver_role: string | null;
}

export const simulatePolicy = (token: string, policyId: string, body: PolicySimulateRequest) =>
  request<PolicySimulateResult>(`/policies/${policyId}/simulate`, token, {
    method: "POST",
    body: JSON.stringify(body),
  });

// ── Universal Auth Providers ──────────────────────────────────────────────────

export const listAuthProviders = (token: string) =>
  request<{ providers: AuthProvider[] }>('/auth/providers', token);

export const createAuthProvider = (token: string, body: Partial<AuthProvider>) =>
  request<AuthProvider>('/auth/providers', token, { method: 'POST', body: JSON.stringify(body) });

export const updateAuthProvider = (token: string, id: string, body: Partial<AuthProvider>) =>
  request<AuthProvider>(`/auth/providers/${id}`, token, { method: 'PUT', body: JSON.stringify(body) });

export const deleteAuthProvider = (token: string, id: string) =>
  request<void>(`/auth/providers/${id}`, token, { method: 'DELETE' });

export const testAuthProvider = (token: string, id: string, email: string, password?: string) => {
  const qs = password ? `?email=${encodeURIComponent(email)}&password=${encodeURIComponent(password)}` : `?email=${encodeURIComponent(email)}`;
  return request<{ accepted?: boolean; reachable?: boolean; http_status?: number; response_preview?: unknown; error?: string }>(
    `/auth/providers/${id}/test${qs}`, token, { method: 'POST' }
  );
};

export const getProvidersForDomain = (domain: string) =>
  fetch(`/api/auth/providers/for-domain?domain=${encodeURIComponent(domain)}`)
    .then(r => r.json()) as Promise<{ providers: Array<{ id: string; name: string; provider_type: string }> }>;

export const startOAuth2 = (providerId: string) =>
  fetch(`/api/auth/providers/${providerId}/oauth2/start`)
    .then(r => r.json()) as Promise<{ redirect_url: string; provider: string }>;

// ── Auth Adapters ─────────────────────────────────────────────────────────────

export const listAuthAdapters = (token: string) =>
  request<{ adapters: AuthAdapter[] }>('/auth-adapters', token);

export const createAuthAdapter = (token: string, body: Partial<AuthAdapter>) =>
  request<AuthAdapter>('/auth-adapters', token, { method: 'POST', body: JSON.stringify(body) });

export const updateAuthAdapter = (token: string, id: string, body: Partial<AuthAdapter>) =>
  request<AuthAdapter>(`/auth-adapters/${id}`, token, { method: 'PUT', body: JSON.stringify(body) });

export const deleteAuthAdapter = (token: string, id: string) =>
  request<void>(`/auth-adapters/${id}`, token, { method: 'DELETE' });

export const testAuthAdapter = (token: string, id: string, email: string, password: string) =>
  request<{ accepted: boolean; http_status: number; response_preview: unknown; error?: string }>(
    `/auth-adapters/${id}/test?email=${encodeURIComponent(email)}&password=${encodeURIComponent(password)}`,
    token,
    { method: 'POST' }
  );

// ── Identity Providers ────────────────────────────────────────────────────────

export async function listIdentityProviders(token: string): Promise<{ providers: IdentityProvider[] }> {
  return request("/identity-providers", token);
}

export async function createIdentityProvider(token: string, body: Partial<IdentityProvider>): Promise<IdentityProvider> {
  return request("/identity-providers", token, { method: "POST", body: JSON.stringify(body) });
}

export async function updateIdentityProvider(token: string, id: string, body: Partial<IdentityProvider>): Promise<IdentityProvider> {
  return request(`/identity-providers/${id}`, token, { method: "PUT", body: JSON.stringify(body) });
}

export async function deleteIdentityProvider(token: string, id: string): Promise<void> {
  await request(`/identity-providers/${id}`, token, { method: "DELETE" });
}

export async function testIdentityProvider(
  token: string,
  id: string,
  email: string,
): Promise<{ email: string; provider: string; found: boolean; response_preview: unknown }> {
  return request(`/identity-providers/${id}/test?email=${encodeURIComponent(email)}`, token, { method: "POST" });
}

// ── External Agents ───────────────────────────────────────────────────────────

export async function listExternalAgents(token: string): Promise<ExternalAgent[]> {
  return request("/external-agents", token);
}

export async function createExternalAgent(token: string, body: Partial<ExternalAgent>): Promise<ExternalAgent & { callback_secret: string }> {
  return request("/external-agents", token, { method: "POST", body: JSON.stringify(body) });
}

export async function updateExternalAgent(token: string, id: string, body: Partial<ExternalAgent>): Promise<ExternalAgent> {
  return request(`/external-agents/${id}`, token, { method: "PATCH", body: JSON.stringify(body) });
}

export async function deleteExternalAgent(token: string, id: string): Promise<void> {
  await request(`/external-agents/${id}`, token, { method: "DELETE" });
}

export async function rotateAgentSecret(token: string, id: string): Promise<{ agent_id: string; callback_secret: string }> {
  return request(`/external-agents/${id}/rotate-secret`, token, { method: "POST" });
}

// ── Checkpoints ───────────────────────────────────────────────────────────────

export async function listCheckpoints(token: string, agentId?: string): Promise<CheckpointRecord[]> {
  const qs = agentId ? `?agent_id=${agentId}` : "";
  return request(`/checkpoint${qs}`, token);
}

export async function getCheckpoint(token: string, checkpointId: string): Promise<CheckpointRecord> {
  return request(`/checkpoint/${checkpointId}`, token);
}

// ── Agent Groups ──────────────────────────────────────────────────────────────

export async function listAgentGroups(token: string): Promise<AgentGroup[]> {
  return request("/agent-groups", token);
}

export async function createAgentGroup(token: string, body: { name: string; description?: string }): Promise<AgentGroup> {
  return request("/agent-groups", token, { method: "POST", body: JSON.stringify(body) });
}

export async function getAgentGroup(token: string, id: string): Promise<AgentGroup> {
  return request(`/agent-groups/${id}`, token);
}

export async function deleteAgentGroup(token: string, id: string): Promise<void> {
  await request(`/agent-groups/${id}`, token, { method: "DELETE" });
}

export async function addGroupMember(token: string, groupId: string, body: { agent_id: string; role: "coordinator" | "specialist" }): Promise<AgentGroup> {
  return request(`/agent-groups/${groupId}/members`, token, { method: "POST", body: JSON.stringify(body) });
}

export async function updateMemberRole(token: string, groupId: string, agentId: string, role: "coordinator" | "specialist"): Promise<void> {
  await request(`/agent-groups/${groupId}/members/${agentId}`, token, { method: "PATCH", body: JSON.stringify({ role }) });
}

export async function removeGroupMember(token: string, groupId: string, agentId: string): Promise<void> {
  await request(`/agent-groups/${groupId}/members/${agentId}`, token, { method: "DELETE" });
}

export async function runAgentGroup(token: string, groupId: string, task: string): Promise<GroupRun> {
  const stub = await request<{ id: string; status: string; group_id: string }>(
    `/agent-groups/${groupId}/run`, token, { method: "POST", body: JSON.stringify({ task }) }
  );
  // 202 Accepted — fetch the newly-created run record so the caller gets a full GroupRun
  return request<GroupRun>(`/agent-groups/${groupId}/runs/${stub.id}`, token);
}

export async function listGroupRuns(token: string, groupId: string, limit = 10): Promise<GroupRun[]> {
  return request(`/agent-groups/${groupId}/runs?limit=${limit}`, token);
}

export async function getGroupRun(token: string, groupId: string, runId: string): Promise<GroupRun> {
  return request(`/agent-groups/${groupId}/runs/${runId}`, token);
}
