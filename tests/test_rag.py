"""
RAG logic tests with fakes (no Postgres / Ollama needed).
Run:  pytest -q tests/test_rag.py
"""
from langchain_core.documents import Document
from langchain_core.language_models.fake_chat_models import FakeListChatModel

from app.rag.chain import RAGService, build_context
from app.rag.retriever import HybridRetriever, build_filter, extract_exact_terms
from app.rag.router import route

DOCS = [
    Document(page_content="[Department: HR | Document: leave policy | Page: 2]\nSick leave: 12 days per year.",
             metadata={"chunk_id": "a", "department": "HR", "file_name": "leave.pdf",
                       "file_path": "HR/leave.pdf", "page": 2, "content_type": "text"}),
    Document(page_content="[Department: Product | Document: catalogue | Table]\n| Model | Price |\n| --- | --- |\n| CP-100 | 45000 |",
             metadata={"chunk_id": "b", "department": "Product", "file_name": "cat.docx",
                       "file_path": "Product/cat.docx", "content_type": "table"}),
]


def fake_vector(query, k, flt):
    dept = None
    if flt:
        clause = flt if "department" in flt else next((c for c in flt.get("$and", []) if "department" in c), {})
        dept = clause.get("department", {}).get("$eq")
    return [(d, 0.3) for d in DOCS if dept in (None, d.metadata["department"])][:k]


def fake_keyword(terms, dept, limit):
    return [d for d in DOCS if dept in (None, d.metadata["department"])
            and any(t.lower() in d.page_content.lower() for t in terms)][:limit]


def make_rag(*responses):
    return RAGService(llm=FakeListChatModel(responses=list(responses)),
                      retriever=HybridRetriever(fake_vector, fake_keyword))


# ---------------- router
def test_router_keywords():
    assert route("How many days of sick leave do employees get?").department == "HR"
    assert route("What is the price of model CP-100?").department == "Product"
    assert route("Is it possible to reset my VPN password?").department == "IT"


def test_router_pronoun_it_not_it_department():
    assert route("Is it true that it rains?").department is None


def test_router_explicit_and_ambiguous():
    assert route("anything", department="hr").department == "HR"
    assert route("tell me about the company").department is None


# ---------------- retriever
def test_filter_building():
    assert build_filter(None) is None
    assert build_filter("HR") == {"department": {"$eq": "HR"}}
    assert "$and" in build_filter("HR", ["table"])


def test_exact_terms():
    assert extract_exact_terms('Price of CP-100 and ext 4455 for "night shift"') == ["CP-100", "4455", "night shift"]


def test_hybrid_merges_and_falls_back():
    r = HybridRetriever(fake_vector, fake_keyword)
    chunks, dept = r.retrieve("CP-100 price", department="HR", k=4)
    assert dept is None and any(c.id == "b" for c in chunks)   # HR had too few -> fell back to all
    top = r.retrieve("CP-100 price", k=2)[0][0]
    assert top.id == "b" and set(top.found_by) == {"vector", "keyword"}


def test_context_budget():
    from app.rag.retriever import RetrievedChunk
    chunks = [RetrievedChunk(str(i), "x" * 500, {}) for i in range(10)]
    ctx, used = build_context(chunks, max_chars=1200)
    assert len(used) == 2 and ctx.startswith("[1]")


# ---------------- chain
def test_answer_with_citations():
    rag = make_rag("Employees get 12 days of sick leave [1].")
    res = rag.answer("How many sick leave days?")
    # routed to HR; tiny fake DB has < k/2 HR chunks, so it correctly falls back to all
    assert res.route_reason.startswith("keywords") and "[1]" in res.answer
    assert res.sources[0].cited and res.sources[0].file_name == "leave.pdf"


def test_followup_is_condensed():
    rag = make_rag("What is the price of CP-200?", "CP-200 costs 78000 [1].")
    res = rag.answer("and CP-200?", history=[{"role": "user", "content": "price of CP-100?"},
                                             {"role": "assistant", "content": "45000 [1]"}])
    assert res.standalone_question == "What is the price of CP-200?"


def test_stream_events():
    rag = make_rag("12 days [1].")
    events = list(rag.stream("sick leave days?"))
    assert events[0]["type"] == "meta" and events[-1]["type"] == "done"
    assert "".join(e["content"] for e in events if e["type"] == "token") == "12 days [1]."