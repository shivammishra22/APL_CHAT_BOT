"""
RAG service: question -> (condense with history) -> route -> hybrid retrieve -> grounded answer.

  rag = RAGService()
  result = rag.answer("How many days of sick leave do we get?")
  result.answer, result.sources, result.department

  for event in rag.stream(question):   # for the API (Step 7)
      ...  {"type": "meta"} first, then {"type": "token", "content": "..."}, then {"type": "done"}
"""
import logging
import re
import time
from dataclasses import asdict, dataclass, field
from typing import Iterator, Optional

from langchain_core.language_models import BaseChatModel
from langchain_core.output_parsers import StrOutputParser

from app.config import get_settings
from app.processing.metadata import strip_header
from app.rag.prompts import ANSWER_PROMPT, CONDENSE_PROMPT, NOT_FOUND_ANSWER
from app.rag.retriever import HybridRetriever, RetrievedChunk
from app.rag.router import route

logger = logging.getLogger(__name__)
_CITE_RE = re.compile(r"\[(\d{1,2})\]")


@dataclass
class Source:
    ref: int
    file_name: str
    file_path: str
    department: str
    page: Optional[int] = None
    section: Optional[str] = None
    content_type: Optional[str] = None
    rows: Optional[str] = None
    snippet: str = ""
    distance: Optional[float] = None
    cited: bool = False


@dataclass
class AnswerResult:
    question: str
    standalone_question: str
    answer: str
    department: Optional[str]
    route_reason: str
    sources: list[Source] = field(default_factory=list)
    timings: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


def get_llm(temperature: Optional[float] = None) -> BaseChatModel:
    from langchain_ollama import ChatOllama
    s = get_settings()
    return ChatOllama(model=s.llm_model, base_url=s.ollama_base_url,
                      temperature=s.llm_temperature if temperature is None else temperature,
                      num_ctx=s.llm_num_ctx, keep_alive="30m")


# ------------------------------------------------------------------ helpers
def build_context(chunks: list[RetrievedChunk], max_chars: int) -> tuple[str, list[RetrievedChunk]]:
    """Numbered passages, trimmed to the LLM budget. Returns (context_text, chunks_used)."""
    parts, used, total = [], [], 0
    for ch in chunks:
        block = f"[{len(used) + 1}] {ch.content}"
        if total + len(block) > max_chars and used:
            break
        parts.append(block)
        used.append(ch)
        total += len(block)
    return "\n\n".join(parts), used


def to_sources(chunks: list[RetrievedChunk], answer: str) -> list[Source]:
    cited = {int(n) for n in _CITE_RE.findall(answer)}
    out = []
    for i, ch in enumerate(chunks, start=1):
        m = ch.metadata
        rows = f"{m['row_start']}-{m['row_end']}" if m.get("row_start") else None
        body = strip_header(ch.content)
        out.append(Source(
            ref=i, file_name=m.get("file_name", "?"), file_path=m.get("file_path", "?"),
            department=m.get("department", "?"), page=m.get("page"), section=m.get("section"),
            content_type=m.get("content_type"), rows=rows,
            snippet=body[:300] + ("…" if len(body) > 300 else ""),
            distance=round(ch.distance, 4) if ch.distance is not None else None,
            cited=i in cited,
        ))
    return out


def format_history(history: list[dict], max_turns: int = 6) -> str:
    lines = []
    for msg in history[-max_turns * 2:]:
        role = "User" if msg.get("role") == "user" else "Assistant"
        lines.append(f"{role}: {str(msg.get('content', ''))[:800]}")
    return "\n".join(lines)


# ------------------------------------------------------------------ service
class RAGService:
    def __init__(self, llm: Optional[BaseChatModel] = None,
                 retriever: Optional[HybridRetriever] = None):
        self.settings = get_settings()
        self.llm = llm or get_llm()
        self.retriever = retriever or HybridRetriever()
        self.answer_chain = ANSWER_PROMPT | self.llm | StrOutputParser()
        self.condense_chain = CONDENSE_PROMPT | self.llm | StrOutputParser()

    def _condense(self, question: str, history: Optional[list[dict]]) -> str:
        if not history:
            return question
        try:
            q = self.condense_chain.invoke({"history": format_history(history), "question": question})
            q = q.strip().strip('"').splitlines()[0].strip() if q.strip() else question
            logger.debug("Condensed question: %s", q)
            return q or question
        except Exception as e:
            logger.warning("Condense failed (%s) — using raw question", e)
            return question

    def _prepare(self, question: str, department: Optional[str], history: Optional[list[dict]],
                 content_types: Optional[list[str]]):
        timings = {}
        t = time.perf_counter()
        standalone = self._condense(question, history)
        timings["condense_s"] = round(time.perf_counter() - t, 2)

        decision = route(standalone, department)
        t = time.perf_counter()
        chunks, dept_used = self.retriever.retrieve(standalone, decision.department, content_types)
        timings["retrieve_s"] = round(time.perf_counter() - t, 2)

        reason = decision.reason if dept_used == decision.department else f"{decision.reason}->fallback_all"
        context, used = build_context(chunks, self.settings.max_context_chars)
        logger.info("Q=%r dept=%s (%s) chunks=%d", standalone[:80], dept_used, reason, len(used))
        return standalone, dept_used, reason, context, used, timings

    def answer(self, question: str, department: Optional[str] = None,
               history: Optional[list[dict]] = None,
               content_types: Optional[list[str]] = None) -> AnswerResult:
        standalone, dept, reason, context, used, timings = self._prepare(
            question, department, history, content_types)

        if not used:
            return AnswerResult(question, standalone, NOT_FOUND_ANSWER, dept, reason, [], timings)

        t = time.perf_counter()
        text = self.answer_chain.invoke({"context": context, "question": standalone}).strip()
        timings["generate_s"] = round(time.perf_counter() - t, 2)
        return AnswerResult(question, standalone, text, dept, reason, to_sources(used, text), timings)

    def stream(self, question: str, department: Optional[str] = None,
               history: Optional[list[dict]] = None,
               content_types: Optional[list[str]] = None) -> Iterator[dict]:
        standalone, dept, reason, context, used, timings = self._prepare(
            question, department, history, content_types)

        yield {"type": "meta", "standalone_question": standalone, "department": dept,
               "route_reason": reason}
        if not used:
            yield {"type": "token", "content": NOT_FOUND_ANSWER}
            yield {"type": "done", "sources": [], "timings": timings}
            return

        t = time.perf_counter()
        pieces = []
        for token in self.answer_chain.stream({"context": context, "question": standalone}):
            pieces.append(token)
            yield {"type": "token", "content": token}
        timings["generate_s"] = round(time.perf_counter() - t, 2)
        answer = "".join(pieces)
        yield {"type": "done", "sources": [asdict(s) for s in to_sources(used, answer)],
               "timings": timings}