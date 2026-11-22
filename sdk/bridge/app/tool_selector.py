"""
Local tool selection using embedding similarity.
No LLM API call needed — runs fully on-device.
"""
import numpy as np

_model = None
_tool_embeddings: dict[str, list[float]] = {}


def _get_model():
    global _model
    if _model is None:
        from fastembed import TextEmbedding
        _model = TextEmbedding("BAAI/bge-small-en-v1.5")
    return _model


def _cosine(a: list[float], b: list[float]) -> float:
    a, b = np.array(a), np.array(b)
    denom = np.linalg.norm(a) * np.linalg.norm(b)
    return float(np.dot(a, b) / denom) if denom > 0 else 0.0


def _embed_one(text: str) -> list[float]:
    model = _get_model()
    return list(model.embed([text]))[0].tolist()


def warm_up(tools: list[dict]):
    """Pre-compute tool embeddings when tools change."""
    global _tool_embeddings
    texts = [f"{t['name']}: {t.get('description', '')}" for t in tools]
    if not texts:
        return
    model = _get_model()
    embeddings = [e.tolist() for e in model.embed(texts)]
    _tool_embeddings = {t["name"]: emb for t, emb in zip(tools, embeddings)}


def select(question: str, tools: list[dict], top_k: int = 3, threshold: float = 0.25) -> list[dict]:
    """
    Return up to top_k tools most relevant to the question.
    Uses cosine similarity between question embedding and tool description embeddings.
    """
    if not tools:
        return []

    q_emb = _embed_one(question)
    scored = []
    for tool in tools:
        name = tool["name"]
        if name not in _tool_embeddings:
            desc = f"{name}: {tool.get('description', '')}"
            _tool_embeddings[name] = _embed_one(desc)
        score = _cosine(q_emb, _tool_embeddings[name])
        scored.append((tool, score))

    scored.sort(key=lambda x: -x[1])
    return [t for t, s in scored[:top_k] if s >= threshold]


def invalidate(tool_name: str):
    _tool_embeddings.pop(tool_name, None)


def invalidate_all():
    _tool_embeddings.clear()
