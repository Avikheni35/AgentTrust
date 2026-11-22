import Keycloak from "keycloak-js";
import React, { useCallback, useEffect, useRef, useState } from "react";
import type { ApprovalTask, ChatMessage, Citation } from "./types";
import { listMyRequestsApi, queryApi } from "./api";

function injectStyles() {
  if (typeof document === "undefined") return;
  if (document.getElementById("_at_styles")) return;
  const s = document.createElement("style");
  s.id = "_at_styles";
  s.textContent = [
    ".at-btn{cursor:pointer;border:none;outline:none;font-family:inherit}",
    ".at-btn:hover{opacity:0.82}",
    ".at-btn:disabled{opacity:0.4;cursor:not-allowed}",
    ".at-input:focus{border-color:#3b82f6!important;box-shadow:0 0 0 2px rgba(59,130,246,0.2)!important;outline:none!important}",
    ".at-ex:hover{border-color:#93c5fd!important;background:#eff6ff!important;cursor:pointer}",
    ".at-scroll{scrollbar-width:thin;scrollbar-color:#d1d5db transparent}",
    ".at-spin{animation:at-rotate 0.9s linear infinite}",
    "@keyframes at-rotate{to{transform:rotate(360deg)}}",
  ].join("");
  document.head.appendChild(s);
}

export interface AgentTrustChatProps {
  /** Base URL of AgentTrust instance, e.g. "http://localhost:3000" */
  apiUrl: string;
  /** Keycloak server URL, e.g. "http://localhost:8080" */
  keycloakUrl: string;
  /** Keycloak realm (default: "agenttrust") */
  realm?: string;
  /** Keycloak client ID (default: "agenttrust-frontend") */
  clientId?: string;
  /** Chat panel title */
  title?: string;
  /** Input placeholder */
  placeholder?: string;
  /** Panel height (default: "600px") */
  height?: string;
  /** Additional className on root element */
  className?: string;
  /** Additional inline styles on root element */
  style?: React.CSSProperties;
  /** Restrict queries to specific connector source systems, e.g. ["erp_sales", "crm"] */
  sourceSystems?: string[];
  /** Restrict queries to specific departments, e.g. ["finance", "sales"] */
  departments?: string[];
  /** Max number of RAG chunks to retrieve per query (default: 8) */
  maxSources?: number;
  /** Custom example questions shown on the empty state */
  exampleQuestions?: string[];
}

const uid = () =>
  typeof crypto !== "undefined" && crypto.randomUUID
    ? crypto.randomUUID()
    : Math.random().toString(36).slice(2);

