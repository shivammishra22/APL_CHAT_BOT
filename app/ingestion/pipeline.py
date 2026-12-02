"""
Ingestion pipeline:  scan -> hash -> registry decision -> (cache | parse+chunk) -> tag -> embed -> store

Per-file decision (see app/db/registry.py):
  SKIP         same path, same content, already processed   -> nothing (no parsing, no embedding)
  REUSE_CACHE  identical content already processed elsewhere -> chunks loaded from storage/processed
  NEW / RETRY  -> parse + chunk (cache written) -> embed
  REINDEX      file edited -> embed new version FIRST, then delete old vectors (no downtime)

Files removed from data/ are pruned from pgvector + registry (and their cache, if unused).
A Postgres advisory lock ensures only one ingestion runs at a time (safe with cron + API).
"""
import contextlib
import logging
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Optional, Protocol

from langchain_core.documents import Document
from sqlalchemy import text

from app.config import get_settings
from app.db.registry import FileRegistry, IngestAction
from app.ingestion.cache import ChunkCache
from app.parsers import SUPPORTED_EXTENSIONS, parse_file
from app.processing.chunker import chunk_elements
from app.processing.metadata import FileContext, tag_chunks
from app.utils.files import compute_file_hash, to_relative_key

logger = logging.getLogger(__name__)

_LOCK_KEY = 784512001  # arbitrary constant id for pg_advisory_lock


class IngestionBusyError(RuntimeError):
    pass


class EmptyDocumentError(ValueError):
    pass


# ------------------------------------------------------------------ vector writer
class VectorWriter(Protocol):
    def add(self, docs: list[Document], ids: list[str]) -> None: ...
    def delete(self, ids: list[str]) -> None: ...


class PGVectorWriter:
    def add(self, docs: list[Document], ids: list[str]) -> None:
        from app.db.vectorstore import add_documents
        add_documents(docs, ids, batch_size=get_settings().embed_batch_size)

    def delete(self, ids: list[str]) -> None:
        from app.db.vectorstore import delete_by_ids
        delete_by_ids(ids)


@contextlib.contextmanager
def pg_ingestion_lock():
    from app.db.session import get_engine
    with get_engine().connect() as conn:
        got = conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": _LOCK_KEY}).scalar()
        if not got:
            raise IngestionBusyError("Another ingestion is already running")
        try:
            yield
        finally:
            conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": _LOCK_KEY})
            conn.commit()


# ------------------------------------------------------------------ reports
@dataclass
class FileOutcome:
    file_path: str
    action: str
    status: str                 # ok | skipped | failed
    chunks: int = 0
    cache_hit: bool = False
    seconds: float = 0.0
    error: Optional[str] = None
    warnings: list[str] = field(default_factory=list)


@dataclass
class IngestReport:
    started_at: str
    finished_at: str = ""
    outcomes: list[FileOutcome] = field(default_factory=list)
    pruned: list[str] = field(default_factory=list)

    @property
    def failed(self) -> list[FileOutcome]:
        return [o for o in self.outcomes if o.status == "failed"]

    def summary(self) -> dict:
        count = lambda st: sum(1 for o in self.outcomes if o.status == st)  # noqa: E731
        return {
            "files_seen": len(self.outcomes),
            "processed": count("ok"),
            "skipped": count("skipped"),
            "failed": count("failed"),
            "from_cache": sum(1 for o in self.outcomes if o.cache_hit),
            "chunks_written": sum(o.chunks for o in self.outcomes if o.status == "ok"),
            "pruned": len(self.pruned),
            "started_at": self.started_at,
            "finished_at": self.finished_at,
        }

    def to_dict(self) -> dict:
        return {"summary": self.summary(), "files": [asdict(o) for o in self.outcomes],
                "pruned": self.pruned}


# ------------------------------------------------------------------ pipeline
def _is_candidate(p: Path) -> bool:
    name = p.name
    return (p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS
            and not name.startswith((".", "~$", "_tmp")))      # hidden / Office lock files


