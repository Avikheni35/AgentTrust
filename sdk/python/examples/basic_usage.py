"""
Basic usage examples for the AgentTrust Python SDK.
Run after `pip install -e sdk/python` or `pip install agenttrust`.
"""
import os
from agenttrust import AgentTrust, ApprovalRequiredError, PolicyDeniedError

AT_URL = os.getenv("AT_URL", "http://localhost:3000")
AT_EMAIL = os.getenv("AT_EMAIL", "admin@agenttrust.io")
AT_PASSWORD = os.getenv("AT_PASSWORD", "Admin1234!")


def main():
    with AgentTrust(AT_URL, email=AT_EMAIL, password=AT_PASSWORD) as client:

        # ── Query ──────────────────────────────────────────────────────────
        print("--- Query ---")
        try:
            result = client.query("What is the data protection policy?")
            print(f"Answer: {result.answer[:200]}")
            print(f"Latency: {result.latency_ms}ms, Sources: {len(result.citations)}")
            for c in result.citations:
                print(f"  [{c.id}] {c.document_name} ({c.similarity:.0%})")
        except ApprovalRequiredError as e:
            print(f"Approval required (task {e.task_id}): {e}")
        except PolicyDeniedError as e:
            print(f"Blocked by policy '{e.policy_name}': {e}")

        # ── Documents ──────────────────────────────────────────────────────
        print("\n--- Documents ---")
        docs = client.list_documents(limit=5)
        for d in docs:
            print(f"  {d.id[:8]}… {d.name} [{d.sensitivity}] {d.chunk_count} chunks")

        # ── Approvals ──────────────────────────────────────────────────────
        print("\n--- My approval requests ---")
        for task in client.my_approvals():
            q = task.proposed_action.get("question", "?")
            print(f"  {task.id[:8]}… {task.status} — {q[:60]}")

        # ── Audit log ──────────────────────────────────────────────────────
        print("\n--- Audit log (last 5) ---")
        events = client.get_audit_log(limit=5)
        for ev in events:
            print(f"  {ev.created_at[:19]}  {ev.event_type}")


if __name__ == "__main__":
    main()
