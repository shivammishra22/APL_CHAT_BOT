"""
Content-aware chunking. Input: parser elements (Step 3). Output: chunks WITHOUT file context
(file-independent, so they can be cached by hash and reused for identical copies).

Pipeline:
  1. strip_repeated_lines  -> remove PDF page headers/footers repeated on most pages
  2. merge_small_text      -> glue tiny text elements (e.g. a lone heading) onto the next one
  3. per content_type:
       text / image  -> RecursiveCharacterTextSplitter (paragraph > line > sentence > word)
       table         -> split by ROWS, header repeated in every chunk, never cut mid-row
       summary       -> kept whole
  4. drop near-empty chunks + exact duplicates
"""
import logging
import re
from collections import Counter

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.config import get_settings
from app.parsers.base import ContentType

logger = logging.getLogger(__name__)

_SEPARATORS = ["\n\n", "\n", ". ", "? ", "! ", "; ", ", ", " ", ""]
_PAGE_NUM = re.compile(r"^\s*(page\s*)?\d+(\s*(of|/)\s*\d+)?\s*$", re.IGNORECASE)


# ---------------------------------------------------------------- 1. headers / footers
def strip_repeated_lines(elements: list[Document], min_pages: int = 3, ratio: float = 0.6,
                         edge_lines: int = 3) -> list[Document]:
    """
    PDF headers/footers = lines in the first/last `edge_lines` lines of a page that repeat on
    >= 60% of pages (e.g. 'ACME Corp - Confidential'), plus bare page numbers ('Page 3 of 10').
    Only the page edges are checked, so repeated sentences in the body are never removed.
    """
    pages: dict[int, list[str]] = {}
    for d in elements:
        if d.metadata.get("content_type") == ContentType.TEXT and d.metadata.get("page"):
            pages.setdefault(d.metadata["page"], []).extend(
                ln.strip() for ln in d.page_content.splitlines() if ln.strip())
    if len(pages) < min_pages:
        return elements

    counts = Counter()
    for lines in pages.values():
        counts.update(set(lines[:edge_lines] + lines[-edge_lines:]))
    boilerplate = {ln for ln, c in counts.items() if c / len(pages) >= ratio and len(ln) < 150}
    if boilerplate:
        logger.debug("Removing repeated header/footer lines: %s", boilerplate)

    for d in elements:
        if d.metadata.get("content_type") == ContentType.TEXT and d.metadata.get("page"):
            lines = d.page_content.splitlines()
            n = len(lines)
            kept = [ln for i, ln in enumerate(lines)
                    if not ((i < edge_lines or i >= n - edge_lines)
                            and (ln.strip() in boilerplate or _PAGE_NUM.match(ln)))]
            d.page_content = "\n".join(kept).strip()
    return [d for d in elements if d.page_content]


# ---------------------------------------------------------------- 2. merge tiny text
def merge_small_text(elements: list[Document]) -> list[Document]:
    s = get_settings()
    out: list[Document] = []
    pending: Document | None = None
    for d in elements:
        is_text = d.metadata.get("content_type") == ContentType.TEXT
        if pending is not None:
            if is_text and len(pending.page_content) + len(d.page_content) <= s.chunk_size:
                merged_meta = {**pending.metadata, **d.metadata}        # adopt the later section
                merged_meta["element_index"] = pending.metadata["element_index"]
                if "page" in pending.metadata:
                    merged_meta["page"] = pending.metadata["page"]
                d = Document(page_content=pending.page_content + "\n" + d.page_content,
                             metadata=merged_meta)
            else:
                out.append(pending)
            pending = None
        if is_text and len(d.page_content) < s.min_chunk_chars:
            pending = d
        else:
            out.append(d)
    if pending is not None:
        out.append(pending)
    return out


# ---------------------------------------------------------------- 3a. text
def _text_splitter() -> RecursiveCharacterTextSplitter:
    s = get_settings()
    return RecursiveCharacterTextSplitter(
        chunk_size=s.chunk_size, chunk_overlap=s.chunk_overlap,
        separators=_SEPARATORS, keep_separator="end", strip_whitespace=True,
    )


def split_text(doc: Document) -> list[Document]:
    if len(doc.page_content) <= get_settings().chunk_size:
        return [doc]
    return _text_splitter().split_documents([doc])


# ---------------------------------------------------------------- 3b. tables
def split_table(doc: Document) -> list[Document]:
    """
    | A | B |      <- header       repeated in every chunk
    | --- | --- |  <- separator    repeated in every chunk
    | 1 | 2 |      <- rows         grouped by row count AND char budget
    """
    s = get_settings()
    lines = doc.page_content.splitlines()
    if len(lines) < 3:
        return [doc]
    head, rows = lines[:2], lines[2:]
    max_rows = s.csv_rows_per_chunk if doc.metadata.get("file_type") == "csv" else s.table_rows_per_chunk
    char_budget = int(s.chunk_size * 1.5)       # tables are dense; allow a bit more room
    head_len = sum(len(h) + 1 for h in head)

    base_row = int(doc.metadata.get("row_start", 1))
    chunks, group, size, group_start = [], [], head_len, 0
    for i, row in enumerate(rows):
        if group and (len(group) >= max_rows or size + len(row) + 1 > char_budget):
            chunks.append((group_start, group))
            group, size, group_start = [], head_len, i
        group.append(row)
        size += len(row) + 1
    if group:
        chunks.append((group_start, group))

    if len(chunks) == 1:
        return [doc]
    out = []
    for part, (start, grp) in enumerate(chunks):
        meta = {**doc.metadata,
                "row_start": base_row + start, "row_end": base_row + start + len(grp) - 1,
                "table_part": part + 1, "table_parts": len(chunks)}
        out.append(Document(page_content="\n".join(head + grp), metadata=meta))
    return out


# ---------------------------------------------------------------- pipeline
def chunk_elements(elements: list[Document]) -> list[Document]:
    s = get_settings()
    elements = [Document(page_content=d.page_content, metadata=dict(d.metadata)) for d in elements]
    elements = strip_repeated_lines(elements)
    elements = merge_small_text(elements)

    chunks: list[Document] = []
    for el in elements:
        ctype = el.metadata.get("content_type")
        if ctype == ContentType.TABLE:
            chunks.extend(split_table(el))
        elif ctype == ContentType.SUMMARY:
            chunks.append(el)
        else:                                   # text, image (OCR / caption)
            chunks.extend(split_text(el))

    seen, final = set(), []
    for c in chunks:
        body = c.page_content.strip()
        if len(re.sub(r"\W", "", body)) < s.drop_chunk_chars:
            continue
        if body in seen:
            continue
        seen.add(body)
        c.page_content = body
        final.append(c)
    return final