class IngestionPipeline:
    def __init__(self, registry=None, vectors: Optional[VectorWriter] = None,
                 cache: Optional[ChunkCache] = None,
                 lock: Callable[[], contextlib.AbstractContextManager] = pg_ingestion_lock):
        self.settings = get_settings()
        self.registry = registry or FileRegistry()
        self.vectors = vectors or PGVectorWriter()
        self.cache = cache or ChunkCache()
        self.lock = lock

    # ---------- discovery ----------
    def discover(self, department: Optional[str] = None) -> list[Path]:
        root = self.settings.data_dir
        depts = [department] if department else self.settings.departments
        files: list[Path] = []
        for d in depts:
            folder = root / d
            if folder.is_dir():
                files += sorted(p for p in folder.rglob("*") if _is_candidate(p))
            else:
                logger.warning("Department folder missing: %s", folder)
        return files

    # ---------- single file ----------
    def ingest_file(self, path: Path, force: bool = False) -> FileOutcome:
        t0 = time.perf_counter()
        path = Path(path)
        key = to_relative_key(path)

        size_mb = path.stat().st_size / (1024 * 1024)
        if size_mb > self.settings.max_file_size_mb:
            return FileOutcome(key, "rejected", "failed",
                               error=f"File too large ({size_mb:.0f} MB > {self.settings.max_file_size_mb} MB)")

        file_hash = compute_file_hash(path)
        action, record = self.registry.decide(key, file_hash)
        if action == IngestAction.SKIP and force:
            action = IngestAction.REINDEX
        if action == IngestAction.SKIP:
            return FileOutcome(key, action.value, "skipped", chunks=record.chunk_count,
                               seconds=round(time.perf_counter() - t0, 2))

        old_ids = list(record.chunk_ids) if record and record.file_path == key else []
        ctx = FileContext.from_path(path, file_hash)
        self.registry.upsert_pending(key, ctx.file_name, file_hash, ctx.department, ctx.file_type)

        new_ids: list[str] = []
        cache_hit = False
        try:
            cached = None if force else self.cache.load(file_hash)
            if cached:
                chunks, warnings = cached
                cache_hit = True
                logger.info("%s: %d chunks loaded from cache (%s)", key, len(chunks), action.value)
            else:
                result = parse_file(path)
                chunks = chunk_elements(result.documents)
                warnings = result.warnings
                self.cache.save(file_hash, chunks, warnings, source_name=path.name)

            if not chunks:
                raise EmptyDocumentError("No extractable content (blank or unreadable file)")

            docs, new_ids = tag_chunks(chunks, ctx)
            self.vectors.add(docs, new_ids)                      # 1) new version live
            stale = [i for i in old_ids if i not in set(new_ids)]
            if stale:
                self.vectors.delete(stale)                       # 2) old version removed
            self.registry.mark_processed(key, new_ids)

            secs = round(time.perf_counter() - t0, 2)
            logger.info("OK %s [%s] %d chunks in %.1fs%s", key, action.value, len(new_ids), secs,
                        " (cache)" if cache_hit else "")
            return FileOutcome(key, action.value, "ok", len(new_ids), cache_hit, secs,
                               warnings=warnings)

        except Exception as e:
            logger.exception("FAILED %s: %s", key, e)
            self.registry.mark_failed(key, f"{type(e).__name__}: {e}")
            partial = [i for i in new_ids if i not in set(old_ids)]
            if partial:
                with contextlib.suppress(Exception):
                    self.vectors.delete(partial)
            return FileOutcome(key, action.value, "failed", cache_hit=cache_hit,
                               seconds=round(time.perf_counter() - t0, 2),
                               error=f"{type(e).__name__}: {e}")

    # ---------- delete / prune ----------
    def delete_file(self, key: str) -> bool:
        record = self.registry.get_by_path(key)
        if not record:
            return False
        self.vectors.delete(list(record.chunk_ids))
        self.registry.delete(key)
        if not self.registry.get_processed_by_hash(record.file_hash):
            self.cache.delete(record.file_hash)      # no other file uses this content
        logger.info("Removed %s (%d vectors)", key, len(record.chunk_ids))
        return True

    def prune_missing(self, present: set[str], department: Optional[str] = None) -> list[str]:
        known = self.registry.all_paths()
        if department:
            known = {k for k in known if k.startswith(f"{department}/")}
        removed = sorted(known - present)
        for key in removed:
            self.delete_file(key)
        return removed

    # ---------- full run ----------
    def run(self, department: Optional[str] = None, paths: Optional[Iterable[Path]] = None,
            force: bool = False, prune: bool = True) -> IngestReport:
        report = IngestReport(started_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
        with self.lock():
            self.registry.ensure_schema()
            files = [Path(p) for p in paths] if paths else self.discover(department)
            logger.info("Ingestion started: %d files%s", len(files),
                        f" in {department}" if department else "")

            for i, f in enumerate(files, 1):
                logger.debug("[%d/%d] %s", i, len(files), f)
                report.outcomes.append(self.ingest_file(f, force=force))

            if prune and not paths:
                present = {to_relative_key(f) for f in files}
                report.pruned = self.prune_missing(present, department)

        report.finished_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        logger.info("Ingestion finished: %s", report.summary())
        return report