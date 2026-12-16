export interface AuthProvider {
  id: string;
  name: string;
  provider_type: "credential_delegation" | "oidc";
  is_active: boolean;
  priority: number;
  domain_filter: string[];
  // credential_delegation
  login_url: string | null;
  username_field: string;
  password_field: string;
  extra_body: Record<string, unknown>;
  request_headers: Record<string, string>;
  success_http_codes: number[];
  // oidc
  issuer_url: string | null;
  client_id: string | null;
  client_secret: string | null;
  scopes: string[];
  extra_params: Record<string, string>;
  // claim mapping
  email_claim: string;
  roles_claim: string | null;
  department_claim: string | null;
  role_mapping: Record<string, string>;
  default_roles: string[];
  // computed
  callback_url: string | null;
  created_at: string | null;
}

export interface AuthAdapter {
  id: string;
  name: string;
  is_active: boolean;
  login_url: string;
  username_field: string;
  password_field: string;
  extra_body: Record<string, unknown>;
  request_headers: Record<string, string>;
  success_http_codes: number[];
  email_response_field: string;
  roles_response_field: string | null;
  department_response_field: string | null;
  default_roles: string[];
  created_at: string | null;
}

export interface IdentityProvider {
  id: string;
  name: string;
  is_active: boolean;
  check_url: string;
  http_method: string;
  request_headers: Record<string, string>;
  request_body: Record<string, unknown>;
  success_http_codes: number[];
  active_field: string | null;
  active_value: string | null;
  fail_open: boolean;
  created_at: string | null;
}

export interface Citation {
  id: number;
  source_system: string;
  document_name: string;
  excerpt: string;
  similarity: number;
}

export interface QueryResponse {
  answer: string;
  citations: Citation[];
  unauthorized_sources_filtered: number;
  latency_ms: number;
  approval_required?: boolean;
  approval_task_id?: string | null;
  policy_name?: string | null;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations?: Citation[];
  filtered?: number;
  latency_ms?: number;
  timestamp: Date;
  approval_required?: boolean;
  approval_task_id?: string;
  policy_name?: string;
  pending_question?: string;
}

export interface Agent {
  id: string;
  name: string;
  version: string;
  owner: string;
  purpose: string;
  allowed_tools: string[];
  forbidden_actions: string[];
  required_approvals: string[];
  data_scope: string[];
  risk_class: "low" | "medium" | "high";
  max_tokens_per_call: number;
  is_active: boolean;
  created_at: string;
}

export interface AgentRun {
  run_id?: string;
  id?: string;
  agent_id?: string;
  status: string;
  request?: string;
  answer: string | null;
  citations: Citation[];
  approval_task_id: string | null;
  created_at?: string;
  completed_at?: string;
}

export interface ApprovalTask {
  id: string;
  run_id: string | null;
  approver_role: string;
  proposed_action: Record<string, unknown>;
  evidence: unknown[];
  risk_class: string;
  status: string;
  decision: string | null;
  decided_by: string | null;
  comment: string | null;
  sla_deadline: string | null;
  created_at: string;
  decided_at: string | null;
}

export interface Document {
  id: string;
  name: string;
  source_system: string;
  file_type: string;
  sensitivity: string;
  department: string | null;
  chunk_count: number;
  indexed_at: string | null;
  created_at: string;
}

export interface ConnectorEndpointGroup {
  id: string;
  name: string;
  category: string;
  enabled: boolean;
  sensitivity: string;
  department: string | null;
  endpoints: Record<string, unknown>[];
  record_count: number;
}

export interface Connector {
  id: string;
  name: string;
  base_url: string;
  auth_type: string;
  auth_config?: Record<string, unknown>;
  status: string;
  sync_schedule: string;
  last_synced_at: string | null;
  created_at: string;
  group_count?: number;
  total_records?: number;
  endpoint_groups?: ConnectorEndpointGroup[];
}

export interface PolicyCondition {
  source: "action_data" | "user" | "time";
  field: string;
  operator: string;
  value: string | number | string[];
}

export interface PolicyRules {
  action: string;
  conditions: PolicyCondition[];
}

export interface Policy {
  id: string;
  name: string;
  description: string | null;
  rules: PolicyRules;
  decision: "allow" | "deny" | "require_approval";
  approver_role: string | null;
  priority: number;
  is_active: boolean;
  version: number;
  created_by: string | null;
  created_at: string;
}

export interface ConnectorSyncLog {
  id: string;
  started_at: string;
  finished_at: string | null;
  records_synced: number;
  status: string;
  error: string | null;
}

export interface DiscoveredGroup {
  name: string;
  category: string;
  endpoints: string[];
  suggested_name_field: string;
  suggested_content_fields: string[];
}

export interface BridgeTool {
  name: string;
  description: string;
  method: string;
  path: string;
  category: string;
  sensitivity: string;
  enabled: boolean;
  is_write: boolean;
  params?: { name: string; location: string; type: string; required: boolean; description: string }[];
}

export interface McpToken {
  id: string;
  name: string;
  token_prefix: string;
  created_by: string;
  expires_at: string | null;
  last_used_at: string | null;
  is_active: boolean;
  scopes: string[];
  created_at: string;
}

export interface McpTokenCreated extends McpToken {
  token: string;
}

export interface ExternalAgent {
  id: string;
  tenant_id: string;
  name: string;
  description: string | null;
  endpoint_url: string | null;
  callback_url: string | null;
  has_callback_secret: boolean;
  auth_type: string;
  risk_class: "low" | "medium" | "high";
  is_active: boolean;
  created_by: string | null;
  created_at: string | null;
  // only present on creation
  callback_secret?: string;
}

export interface CheckpointRecord {
  checkpoint_id: string;
  external_agent_id: string | null;
  action: string;
  decision: "allow" | "deny" | "pending";
  deny_reason?: string | null;
  task_id: string | null;
  user_email: string | null;
  created_at: string | null;
  decided_at: string | null;
}

// ── Agent Groups ──────────────────────────────────────────────────────────────

export interface AgentGroupMember {
  id: string;
  agent_id: string;
  agent_name: string | null;
  agent_purpose: string | null;
  agent_risk_class: "low" | "medium" | "high" | null;
  role: "coordinator" | "specialist";
  added_at: string | null;
}

export interface AgentGroup {
  id: string;
  name: string;
  description: string | null;
  is_active: boolean;
  created_by: string | null;
  created_at: string | null;
  members: AgentGroupMember[];
}

export interface AgentMessageRecord {
  id: string;
  from_agent_id: string | null;
  from_agent_name: string | null;
  to_agent_id: string | null;
  to_agent_name: string | null;
  message_type: "subtask_request" | "subtask_result" | "synthesis";
  content: string;
  sequence: number;
  created_at: string | null;
}

export interface GroupRun {
  id: string;
  group_id: string;
  task: string;
  status: "running" | "completed" | "failed";
  final_answer: string | null;
  subtask_runs: {
    agent_id: string;
    agent_name: string;
    run_id: string;
    task: string;
    status: string;
    answer: string;
    round?: number;
  }[];
  error: string | null;
  created_at: string | null;
  completed_at: string | null;
  messages?: AgentMessageRecord[];
}

export interface AuditEvent {
  id: string;
  run_id: string | null;
  user_id: string | null;
  agent_id: string | null;
  event_type: string;
  workflow: string | null;
  payload: Record<string, unknown>;
  latency_ms: number | null;
  event_hash: string;
  created_at: string;
}
