"""Verify Step 2: DB + registry + embeddings + vector store."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from langchain_core.documents import Document  # noqa: E402

from app.db.registry import FileRegistry, IngestAction  # noqa: E402
from app.db.session import check_db  # noqa: E402
from app.db.vectorstore import (  # noqa: E402
    add_documents, check_embeddings, delete_by_ids, get_vector_store, make_chunk_id,
)
from app.logging_config import setup_logging  # noqa: E402


def main() -> None:
    setup_logging()
    print("1) DB:", check_db())
    print("2) Embeddings:", check_embeddings())

    reg = FileRegistry()
    reg.ensure_schema()

    path, fake_hash = "IT/__selftest__.txt", "a" * 64
    reg.delete(path)

    action, _ = reg.decide(path, fake_hash)
    assert action == IngestAction.NEW, action
    reg.upsert_pending(path, "__selftest__.txt", fake_hash, "IT", "pdf")

    docs = [
        Document(page_content="To reset your VPN password, open the IT self-service portal.",
                 metadata={"department": "IT", "file_path": path, "content_type": "text"}),
        Document(page_content="Employees get 24 days of annual leave per year.",
                 metadata={"department": "HR", "file_path": path, "content_type": "text"}),
    ]
    ids = [make_chunk_id(path, fake_hash, i) for i in range(len(docs))]
    add_documents(docs, ids)
    reg.mark_processed(path, ids)

    action, _ = reg.decide(path, fake_hash)
    assert action == IngestAction.SKIP, action
    action, _ = reg.decide(path, "b" * 64)
    assert action == IngestAction.REINDEX, action
    print("3) Registry decisions: NEW -> SKIP -> REINDEX ✔")

    hits = get_vector_store().similarity_search("how do I reset VPN?", k=1, filter={"department": "IT"})
    print("4) Filtered search (IT):", hits[0].page_content if hits else "NO RESULT")

    rec = reg.get_by_path(path)
    delete_by_ids(rec.chunk_ids)
    reg.delete(path)
    print("5) Cleanup done ✔\nStep 2 OK")


if __name__ == "__main__":
    main()