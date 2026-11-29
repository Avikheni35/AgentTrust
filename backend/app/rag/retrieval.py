from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import UserContext
from app.config import settings

SENSITIVITY_RANK = {"public": 0, "internal": 1, "confidential": 2, "restricted": 3}


@dataclass
class RetrievedChunk:
    chunk_id: str
    document_id: str
    document_name: str
    source_system: str
    content: str
    similarity: float
    sensitivity: str


async def retrieve(
    db: AsyncSession,
    query: str,
    user: UserContext,
    top_k: int = None,
    source_systems: list[str] | None = None,
    departments: list[str] | None = None,
) -> tuple[list[RetrievedChunk], int]:
    """
    Retrieves relevant chunks from the bridge's local RAG store.
    Returns (permitted_chunks, filtered_count).
    filtered_count is always 0 — the bridge pre-filters by access control.
    """
    from app.api.bridge_tunnel import has_tunnel, rag_query_via_tunnel

    top_k = top_k or settings.max_retrieval_chunks

    if not has_tunnel(user.tenant_id):
        return [], 0

    user_context = {
        "roles": user.roles,
        "region": user.region,
        "sensitivity_max": "restricted",
    }

    raw_chunks = await rag_query_via_tunnel(
        tenant_id=user.tenant_id,
        question=query,
        user_context=user_context,
        top_k=top_k,
        source_systems=source_systems,
        departments=departments,
    )

    chunks = [
        RetrievedChunk(
            chunk_id=c.get("chunk_id", ""),
            document_id=c.get("document_id", ""),
            document_name=c.get("document_name", ""),
            source_system=c.get("source_system", ""),
            content=c.get("content", ""),
            similarity=float(c.get("similarity", 0.0)),
            sensitivity=c.get("sensitivity", "internal"),
        )
        for c in raw_chunks
        if float(c.get("similarity", 0.0)) >= 0.4
    ]

    return chunks, 0