export function AgentTrustChat({
  apiUrl,
  keycloakUrl,
  realm = "agenttrust",
  clientId = "agenttrust-frontend",
  title = "AI Assistant",
  placeholder = "Ask a question across your systems…",
  height = "600px",
  className = "",
  style,
  sourceSystems,
  departments,
  maxSources,
  exampleQuestions,
}: AgentTrustChatProps) {
  useEffect(() => { injectStyles(); }, []);

  // ── auth ──────────────────────────────────────────────────────────────────
  const [token, setToken] = useState<string | null>(null);
  const [userEmail, setUserEmail] = useState<string | null>(null);
  const [authReady, setAuthReady] = useState(false);
  const [authError, setAuthError] = useState<string | null>(null);
  const kcRef = useRef<Keycloak | null>(null);
  const initDone = useRef(false);

  // Capture config in refs so the one-time effect can read them without lint deps
  const apiUrlRef = useRef(apiUrl);
  const keycloakUrlRef = useRef(keycloakUrl);
  const realmRef = useRef(realm);
  const clientIdRef = useRef(clientId);
  const sourceSystemsRef = useRef(sourceSystems);
  const departmentsRef = useRef(departments);
  const maxSourcesRef = useRef(maxSources);

  useEffect(() => {
    if (initDone.current) return;
    initDone.current = true;

    const kc = new Keycloak({
      url: keycloakUrlRef.current,
      realm: realmRef.current,
      clientId: clientIdRef.current,
    });
    kcRef.current = kc;

    kc.init({ onLoad: "check-sso", checkLoginIframe: false, silentCheckSsoFallback: false })
      .then((auth) => {
        if (auth && kc.token) {
          setToken(kc.token);
          setUserEmail(kc.tokenParsed?.email ?? null);
        } else {
          kc.login();
        }
        setAuthReady(true);
      })
      .catch(() => {
        setAuthError("Could not connect to authentication server.");
        setAuthReady(true);
      });

    const timer = setInterval(async () => {
      try {
        const refreshed = await kc.updateToken(60);
        if (refreshed && kc.token) setToken(kc.token);
      } catch {
        // token refresh failed — kc will redirect to login
      }
    }, 30_000);

    return () => clearInterval(timer);
  }, []); // intentionally empty — Keycloak config must not change after mount

  // ── chat state ────────────────────────────────────────────────────────────
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [activeCitations, setActiveCitations] = useState<Citation[] | null>(null);
  const [pendingApprovals, setPendingApprovals] = useState<ApprovalTask[]>([]);
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  useEffect(() => {
    if (!token) return;
    listMyRequestsApi(token, apiUrlRef.current)
      .then((tasks) => setPendingApprovals(tasks.filter((t) => t.decision === "approve")))
      .catch(() => {});
  }, [token]);

  const submitQuestion = useCallback(
    async (question: string, approvedTaskId?: string) => {
      if (!question || loading || !token) return;
      setActiveCitations(null);
      setMessages((prev) => [
        ...prev,
        { id: uid(), role: "user", content: question, timestamp: new Date() },
      ]);
      setLoading(true);
      try {
        const res = await queryApi(token, apiUrlRef.current, question, {
          approvedTaskId,
          sourceSystems: sourceSystemsRef.current,
          departments: departmentsRef.current,
          maxSources: maxSourcesRef.current,
        });
        setMessages((prev) => [
          ...prev,
          {
            id: uid(),
            role: "assistant",
            content: res.answer,
            citations: res.citations,
            filtered: res.unauthorized_sources_filtered,
            latency_ms: res.latency_ms,
            timestamp: new Date(),
            approval_required: res.approval_required,
            approval_task_id: res.approval_task_id ?? undefined,
            policy_name: res.policy_name ?? undefined,
            pending_question: res.approval_required ? question : undefined,
            tool_calls_made: res.tool_calls_made?.length ? res.tool_calls_made : undefined,
          },
        ]);
        if (res.citations.length > 0) setActiveCitations(res.citations);
      } catch (err: unknown) {
        setMessages((prev) => [
          ...prev,
          {
            id: uid(),
            role: "assistant",
            content: `Error: ${err instanceof Error ? err.message : "Unknown error"}`,
            timestamp: new Date(),
          },
        ]);
      } finally {
        setLoading(false);
      }
    },
    [loading, token]
  );

  // ── render ────────────────────────────────────────────────────────────────
  const rootStyle: React.CSSProperties = {
    display: "flex",
    flexDirection: "row",
    height,
    fontFamily: "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif",
    fontSize: 14,
    border: "1px solid #e5e7eb",
    borderRadius: 12,
    overflow: "hidden",
    background: "#ffffff",
    color: "#111827",
    boxSizing: "border-box",
    ...style,
  };

  const spinDot: React.CSSProperties = {
    display: "inline-block",
    borderRadius: "50%",
    border: "3px solid #3b82f6",
    borderTopColor: "transparent",
  };

  if (!authReady) {
    return (
      <div
        className={className}
        style={{ ...rootStyle, flexDirection: "column", alignItems: "center", justifyContent: "center", background: "#0f172a" }}
      >
        <div className="at-spin" style={{ ...spinDot, width: 36, height: 36 }} />
        <p style={{ color: "#94a3b8", marginTop: 12, fontSize: 13 }}>Connecting to AgentTrust…</p>
      </div>
    );
  }

  if (authError) {
    return (
      <div
        className={className}
        style={{ ...rootStyle, flexDirection: "column", alignItems: "center", justifyContent: "center", padding: 24 }}
      >
        <p style={{ color: "#ef4444", textAlign: "center", maxWidth: 300 }}>{authError}</p>
      </div>
    );
  }

  if (!token) return null; // redirecting to Keycloak login

  return (
    <div className={className} style={rootStyle}>
      {/* Chat column */}
      <div style={{ display: "flex", flexDirection: "column", flex: 1, minWidth: 0 }}>
        {/* Header */}
        <div style={{ borderBottom: "1px solid #e5e7eb", padding: "12px 20px", display: "flex", alignItems: "center", justifyContent: "space-between", flexShrink: 0 }}>
          <div>
            <div style={{ fontWeight: 600, fontSize: 15 }}>{title}</div>
            {userEmail && <div style={{ fontSize: 12, color: "#6b7280", marginTop: 2 }}>{userEmail}</div>}
          </div>
          <div style={{ display: "flex", gap: 6 }}>
            {messages.length > 0 && (
              <button
                className="at-btn"
                onClick={() => { setMessages([]); setActiveCitations(null); }}
                style={{ fontSize: 12, color: "#9ca3af", background: "none", padding: "2px 8px", borderRadius: 4 }}
              >
                Clear
              </button>
            )}
            <button
              className="at-btn"
              onClick={() => kcRef.current?.logout()}
              style={{ fontSize: 12, color: "#9ca3af", background: "none", padding: "2px 8px", borderRadius: 4 }}
            >
              Sign out
            </button>
          </div>
        </div>

        {/* Approved tasks banner */}
        {pendingApprovals.length > 0 && (
          <div style={{ background: "#f0fdf4", borderBottom: "1px solid #bbf7d0", padding: "10px 20px" }}>
            <div style={{ fontSize: 11, fontWeight: 700, color: "#166534", textTransform: "uppercase", letterSpacing: "0.05em", marginBottom: 6 }}>
              Approved — ready to retry
            </div>
            {pendingApprovals.map((task) => (
              <div key={task.id} style={{ display: "flex", alignItems: "center", gap: 8, marginTop: 4 }}>
                <span style={{ flex: 1, fontSize: 13, color: "#166534", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                  {String(task.proposed_action?.question ?? "Query")}
                </span>
                <button
                  className="at-btn"
                  onClick={() => {
                    setPendingApprovals((p) => p.filter((t) => t.id !== task.id));
                    void submitQuestion(String(task.proposed_action?.question ?? ""), task.id);
                  }}
                  style={{ background: "#16a34a", color: "#fff", fontSize: 12, padding: "3px 10px", borderRadius: 6 }}
                >
                  Retry
                </button>
                <button
                  className="at-btn"
                  onClick={() => setPendingApprovals((p) => p.filter((t) => t.id !== task.id))}
                  style={{ background: "none", color: "#166534", fontSize: 18, lineHeight: "1", padding: "0 4px" }}
                >
                  ×
                </button>
              </div>
            ))}
          </div>
        )}

        {/* Messages */}
        <div
          className="at-scroll"
          style={{ flex: 1, overflowY: "auto", padding: "16px 20px", display: "flex", flexDirection: "column", gap: 12 }}
        >
          {messages.length === 0 && <EmptyState onExampleClick={(q) => setInput(q)} exampleQuestions={exampleQuestions} />}
          {messages.map((msg) => (
            <MessageBubble
              key={msg.id}
              message={msg}
              onCitationClick={() => msg.citations && setActiveCitations(msg.citations)}
              onRetry={() => {
                if (msg.pending_question && msg.approval_task_id) {
                  void submitQuestion(msg.pending_question, msg.approval_task_id);
                }
              }}
            />
          ))}
          {loading && (
            <div style={{ display: "flex", alignItems: "center", gap: 8, color: "#6b7280", fontSize: 13, padding: "4px 0" }}>
              <div className="at-spin" style={{ ...spinDot, width: 14, height: 14, border: "2px solid #3b82f6", borderTopColor: "transparent" }} />
              Searching authorized sources…
            </div>
          )}
          <div ref={bottomRef} />
        </div>

        {/* Input */}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            const q = input.trim();
            if (q) { setInput(""); void submitQuestion(q); }
          }}
          style={{ borderTop: "1px solid #e5e7eb", padding: "12px 20px", display: "flex", gap: 10, flexShrink: 0 }}
        >
          <input
            className="at-input"
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder={placeholder}
            disabled={loading}
            style={{
              flex: 1,
              border: "1px solid #d1d5db",
              borderRadius: 8,
              padding: "8px 14px",
              fontSize: 14,
              background: "#fff",
              opacity: loading ? 0.5 : 1,
              boxSizing: "border-box",
              transition: "border-color 0.15s, box-shadow 0.15s",
            }}
          />
          <button
            type="submit"
            className="at-btn"
            disabled={loading || !input.trim()}
            style={{ background: "#2563eb", color: "#fff", borderRadius: 8, padding: "8px 18px", fontSize: 13, fontWeight: 500 }}
          >
            Send
          </button>
        </form>
      </div>

      {/* Citations panel */}
      {activeCitations && (
        <CitationsPanel citations={activeCitations} onClose={() => setActiveCitations(null)} />
      )}
    </div>
  );
}

