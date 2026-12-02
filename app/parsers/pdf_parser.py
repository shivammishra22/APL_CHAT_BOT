"""
PDF parser handling three page kinds:

  1. Text page      -> pdfplumber text (table regions removed to avoid duplication)
  2. Tables         -> pdfplumber table detection -> Markdown (one element per table)
  3. Scanned page   -> no text layer -> render with PyMuPDF at OCR_DPI -> Tesseract
  + Embedded images on text pages (diagrams, screenshots) -> OCR / optional vision caption
"""
import io
import logging
from pathlib import Path

import pdfplumber
import pymupdf as fitz  # PyMuPDF
from PIL import Image

from app.config import get_settings
from app.parsers.base import BaseParser, ContentType, Extraction, ParseResult, make_element
from app.parsers.ocr import caption_image, ocr_image, ocr_is_usable
from app.parsers.table_utils import table_to_markdown

logger = logging.getLogger(__name__)

# Try line-based detection first (ruled tables), then text-alignment (borderless tables)
_TABLE_STRATEGIES = [
    {"vertical_strategy": "lines", "horizontal_strategy": "lines"},
    {"vertical_strategy": "text", "horizontal_strategy": "text",
     "min_words_vertical": 3, "min_words_horizontal": 2},
]

def _looks_like_real_table(page, table, min_word_match: float = 0.85) -> bool:
    """
    Reject false positives (mostly from the borderless 'text' strategy, which can slice
    ordinary paragraphs into fake columns like 'Confid' | 'ential').
    Test: the tokens inside the cells must be real words of the page. Sliced prose fails this.
    """
    rows = table.extract()
    if not rows or len(rows) < 2:
        return False
    tokens = [tok for r in rows for c in r if c for tok in str(c).split()]
    if not tokens:
        return False
    try:
        words = {w["text"] for w in page.within_bbox(table.bbox).extract_words()}
    except ValueError:            # bbox slightly outside the page
        words = {w["text"] for w in page.extract_words()}
    match = sum(tok in words for tok in tokens) / len(tokens)
    header = [c for c in rows[0]]
    header_empty = sum(1 for c in header if not (c or "").strip()) / max(len(header), 1)
    return match >= min_word_match and header_empty <= 0.5



def _center_in_any(obj: dict, bboxes: list[tuple]) -> bool:
    cx = (obj["x0"] + obj["x1"]) / 2
    cy = (obj["top"] + obj["bottom"]) / 2
    return any(x0 <= cx <= x1 and top <= cy <= bottom for (x0, top, x1, bottom) in bboxes)


class PDFParser(BaseParser):
    file_type = "pdf"

    def parse(self, path: Path) -> ParseResult:
        s = get_settings()
        docs, warnings = [], []
        scanned_pages = 0

        with fitz.open(path) as fz, pdfplumber.open(path) as pl:
            if fz.needs_pass:
                raise ValueError("PDF is password-protected")

            for i, (fz_page, pl_page) in enumerate(zip(fz, pl.pages)):
                page_no = i + 1
                try:
                    native_text = (fz_page.get_text("text") or "").strip()
                    if len(native_text) < s.min_text_chars_per_page:
                        scanned_pages += 1
                        docs.extend(self._ocr_page(fz_page, path, page_no, warnings))
                        continue

                    tables, bboxes = self._extract_tables(pl_page, path, page_no)
                    docs.extend(tables)
                    docs.extend(self._text_outside_tables(pl_page, bboxes, path, page_no))
                    docs.extend(self._embedded_images(fz, fz_page, path, page_no))
                except Exception as e:  # one bad page must not kill the whole file
                    msg = f"page {page_no}: {e}"
                    logger.warning("%s — %s", path.name, msg)
                    warnings.append(msg)

            page_count = len(fz)

        if not docs and warnings:
            raise RuntimeError(f"All pages failed to parse: {warnings[0]}")
        if scanned_pages:
            logger.info("%s: %d/%d pages OCR'd", path.name, scanned_pages, page_count)
        return ParseResult(self._index(docs), "pdf", page_count, warnings)

    # ---------- tables ----------
    def _extract_tables(self, page, path: Path, page_no: int):
        docs, bboxes = [], []
        for settings in _TABLE_STRATEGIES:
            found = page.find_tables(table_settings=settings)
            for t_idx, table in enumerate(found):
                for t_idx, table in enumerate(found):
                    if not _looks_like_real_table(page, table):
                        continue
                
                md = table_to_markdown(table.extract())
                if not md:
                    continue
                markdown, header, n_rows = md
                bboxes.append(table.bbox)
                docs.append(make_element(
                    markdown, source=path, file_type=self.file_type,
                    content_type=ContentType.TABLE, page=page_no,
                    table_index=t_idx, table_columns=header, table_rows=n_rows,
                ))
            if docs:  # ruled tables found -> don't double-detect with text strategy
                break
        return docs, bboxes

    def _text_outside_tables(self, page, bboxes, path: Path, page_no: int):
        if bboxes:
            page = page.filter(
                lambda o: o.get("object_type") != "char" or not _center_in_any(o, bboxes)
            )
        text = (page.extract_text(layout=False) or "").strip()
        if not text:
            return []
        return [make_element(text, source=path, file_type=self.file_type,
                             content_type=ContentType.TEXT, page=page_no)]

    # ---------- scanned pages ----------
    def _ocr_page(self, fz_page, path: Path, page_no: int, warnings: list[str]):
        s = get_settings()
        pix = fz_page.get_pixmap(dpi=s.ocr_dpi)
        img = Image.open(io.BytesIO(pix.tobytes("png")))
        res = ocr_image(img, psm=3)
        if not ocr_is_usable(res):
            caption = caption_image(img)
            if caption:
                return [make_element(caption, source=path, file_type=self.file_type,
                                     content_type=ContentType.IMAGE,
                                     extraction=Extraction.VISION, page=page_no)]
            warnings.append(f"page {page_no}: OCR low quality (conf={res.confidence})")
            if not res.text:
                return []
        return [make_element(res.text, source=path, file_type=self.file_type,
                             content_type=ContentType.TEXT, extraction=Extraction.OCR,
                             page=page_no, ocr_confidence=res.confidence)]

    # ---------- figures inside text pages ----------
    def _embedded_images(self, fz_doc, fz_page, path: Path, page_no: int):
        s = get_settings()
        docs, seen = [], set()
        for img_idx, info in enumerate(fz_page.get_images(full=True)):
            xref = info[0]
            if xref in seen:
                continue
            seen.add(xref)
            try:
                raw = fz_doc.extract_image(xref)
                if raw["width"] < s.min_image_px or raw["height"] < s.min_image_px:
                    continue  # logos, icons, bullets
                img = Image.open(io.BytesIO(raw["image"]))
                res = ocr_image(img, psm=11)  # sparse text: labels in diagrams
                if ocr_is_usable(res):
                    docs.append(make_element(
                        res.text, source=path, file_type=self.file_type,
                        content_type=ContentType.IMAGE, extraction=Extraction.OCR,
                        page=page_no, image_index=img_idx, ocr_confidence=res.confidence))
                else:
                    caption = caption_image(img)
                    if caption:
                        docs.append(make_element(
                            caption, source=path, file_type=self.file_type,
                            content_type=ContentType.IMAGE, extraction=Extraction.VISION,
                            page=page_no, image_index=img_idx))
            except Exception as e:
                logger.debug("%s p%d image %d skipped: %s", path.name, page_no, img_idx, e)
        return docs
    