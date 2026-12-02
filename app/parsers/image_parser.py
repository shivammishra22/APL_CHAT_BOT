"""Standalone images (PNG/JPG/TIFF/BMP). Multi-page TIFFs are handled page by page."""
import logging
from pathlib import Path

from PIL import Image, ImageSequence

from app.parsers.base import BaseParser, ContentType, Extraction, ParseResult, make_element
from app.parsers.ocr import caption_image, ocr_image, ocr_is_usable

logger = logging.getLogger(__name__)


class ImageParser(BaseParser):
    file_type = "image"

    def parse(self, path: Path) -> ParseResult:
        docs, warnings = [], []
        with Image.open(path) as img:
            frames = [f.copy() for f in ImageSequence.Iterator(img)]
        for page_no, frame in enumerate(frames, start=1):
            res = ocr_image(frame, psm=3)
            if ocr_is_usable(res):
                docs.append(make_element(res.text, source=path, file_type=self.file_type,
                                         content_type=ContentType.IMAGE, extraction=Extraction.OCR,
                                         page=page_no, ocr_confidence=res.confidence))
                continue
            caption = caption_image(frame)
            if caption:
                docs.append(make_element(caption, source=path, file_type=self.file_type,
                                         content_type=ContentType.IMAGE,
                                         extraction=Extraction.VISION, page=page_no))
            elif res.text:
                warnings.append(f"frame {page_no}: low OCR confidence ({res.confidence})")
                docs.append(make_element(res.text, source=path, file_type=self.file_type,
                                         content_type=ContentType.IMAGE, extraction=Extraction.OCR,
                                         page=page_no, ocr_confidence=res.confidence))
            else:
                warnings.append(f"frame {page_no}: no text found")
        return ParseResult(self._index(docs), "image", len(frames), warnings)
    