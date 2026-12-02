"""parse -> chunk -> tag in one call (used by the ingestion pipeline in Step 5)."""
from pathlib import Path

from langchain_core.documents import Document

from app.parsers import parse_file
from app.processing.chunker import chunk_elements
from app.processing.metadata import FileContext, build_header, strip_header, tag_chunks


def process_file(path: Path, file_hash: str | None = None) -> tuple[list[Document], list[str], list[str]]:
    """Returns (tagged_chunks, chunk_ids, parse_warnings)."""
    ctx = FileContext.from_path(path, file_hash)
    result = parse_file(path)
    chunks = chunk_elements(result.documents)
    docs, ids = tag_chunks(chunks, ctx)
    return docs, ids, result.warnings


__all__ = ["process_file", "chunk_elements", "tag_chunks", "FileContext",
           "build_header", "strip_header"]