// ── Sub-components ─────────────────────────────────────────────────────────

function EmptyState({ onExampleClick, exampleQuestions }: { onExampleClick: (q: string) => void; exampleQuestions?: string[] }) {
  const examples = exampleQuestions ?? [
    "What is the data protection policy?",
    "Can I install software on my work laptop?",
    "What are the remote work security rules?",
    "How do I report a security incident?",
  ];
  return (
    <div style={{ display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", padding: "40px 20px", textAlign: "center", flex: 1 }}>
      <div style={{ width: 48, height: 48, borderRadius: "50%", background: "#eff6ff", display: "flex", alignItems: "center", justifyContent: "center", marginBottom: 12 }}>
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#3b82f6" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M2 3h6a4 4 0 0 1 4 4v14a3 3 0 0 0-3-3H2z" />
          <path d="M22 3h-6a4 4 0 0 0-4 4v14a3 3 0 0 1 3-3h7z" />
        </svg>
      </div>
      <div style={{ fontWeight: 600, fontSize: 16, marginBottom: 6 }}>Ask anything</div>
      <p style={{ fontSize: 13, color: "#6b7280", maxWidth: 280, lineHeight: 1.5, marginBottom: 20 }}>
        Answers come only from data you&apos;re authorized to see, with citations.
      </p>
      <div style={{ display: "flex", flexDirection: "column", gap: 8, width: "100%", maxWidth: 380 }}>
        {examples.map((ex) => (
          <button
            key={ex}
            className="at-btn at-ex"
            onClick={() => onExampleClick(ex)}
            style={{
              border: "1px solid #e5e7eb",
              borderRadius: 8,
              padding: "9px 16px",
              textAlign: "left",
              fontSize: 13,
              color: "#374151",
              background: "#fff",
              transition: "border-color 0.15s, background 0.15s",
            }}
          >
            {ex}
          </button>
        ))}
      </div>
    </div>
  );
}

function MessageBubble({
  message,
  onCitationClick,
  onRetry,
}: {
  message: ChatMessage;
  onCitationClick: () => void;
  onRetry: () => void;
}) {
  if (message.role === "user") {
    return (
      <div style={{ display: "flex", justifyContent: "flex-end" }}>
        <div style={{ maxWidth: "75%", background: "#2563eb", color: "#fff", borderRadius: "16px 16px 4px 16px", padding: "10px 16px", fontSize: 14, lineHeight: 1.5 }}>
          {message.content}
        </div>
      </div>
    );
  }

  const isPending = !!message.approval_required;

  return (
    <div style={{ display: "flex", gap: 10 }}>
      <div
        style={{
          width: 28, height: 28, borderRadius: "50%",
          background: isPending ? "#f59e0b" : "#1e293b",
          display: "flex", alignItems: "center", justifyContent: "center",
          flexShrink: 0, marginTop: 2,
        }}
      >
        {isPending ? (
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <circle cx="12" cy="12" r="10" /><polyline points="12 6 12 12 16 14" />
          </svg>
        ) : (
          <span style={{ fontSize: 11, fontWeight: 700, color: "#fff" }}>AI</span>
        )}
      </div>
      <div style={{ flex: 1, minWidth: 0 }}>
        <div style={{
          border: `1px solid ${isPending ? "#fcd34d" : "#e5e7eb"}`,
          background: isPending ? "#fffbeb" : "#f9fafb",
          borderRadius: "4px 16px 16px 16px",
          padding: "10px 16px",
          fontSize: 14,
          lineHeight: 1.6,
          color: isPending ? "#78350f" : "#1f2937",
          whiteSpace: "pre-wrap",
        }}>
          {message.content}
          {isPending && message.approval_task_id && (
            <div style={{ marginTop: 10, paddingTop: 10, borderTop: "1px solid #fcd34d" }}>
              <p style={{ fontSize: 12, color: "#92400e", marginBottom: 8 }}>
                Once approved in the Approvals tab, click to get the answer:
              </p>
              <button
                className="at-btn"
                onClick={onRetry}
                style={{ background: "#d97706", color: "#fff", fontSize: 12, padding: "5px 12px", borderRadius: 6, display: "inline-flex", alignItems: "center", gap: 5 }}
              >
                ↻ Retry after approval
              </button>
            </div>
          )}
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 12, padding: "4px 4px 0", flexWrap: "wrap" }}>
          {message.citations && message.citations.length > 0 && (
            <button
              className="at-btn"
              onClick={onCitationClick}
              style={{ fontSize: 11, color: "#2563eb", background: "none", display: "flex", alignItems: "center", gap: 4, padding: 0 }}
            >
              <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                <path d="M2 3h6a4 4 0 0 1 4 4v14a3 3 0 0 0-3-3H2z" /><path d="M22 3h-6a4 4 0 0 0-4 4v14a3 3 0 0 1 3-3h7z" />
              </svg>
              {message.citations.length} source{message.citations.length > 1 ? "s" : ""}
            </button>
          )}
          {!!message.filtered && message.filtered > 0 && (
            <span style={{ fontSize: 11, color: "#d97706", display: "flex", alignItems: "center", gap: 3 }}>
              <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
              </svg>
              {message.filtered} restricted
            </span>
          )}
          {isPending && message.policy_name && (
            <span style={{ fontSize: 11, color: "#d97706" }}>{message.policy_name}</span>
          )}
          {!!message.tool_calls_made?.length && (
            <span style={{ fontSize: 11, color: "#7c3aed", background: "#f5f3ff", borderRadius: 4, padding: "1px 6px" }}>
              ⚡ {message.tool_calls_made.join(", ")}
            </span>
          )}
          {!!message.latency_ms && (
            <span style={{ fontSize: 11, color: "#9ca3af" }}>{message.latency_ms}ms</span>
          )}
        </div>
      </div>
    </div>
  );
}

