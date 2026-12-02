"""Common types for all parsers.

Every parser returns a ParseResult holding a list of LangChain Documents ("elements").
Each element is ONE logical unit: a page's text, one table, or one image's OCR text.
Chunking (Step 4) works on these elements, so tables are never mixed with prose.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Optional

from langchain_core.documents import Document


class ContentType(str, Enum):
    TEXT = "text"
    TABLE = "table"
    IMAGE = "image"      # OCR text (or caption) from an image / embedded figure
    SUMMARY = "summary"  # e.g. CSV schema overview


class Extraction(str, Enum):
    NATIVE = "native"    # text layer read directly
    OCR = "ocr"          # Tesseract
    VISION = "vision"    # Ollama vision-model caption


@dataclass
class ParseResult:
    documents: list[Document]
    parser: str
    page_count: Optional[int] = None
    warnings: list[str] = field(default_factory=list)


def make_element(
    content: str,
    *,
    source: Path,
    file_type: str,
    content_type: ContentType,
    extraction: Extraction = Extraction.NATIVE,
    page: Optional[int] = None,
    **extra: Any,
) -> Document:
    meta: dict[str, Any] = {
        "source": source.name,
        "file_type": file_type,
        "content_type": content_type.value,
        "extraction": extraction.value,
    }
    if page is not None:
        meta["page"] = page
    meta.update({k: v for k, v in extra.items() if v is not None})
    return Document(page_content=content.strip(), metadata=meta)


class BaseParser(ABC):
    file_type: str = "unknown"

    @abstractmethod
    def parse(self, path: Path) -> ParseResult: ...

    @staticmethod
    def _index(docs: list[Document]) -> list[Document]:
        """Stable element order inside a file (used later for deterministic chunk IDs)."""
        for i, d in enumerate(docs):
            d.metadata["element_index"] = i
        return docs