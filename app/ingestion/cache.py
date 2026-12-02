"""
Processed-chunk cache:  storage/processed/<file_hash>.json

Holds the parsed + chunked content of a file BEFORE file-specific tagging, so:
  - an identical copy of a file (same hash, other folder/name) is never parsed again
  - the vector DB can be rebuilt from cache without re-running OCR
The cache is tied to a pipeline signature: if you change chunk/OCR settings,
old cache entries are ignored automatically and the file is re-parsed.
"""
import hashlib
import json
import logging
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from langchain_core.documents import Document

from app.config import get_settings

logger = logging.getLogger(__name__)

PIPELINE_VERSION = "1"   # bump when parser/chunker CODE changes in a way that changes output


def pipeline_signature() -> str:
    s = get_settings()
    relevant = {
        "v": PIPELINE_VERSION,
        "chunk_size": s.chunk_size, "chunk_overlap": s.chunk_overlap,
        "table_rows": s.table_rows_per_chunk, "csv_rows": s.csv_rows_per_chunk,
        "min_chunk": s.min_chunk_chars, "drop_chunk": s.drop_chunk_chars,
        "ocr_lang": s.ocr_lang, "ocr_dpi": s.ocr_dpi, "ocr_conf": s.ocr_min_confidence,
        "vision": s.enable_vision_captions and s.vision_model,
    }
    return hashlib.sha256(json.dumps(relevant, sort_keys=True).encode()).hexdigest()[:16]


class ChunkCache:
    def __init__(self, directory: Optional[Path] = None):
        self.dir = directory or get_settings().processed_dir
        self.dir.mkdir(parents=True, exist_ok=True)

    def _path(self, file_hash: str) -> Path:
        return self.dir / f"{file_hash}.json"

    def load(self, file_hash: str) -> Optional[tuple[list[Document], list[str]]]:
        """Returns (chunks, warnings) or None on miss / stale / corrupt entry."""
        p = self._path(file_hash)
        if not p.exists():
            return None
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            logger.warning("Corrupt cache %s (%s) — will re-parse", p.name, e)
            return None
        if data.get("signature") != pipeline_signature():
            logger.info("Cache %s is stale (settings changed) — will re-parse", p.name[:12])
            return None
        chunks = [Document(page_content=c["page_content"], metadata=c["metadata"])
                  for c in data["chunks"]]
        return chunks, data.get("warnings", [])

    def save(self, file_hash: str, chunks: list[Document], warnings: list[str],
             source_name: str) -> Path:
        payload = {
            "file_hash": file_hash,
            "signature": pipeline_signature(),
            "source_name": source_name,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "warnings": warnings,
            "chunk_count": len(chunks),
            "chunks": [{"page_content": c.page_content, "metadata": c.metadata} for c in chunks],
        }
        target = self._path(file_hash)
        # atomic write: a crash mid-write never leaves a half-written cache file
        fd, tmp = tempfile.mkstemp(dir=self.dir, prefix=".tmp_", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False)
            os.replace(tmp, target)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        return target

    def delete(self, file_hash: str) -> None:
        self._path(file_hash).unlink(missing_ok=True)

    def exists(self, file_hash: str) -> bool:
        return self._path(file_hash).exists()