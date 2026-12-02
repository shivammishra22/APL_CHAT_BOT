"""
Metadata tagging: attach FILE context to file-independent chunks.

Every stored chunk gets:
  department, file_path, file_name, file_hash, file_type, doc_title, ingested_at,
  content_type, extraction, page / section / row_start..row_end (when known),
  chunk_index, chunk_total, chunk_id

And a short context header is PREPENDED to the text that gets embedded, e.g.
  [Department: HR | Document: leave policy | Section: Leave > Sick Leave | Page: 3]
This makes "HR leave policy" style queries match even when the chunk body never says "HR".
"""
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from langchain_core.documents import Document

from app.db.vectorstore import make_chunk_id
from app.utils.files import compute_file_hash, detect_department, detect_file_type, to_relative_key

HEADER_PREFIX = "["


@dataclass(frozen=True)
class FileContext:
    file_path: str      # relative key, e.g. "HR/leave_policy.pdf"
    file_name: str
    file_hash: str
    department: str
    file_type: str
    doc_title: str
    ingested_at: str

    @classmethod
    def from_path(cls, path: Path, file_hash: str | None = None) -> "FileContext":
        return cls(
            file_path=to_relative_key(path),
            file_name=path.name,
            file_hash=file_hash or compute_file_hash(path),
            department=detect_department(path),
            file_type=detect_file_type(path),
            doc_title=path.stem.replace("_", " ").replace("-", " ").strip(),
            ingested_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        )


def build_header(ctx: FileContext, meta: dict) -> str:
    parts = [f"Department: {ctx.department}", f"Document: {ctx.doc_title}"]
    if meta.get("section"):
        parts.append(f"Section: {meta['section']}")
    if meta.get("page"):
        parts.append(f"Page: {meta['page']}")
    ctype = meta.get("content_type")
    if ctype == "table":
        if meta.get("row_start"):
            parts.append(f"Table rows {meta['row_start']}-{meta['row_end']}")
        else:
            parts.append("Table")
    elif ctype == "image":
        parts.append("Image text")
    elif ctype == "summary":
        parts.append("Dataset summary")
    return HEADER_PREFIX + " | ".join(parts) + "]"


def strip_header(text: str) -> str:
    """Return the chunk body without the context header (for display)."""
    if text.startswith(HEADER_PREFIX) and "]\n" in text:
        return text.split("]\n", 1)[1]
    return text


def tag_chunks(chunks: list[Document], ctx: FileContext) -> tuple[list[Document], list[str]]:
    """Returns (tagged_docs, chunk_ids). Does not mutate the input (cached chunks stay clean)."""
    total = len(chunks)
    docs, ids = [], []
    for i, c in enumerate(chunks):
        meta = {k: v for k, v in c.metadata.items() if k != "source"}  # source = file_name now
        chunk_id = make_chunk_id(ctx.file_path, ctx.file_hash, i)
        meta.update({
            "department": ctx.department,
            "file_path": ctx.file_path,
            "file_name": ctx.file_name,
            "file_hash": ctx.file_hash,
            "file_type": ctx.file_type,
            "doc_title": ctx.doc_title,
            "ingested_at": ctx.ingested_at,
            "chunk_index": i,
            "chunk_total": total,
            "chunk_id": chunk_id,
            "char_count": len(c.page_content),
        })
        text = build_header(ctx, meta) + "\n" + c.page_content
        docs.append(Document(page_content=text, metadata=meta, id=chunk_id))
        ids.append(chunk_id)
    return docs, ids
