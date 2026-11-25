"""
AgentTrust Python SDK

Synchronous:
    from agenttrust import AgentTrust

    with AgentTrust("http://localhost:3000", email="user@acme.com", password="pass") as client:
        result = client.query("What is the overtime policy?")
        print(result.answer)

Asynchronous:
    from agenttrust import AsyncAgentTrust

    async with AsyncAgentTrust("http://localhost:3000", email="user@acme.com", password="pass") as client:
        result = await client.query("What is the overtime policy?")
        print(result.answer)

Pre-authenticated (token from env / secret manager):
    import os
    from agenttrust import AgentTrust

    client = AgentTrust("http://localhost:3000", token=os.environ["AT_TOKEN"])
    result = client.query("Show me Q4 invoices over €10,000")
"""
from .async_client import AsyncAgentTrust
from .client import AgentTrust
from .exceptions import (
    AgentTrustError,
    ApprovalRequiredError,
    AuthError,
    NotFoundError,
    PolicyDeniedError,
    ServerError,
)
from .models import ApprovalTask, AuditEvent, Citation, Document, QueryResult

__version__ = "0.1.0"
__all__ = [
    "AgentTrust",
    "AsyncAgentTrust",
    "QueryResult",
    "Citation",
    "Document",
    "ApprovalTask",
    "AuditEvent",
    "AgentTrustError",
    "AuthError",
    "PolicyDeniedError",
    "ApprovalRequiredError",
    "NotFoundError",
    "ServerError",
]
