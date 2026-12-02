"""
DOCX parser: walks the document body IN ORDER so paragraphs and tables keep their position.
- Headings define 'section' metadata (great for retrieval: "Leave Policy > Sick Leave")
- Each table -> one Markdown element (merged cells de-duplicated)
- Embedded pictures -> OCR / optional vision caption
"""
import io
import logging
from pathlib import Path

from docx import Document as DocxDocument
from docx.table import Table
from docx.text.paragraph import Paragraph
from PIL import Image

from app.config import get_settings
from app.parsers.base import BaseParser, ContentType, Extraction, ParseResult, make_element
from app.parsers.ocr import caption_image, ocr_image, ocr_is_usable
from app.parsers.table_utils import table_to_markdown

logger = logging.getLogger(__name__)


def _iter_block_items(doc):
    body = doc.element.body
    for child in body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            yield Paragraph(child, doc)
        elif tag == "tbl":
            yield Table(child, doc)


def _table_rows(table: Table) -> list[list[str]]:
    rows = []
    for row in table.rows:
        seen, cells = set(), []
        for cell in row.cells:          # merged cells repeat the same _tc -> keep once
            if id(cell._tc) in seen:
                continue
            seen.add(id(cell._tc))
            cells.append(cell.text)
        rows.append(cells)
    return rows


class DocxParser(BaseParser):
    file_type = "docx"

    def parse(self, path: Path) -> ParseResult:
        doc = DocxDocument(str(path))
        docs, warnings = [], []
        heading_stack: list[str] = []
        buffer: list[str] = []
        table_idx = 0

        def section() -> str | None:
            return " > ".join(heading_stack) if heading_stack else None

        def flush():
            if buffer:
                docs.append(make_element("\n".join(buffer), source=path, file_type=self.file_type,
                                         content_type=ContentType.TEXT, section=section()))
                buffer.clear()

        for block in _iter_block_items(doc):
            if isinstance(block, Paragraph):
                text = block.text.strip()
                if not text:
                    continue
                style = (block.style.name or "").lower() if block.style is not None else ""
                if style.startswith("heading") or style == "title":
                    flush()
                    level = int(style.split()[-1]) if style.split()[-1].isdigit() else 1
                    heading_stack[:] = heading_stack[: level - 1] + [text]
                    buffer.append(f"{'#' * level} {text}")
                elif "list" in style:
                    buffer.append(f"- {text}")
                else:
                    buffer.append(text)
            else:
                flush()
                md = table_to_markdown(_table_rows(block))
                if md:
                    markdown, header, n_rows = md
                    docs.append(make_element(markdown, source=path, file_type=self.file_type,
                                             content_type=ContentType.TABLE, section=section(),
                                             table_index=table_idx, table_columns=header,
                                             table_rows=n_rows))
                    table_idx += 1
        flush()

        docs.extend(self._images(doc, path, warnings))
        return ParseResult(self._index(docs), "docx", None, warnings)

    def _images(self, doc, path: Path, warnings: list[str]):
        s = get_settings()
        out = []
        for idx, rel in enumerate(r for r in doc.part.rels.values() if "image" in r.reltype):
            try:
                img = Image.open(io.BytesIO(rel.target_part.blob))
                if min(img.size) < s.min_image_px:
                    continue
                res = ocr_image(img, psm=11)
                if ocr_is_usable(res):
                    out.append(make_element(res.text, source=path, file_type=self.file_type,
                                            content_type=ContentType.IMAGE,
                                            extraction=Extraction.OCR, image_index=idx,
                                            ocr_confidence=res.confidence))
                elif caption := caption_image(img):
                    out.append(make_element(caption, source=path, file_type=self.file_type,
                                            content_type=ContentType.IMAGE,
                                            extraction=Extraction.VISION, image_index=idx))
            except Exception as e:  # e.g. EMF/WMF vector images PIL can't open
                warnings.append(f"image {idx}: {e}")
        return out
    