function CitationsPanel({ citations, onClose }: { citations: Citation[]; onClose: () => void }) {
  return (
    <div style={{ width: 280, flexShrink: 0, borderLeft: "1px solid #e5e7eb", display: "flex", flexDirection: "column", background: "#fff" }}>
      <div style={{ padding: "12px 16px", borderBottom: "1px solid #e5e7eb", display: "flex", alignItems: "center", justifyContent: "space-between" }}>
        <span style={{ fontWeight: 600, fontSize: 13 }}>Sources</span>
        <button className="at-btn" onClick={onClose} style={{ background: "none", color: "#9ca3af", fontSize: 20, lineHeight: "1", padding: "0 2px" }}>×</button>
      </div>
      <div className="at-scroll" style={{ flex: 1, overflowY: "auto" }}>
        {citations.map((c) => (
          <div key={c.id} style={{ padding: "12px 16px", borderBottom: "1px solid #f3f4f6" }}>
            <div style={{ display: "flex", justifyContent: "space-between", gap: 8, marginBottom: 4 }}>
              <span style={{ fontSize: 12, fontWeight: 500, color: "#111827", lineHeight: 1.3 }}>{c.document_name}</span>
              <span style={{ background: "#f3f4f6", borderRadius: 4, padding: "1px 5px", fontSize: 11, color: "#6b7280", flexShrink: 0 }}>[{c.id}]</span>
            </div>
            <div style={{ fontSize: 11, color: "#2563eb", marginBottom: 6 }}>{c.source_system}</div>
            <p style={{ fontSize: 11, color: "#6b7280", lineHeight: 1.5, margin: 0, overflow: "hidden", maxHeight: "5.4em" }}>
              {c.excerpt}
            </p>
            <div style={{ fontSize: 11, color: "#9ca3af", marginTop: 4 }}>
              Relevance: {Math.round(c.similarity * 100)}%
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
