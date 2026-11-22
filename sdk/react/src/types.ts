export interface Citation {
  id: number;
  source_system: string;
  document_name: string;
  excerpt: string;
  similarity: number;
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
  tool_calls_made?: string[];
}

export interface QueryResponse {
  answer: string;
  citations: Citation[];
  unauthorized_sources_filtered: number;
  latency_ms: number;
  approval_required?: boolean;
  approval_task_id?: string | null;
  policy_name?: string | null;
  tool_calls_made?: string[];
}

export interface ApprovalTask {
  id: string;
  status: string;
  decision: string | null;
  proposed_action: Record<string, unknown>;
}
