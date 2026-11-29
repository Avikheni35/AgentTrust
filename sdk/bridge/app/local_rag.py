"""
Local RAG using chromadb + fastembed.
Data never leaves the bridge container.
"""
import hashlib
import json
import uuid
from pathlib import Path
from typing import Any

_client = None
_collection = None
_embed_model = None

SENSITIVITY_RANK = {"public": 0, "internal": 1, "confidential": 2, "restricted": 3}


def _get_collection():
    global _client, _collection
    if _collection is None:
        import chromadb
        _client = chromadb.PersistentClient(path="/data/rag")
        _collection = _client.get_or_create_collection(
            "docs",
            metadata={"hnsw:space": "cosine"},
        )
    return _collection


def _get_model():
    global _embed_model
    if _embed_model is None:
        from fastembed import TextEmbedding
        _embed_model = TextEmbedding("BAAI/bge-small-en-v1.5")
        print("[local_rag] Embedding model loaded")
    return _embed_model


def _embed(texts: list[str]) -> list[list[float]]:
    model = _get_model()
    return [emb.tolist() for emb in model.embed(texts)]


def add_document(doc_id: str, text: str, metadata: dict[str, Any] | None = None):
    """Index a document chunk. Idempotent — same id overwrites."""
    col = _get_collection()
    emb = _embed([text])[0]
    col.upsert(
        ids=[doc_id],
        embeddings=[emb],
        documents=[text],
        metadatas=[metadata or {}],
    )


def add_text_chunk(
    text: str,
    tenant_id: str,
    source_system: str,
    document_name: str,
    sensitivity: str = "internal",
    department: str | None = None,
    region: str | None = None,
    access_roles: list[str] | None = None,
    doc_id: str | None = None,
    chunk_index: int = 0,
) -> str:
    """Index a business document chunk with full access-control metadata."""
    chunk_id = f"{doc_id or uuid.uuid4()}_{chunk_index}"
    metadata = {
        "tenant_id": tenant_id,
        "source_system": source_system,
        "document_name": document_name,
        "sensitivity": sensitivity,
        "department": department or "",
        "region": region or "",
        "access_roles": json.dumps(access_roles or []),
        "document_id": doc_id or chunk_id,
        "chunk_index": chunk_index,
    }
    add_document(chunk_id, text, metadata)
    return chunk_id


def add_tool_result(tool_name: str, params: dict, result: Any, integration_id: str = ""):
    """Index a past tool call result so it can be recalled without re-fetching."""
    text = f"Tool: {tool_name}\nParams: {params}\nResult: {result}"
    doc_id = hashlib.md5(text.encode()).hexdigest()
    add_document(doc_id, text, {"type": "tool_result", "tool": tool_name,
                                "integration": integration_id})


def search_for_tenant(
    query: str,
    tenant_id: str,
    user_roles: list[str],
    user_region: str | None,
    sensitivity_max: str = "restricted",
    top_k: int = 8,
    source_systems: list[str] | None = None,
    departments: list[str] | None = None,
) -> list[dict]:
    """
    Search local ChromaDB for chunks accessible to this user.
    Filters by tenant, sensitivity, region, and access_roles.
    """
    col = _get_collection()
    if col.count() == 0:
        return []

    emb = _embed([query])[0]
    fetch_k = min(top_k * 4, col.count())

    try:
        results = col.query(
            query_embeddings=[emb],
            n_results=fetch_k,
            include=["documents", "metadatas", "distances"],
            where={"tenant_id": {"$eq": tenant_id}},
        )
    except Exception:
        # Fallback if no documents have tenant_id metadata yet
        results = col.query(
            query_embeddings=[emb],
            n_results=fetch_k,
            include=["documents", "metadatas", "distances"],
        )

    max_rank = SENSITIVITY_RANK.get(sensitivity_max, 3)
    chunks = []

    for text, meta, dist in zip(
        results["documents"][0],
        results["metadatas"][0],
        results["distances"][0],
    ):
        similarity = 1 - dist
        if similarity < 0.3:
            continue

        # Only include chunks that belong to this tenant
        if meta.get("tenant_id") and meta.get("tenant_id") != tenant_id:
            continue

        # Sensitivity check
        chunk_sensitivity = meta.get("sensitivity", "internal")
        if SENSITIVITY_RANK.get(chunk_sensitivity, 1) > max_rank:
            continue

        # Region check
        chunk_region = meta.get("region") or None
        if chunk_region and user_region and chunk_region != user_region:
            continue

        # Access roles check
        raw_roles = meta.get("access_roles", "[]")
        try:
            chunk_roles = json.loads(raw_roles) if isinstance(raw_roles, str) else raw_roles
        except Exception:
            chunk_roles = []
        if chunk_roles and not (set(chunk_roles) & set(user_roles)):
            continue

        # Source system filter
        if source_systems and meta.get("source_system") not in source_systems:
            continue

        # Department filter
        if departments and meta.get("department") not in departments:
            continue

        chunks.append({
            "chunk_id": meta.get("document_id", ""),
            "document_id": meta.get("document_id", ""),
            "document_name": meta.get("document_name", ""),
            "source_system": meta.get("source_system", ""),
            "content": text,
            "similarity": round(similarity, 3),
            "sensitivity": chunk_sensitivity,
        })

        if len(chunks) >= top_k:
            break

    return sorted(chunks, key=lambda c: c["similarity"], reverse=True)


def search(query: str, top_k: int = 5) -> list[dict]:
    """Return top_k relevant chunks with their text and metadata (legacy — no access control)."""
    col = _get_collection()
    if col.count() == 0:
        return []
    emb = _embed([query])[0]
    results = col.query(
        query_embeddings=[emb],
        n_results=min(top_k, col.count()),
        include=["documents", "metadatas", "distances"],
    )
    chunks = []
    for text, meta, dist in zip(
        results["documents"][0],
        results["metadatas"][0],
        results["distances"][0],
    ):
        similarity = 1 - dist
        if similarity >= 0.3:
            chunks.append({"text": text, "metadata": meta, "similarity": round(similarity, 3)})
    return chunks


def count() -> int:
    return _get_collection().count()
