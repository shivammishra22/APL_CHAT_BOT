"""Parser factory: parse_file(path) picks the right parser by extension."""
import logging
import time
from pathlib import Path

from app.parsers.base import BaseParser, ContentType, Extraction, ParseResult
from app.parsers.csv_parser import CSVParser
from app.parsers.docx_parser import DocxParser
from app.parsers.image_parser import ImageParser
from app.parsers.pdf_parser import PDFParser

logger = logging.getLogger(__name__)

_PARSERS: dict[str, BaseParser] = {
    ".pdf": PDFParser(),
    ".docx": DocxParser(),
    ".csv": CSVParser(),
    ".png": ImageParser(), ".jpg": ImageParser(), ".jpeg": ImageParser(),
    ".tif": ImageParser(), ".tiff": ImageParser(), ".bmp": ImageParser(),
}

SUPPORTED_EXTENSIONS = set(_PARSERS)


class UnsupportedFileError(ValueError):
    pass


def parse_file(path: Path) -> ParseResult:
    parser = _PARSERS.get(path.suffix.lower())
    if parser is None:
        raise UnsupportedFileError(f"Unsupported file type: {path.suffix}")
    t0 = time.perf_counter()
    result = parser.parse(path)
    logger.info("Parsed %s -> %d elements in %.1fs%s", path.name, len(result.documents),
                time.perf_counter() - t0,
                f" ({len(result.warnings)} warnings)" if result.warnings else "")
    return result


__all__ = ["parse_file", "ParseResult", "ContentType", "Extraction",
           "SUPPORTED_EXTENSIONS", "UnsupportedFileError"]