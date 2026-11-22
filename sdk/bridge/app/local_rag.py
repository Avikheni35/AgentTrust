"""
Local RAG using chromadb + fastembed.
Data never leaves the bridge container.
"""
import hashlib
from pathlib import Path
from typing import Any

_client = None
_collection = None
_embed_model = None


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


def add_tool_result(tool_name: str, params: dict, result: Any, integration_id: str = ""):
    """Index a past tool call result so it can be recalled without re-fetching."""
    text = f"Tool: {tool_name}\nParams: {params}\nResult: {result}"
    doc_id = hashlib.md5(text.encode()).hexdigest()
    add_document(doc_id, text, {"type": "tool_result", "tool": tool_name,
                                "integration": integration_id})


def search(query: str, top_k: int = 5) -> list[dict]:
    """Return top_k relevant chunks with their text and metadata."""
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
        similarity = 1 - dist  # cosine distance → similarity
        if similarity >= 0.3:
            chunks.append({"text": text, "metadata": meta, "similarity": round(similarity, 3)})
    return chunks


def count() -> int:
    return _get_collection().count()
