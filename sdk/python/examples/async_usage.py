"""
Async usage example — suitable for FastAPI, asyncio pipelines, Airflow async operators.
"""
import asyncio
import os

from agenttrust import AsyncAgentTrust, ApprovalRequiredError

AT_URL = os.getenv("AT_URL", "http://localhost:3000")
AT_EMAIL = os.getenv("AT_EMAIL", "admin@agenttrust.io")
AT_PASSWORD = os.getenv("AT_PASSWORD", "Admin1234!")


async def main():
    async with AsyncAgentTrust(AT_URL, email=AT_EMAIL, password=AT_PASSWORD) as client:

        # Parallel queries
        questions = [
            "What is the overtime policy?",
            "What are the remote work guidelines?",
            "How do I report a security incident?",
        ]
        tasks = [client.query(q) for q in questions]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        for q, r in zip(questions, results):
            if isinstance(r, ApprovalRequiredError):
                print(f"[APPROVAL] {q[:40]} → task {r.task_id}")
            elif isinstance(r, Exception):
                print(f"[ERROR] {q[:40]} → {r}")
            else:
                print(f"[OK] {q[:40]} → {r.answer[:80]}…")


if __name__ == "__main__":
    asyncio.run(main())
