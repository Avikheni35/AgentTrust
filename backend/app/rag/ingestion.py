import io
import uuid
from datetime import datetime, timezone

from langchain.text_splitter import RecursiveCharacterTextSplitter
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db.models import Document


_splitter = RecursiveCharacterTextSplitter(
    chunk_size=settings.default_chunk_size,
    chunk_overlap=settings.default_chunk_overlap,
    length_function=len,
)


def extract_text(file_bytes: bytes, file_type: str) -> str:
    if file_type == "pdf":
        import pypdf
        reader = pypdf.PdfReader(io.BytesIO(file_bytes))
        return "\n".join(page.extract_text() or "" for page in reader.pages)

    if file_type in ("docx", "doc"):
        import docx
        doc = docx.Document(io.BytesIO(file_bytes))
        return "\n".join(p.text for p in doc.paragraphs)

    if file_type in ("txt", "md"):
        return file_bytes.decode("utf-8", errors="ignore")

    return ""


async def ingest_document(
    db: AsyncSession,
    tenant_id: str,
    document: Document,
    file_bytes: bytes,
    file_type_override: str | None = None,
) -> int:
    from app.api.bridge_tunnel import has_tunnel, rag_ingest_via_tunnel

    if not has_tunnel(tenant_id):
        raise RuntimeError("Bridge is not connected — cannot index document. Start the AgentTrust Bridge and retry.")

    file_type = file_type_override or document.file_type or "txt"
    text = extract_text(file_bytes, file_type)
    if not text.strip():
        return 0

    raw_chunks = _splitter.split_text(text)
    if not raw_chunks:
        return 0

    chunks_payload = [
        {
            "text": chunk,
            "doc_id": document.id,
            "document_name": document.name,
            "source_system": document.source_system or "upload",
            "sensitivity": document.sensitivity or "internal",
            "department": document.department,
            "region": document.region,
            "access_roles": document.access_roles or [],
            "chunk_index": idx,
        }
        for idx, chunk in enumerate(raw_chunks)
    ]

    result = await rag_ingest_via_tunnel(tenant_id, chunks_payload)
    created = result.get("chunks_created", 0)

    document.chunk_count = created
    document.indexed_at = datetime.now(timezone.utc)
    await db.commit()

    return created


async def ingest_text(
    tenant_id: str,
    source_system: str,
    title: str,
    text: str,
    db: AsyncSession,
    sensitivity: str = "internal",
    department: str | None = None,
    region: str | None = None,
    access_roles: list[str] | None = None,
) -> int:
    """
    Index an arbitrary text string into the bridge's local RAG store.
    Used by the webhook receiver and connector sync for non-file data.
    Creates a Document metadata record in the cloud (no chunks stored here).
    """
    from app.api.bridge_tunnel import has_tunnel, rag_ingest_via_tunnel

    if not text.strip():
        return 0

    doc_id = str(uuid.uuid4())
    doc = Document(
        id=doc_id,
        tenant_id=tenant_id,
        name=title,
        file_type="txt",
        source_system=source_system,
        sensitivity=sensitivity,
        access_roles=access_roles or [],
        department=department,
        region=region,
        chunk_count=0,
    )
    db.add(doc)
    await db.flush()

    raw_chunks = _splitter.split_text(text)
    if not raw_chunks:
        await db.commit()
        return 0

    if not has_tunnel(tenant_id):
        # Bridge unavailable — log and return; document metadata is saved
        import logging
        logging.getLogger(__name__).warning(
            "Bridge not connected for tenant %s — text not indexed", tenant_id
        )
        doc.chunk_count = 0
        await db.commit()
        return 0

    chunks_payload = [
        {
            "text": chunk,
            "doc_id": doc_id,
            "document_name": title,
            "source_system": source_system,
            "sensitivity": sensitivity,
            "department": department,
            "region": region,
            "access_roles": access_roles or [],
            "chunk_index": idx,
        }
        for idx, chunk in enumerate(raw_chunks)
    ]

    result = await rag_ingest_via_tunnel(tenant_id, chunks_payload)
    created = result.get("chunks_created", 0)

    doc.chunk_count = created
    doc.indexed_at = datetime.now(timezone.utc)
    await db.commit()
    return created
