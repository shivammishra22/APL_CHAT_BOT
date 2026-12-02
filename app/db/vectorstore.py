"""
PGVector store backed by Ollama embeddings.

- One collection ('company_docs'), filtered by metadata (department, content_type, ...).
- Deterministic chunk IDs -> safe re-runs, exact deletes.
- nomic-embed-text expects task prefixes; we add them automatically.
"""
import logging
import uuid
from functools import lru_cache

from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_ollama import OllamaEmbeddings
from langchain_postgres import PGVector
from sqlalchemy import text
from tenacity import retry, stop_after_attempt, wait_exponential

from app.config import get_settings
from app.db.session import get_engine

logger = logging.getLogger(__name__)

_CHUNK_NAMESPACE = uuid.UUID("6f1c2a0e-6c55-4b4e-9d0e-2b7f3c8a9d11")


class PrefixedEmbeddings(Embeddings):
    """Adds 'search_document: ' / 'search_query: ' prefixes (improves nomic-embed-text retrieval)."""

    def __init__(self, base: Embeddings, doc_prefix: str, query_prefix: str):
        self.base = base
        self.doc_prefix = doc_prefix
        self.query_prefix = query_prefix

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self.base.embed_documents([self.doc_prefix + t for t in texts])

    def embed_query(self, text_: str) -> list[float]:
        return self.base.embed_query(self.query_prefix + text_)


@lru_cache
def get_embeddings() -> Embeddings:
    s = get_settings()
    base = OllamaEmbeddings(model=s.embedding_model, base_url=s.ollama_base_url)
    if "nomic" in s.embedding_model.lower():
        return PrefixedEmbeddings(base, "search_document: ", "search_query: ")
    return base


@lru_cache
def get_vector_store() -> PGVector:
    s = get_settings()
    store = PGVector(
        embeddings=get_embeddings(),
        collection_name=s.vector_collection,
        connection=get_engine(),   # share the app's connection pool
        use_jsonb=True,            # metadata stored as JSONB -> fast filters
    )
    _ensure_metadata_indexes()
    return store


def _ensure_metadata_indexes() -> None:
    """Speeds up metadata filtering (department / file / content_type)."""
    stmts = [
        "CREATE INDEX IF NOT EXISTS ix_emb_cmetadata_gin "
        "ON langchain_pg_embedding USING gin (cmetadata jsonb_path_ops)",
        "CREATE INDEX IF NOT EXISTS ix_emb_department "
        "ON langchain_pg_embedding ((cmetadata->>'department'))",
        "CREATE INDEX IF NOT EXISTS ix_emb_file_path "
        "ON langchain_pg_embedding ((cmetadata->>'file_path'))",
    ]
    with get_engine().begin() as conn:
        for st in stmts:
            conn.execute(text(st))


def make_chunk_id(file_path: str, file_hash: str, index: int) -> str:
    """Same file + same content + same position -> same ID (idempotent upserts)."""
    return str(uuid.uuid5(_CHUNK_NAMESPACE, f"{file_path}|{file_hash}|{index}"))


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=2, min=2, max=20), reraise=True)
def _add_batch(store: PGVector, docs: list[Document], ids: list[str]) -> None:
    store.add_documents(docs, ids=ids)


def add_documents(docs: list[Document], ids: list[str], batch_size: int = 64) -> list[str]:
    if len(docs) != len(ids):
        raise ValueError("docs and ids length mismatch")
    store = get_vector_store()
    for i in range(0, len(docs), batch_size):
        _add_batch(store, docs[i:i + batch_size], ids[i:i + batch_size])
        logger.debug("Embedded batch %d-%d", i, i + len(docs[i:i + batch_size]))
    return ids


def delete_by_ids(ids: list[str]) -> None:
    if ids:
        get_vector_store().delete(ids=ids)
        logger.info("Deleted %d vectors", len(ids))


def check_embeddings() -> dict:
    """Health check: Ollama reachable + model loaded + vector dimension."""
    vec = get_embeddings().embed_query("health check")
    return {"embedding_model": get_settings().embedding_model, "dimension": len(vec)}