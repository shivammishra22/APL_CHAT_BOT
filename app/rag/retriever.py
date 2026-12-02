"""
Hybrid retriever:
  - Vector search (MMR) in pgvector with metadata filter (department / content_type)
  - Keyword search for exact identifiers that embeddings handle poorly
    (model codes 'CP-100', employee IDs, extension '4455', quoted "phrases")
  - Results merged with Reciprocal Rank Fusion (RRF)
  - If a department filter returns too little, falls back to all departments
"""
import logging
import re
from dataclasses import dataclass, field
from typing import Callable, Optional

from langchain_core.documents import Document
from sqlalchemy import text

from app.config import get_settings

logger = logging.getLogger(__name__)

_RRF_K = 60
_TERM_RE = re.compile(r"\b(?=[A-Za-z0-9\-_/.]*\d)[A-Za-z0-9][A-Za-z0-9\-_/.]*[A-Za-z0-9]\b")
_QUOTED_RE = re.compile(r"\"([^\"]{3,80})\"|'([^']{3,80})'")


@dataclass
class RetrievedChunk:
    id: str
    content: str
    metadata: dict
    distance: Optional[float] = None       # cosine distance from vector search (lower = closer)
    found_by: list[str] = field(default_factory=list)
    score: float = 0.0                     # fused RRF score


VectorSearchFn = Callable[[str, int, Optional[dict]], list[tuple[Document, float]]]
KeywordSearchFn = Callable[[list[str], Optional[str], int], list[Document]]


# ------------------------------------------------------------------ filters
def build_filter(department: Optional[str], content_types: Optional[list[str]] = None) -> Optional[dict]:
    clauses = []
    if department:
        clauses.append({"department": {"$eq": department}})
    if content_types:
        clauses.append({"content_type": {"$in": content_types}})
    if not clauses:
        return None
    return clauses[0] if len(clauses) == 1 else {"$and": clauses}


def extract_exact_terms(question: str) -> list[str]:
    terms = [m.group(0) for m in _TERM_RE.finditer(question)]
    terms += [a or b for a, b in _QUOTED_RE.findall(question)]
    seen, out = set(), []
    for t in terms:
        if len(t) >= 3 and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    return out[:8]


# ------------------------------------------------------------------ default backends
def pg_vector_search(query: str, k: int, flt: Optional[dict]) -> list[tuple[Document, float]]:
    from app.db.vectorstore import get_vector_store
    s = get_settings()
    return get_vector_store().max_marginal_relevance_search_with_score(
        query, k=k, fetch_k=max(s.fetch_k, k), lambda_mult=s.mmr_lambda, filter=flt)


def pg_keyword_search(terms: list[str], department: Optional[str], limit: int) -> list[Document]:
    if not terms:
        return []
    from app.db.session import get_engine
    s = get_settings()
    patterns = ["%" + t.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
                for t in terms]
    sql = text("""
        SELECT e.id, e.document, e.cmetadata
        FROM langchain_pg_embedding e
        JOIN langchain_pg_collection c ON c.uuid = e.collection_id
        WHERE c.name = :col
          AND e.document ILIKE ANY(:patterns)
          AND (CAST(:dept AS TEXT) IS NULL OR e.cmetadata->>'department' = :dept)
        LIMIT :lim
    """)
    with get_engine().connect() as conn:
        rows = conn.execute(sql, {"col": s.vector_collection, "patterns": patterns,
                                  "dept": department, "lim": limit * 4}).fetchall()
    docs = [Document(page_content=r.document, metadata=dict(r.cmetadata or {}), id=str(r.id))
            for r in rows]
    # rank: chunks containing more of the exact terms first
    lowered = [t.lower() for t in terms]
    docs.sort(key=lambda d: sum(t in d.page_content.lower() for t in lowered), reverse=True)
    return docs[:limit]


# ------------------------------------------------------------------ retriever
def _doc_id(doc: Document) -> str:
    return doc.metadata.get("chunk_id") or doc.id or str(hash(doc.page_content))


class HybridRetriever:
    def __init__(self, vector_search: VectorSearchFn = pg_vector_search,
                 keyword_search: KeywordSearchFn = pg_keyword_search):
        self.vector_search = vector_search
        self.keyword_search = keyword_search
        self.settings = get_settings()

    def _search(self, question: str, department: Optional[str],
                content_types: Optional[list[str]], k: int) -> list[RetrievedChunk]:
        flt = build_filter(department, content_types)
        merged: dict[str, RetrievedChunk] = {}

        try:
            vec = self.vector_search(question, k + 3, flt)
        except Exception as e:
            logger.error("Vector search failed: %s", e)
            raise
        for rank, (doc, dist) in enumerate(vec):
            cid = _doc_id(doc)
            ch = merged.setdefault(cid, RetrievedChunk(cid, doc.page_content, doc.metadata))
            ch.distance = float(dist)
            ch.found_by.append("vector")
            ch.score += 1.0 / (_RRF_K + rank + 1)

        terms = extract_exact_terms(question)
        if terms:
            try:
                kw = self.keyword_search(terms, department, k)
            except Exception as e:           # keyword search is a booster, never fatal
                logger.warning("Keyword search failed: %s", e)
                kw = []
            for rank, doc in enumerate(kw):
                cid = _doc_id(doc)
                ch = merged.setdefault(cid, RetrievedChunk(cid, doc.page_content, doc.metadata))
                ch.found_by.append("keyword")
                ch.score += 1.2 / (_RRF_K + rank + 1)     # exact matches weigh slightly more

        return sorted(merged.values(), key=lambda c: c.score, reverse=True)[:k]

    def retrieve(self, question: str, department: Optional[str] = None,
                 content_types: Optional[list[str]] = None, k: Optional[int] = None,
                 fallback: bool = True) -> tuple[list[RetrievedChunk], Optional[str]]:
        """Returns (chunks, department_actually_used)."""
        k = k or self.settings.top_k
        chunks = self._search(question, department, content_types, k)
        if department and fallback and len(chunks) < max(1, k // 2):
            logger.info("Only %d hits in %s — retrying across all departments", len(chunks), department)
            return self._search(question, None, content_types, k), None
        return chunks, department