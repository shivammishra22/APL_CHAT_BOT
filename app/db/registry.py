"""
File registry: the 'have I already processed this file?' brain.

Decision rules (per file):
  same path + same hash + processed      -> SKIP         (nothing to do)
  same path + same hash + failed/pending -> RETRY        (try again)
  same path + different hash             -> REINDEX      (file edited: delete old vectors, re-ingest)
  new path  + hash already processed     -> REUSE_CACHE  (identical copy: reuse parsed chunks, no re-parsing)
  new path  + new hash                   -> NEW
"""
import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from sqlalchemy import text

from app.db.session import get_engine

logger = logging.getLogger(__name__)


class IngestAction(str, Enum):
    NEW = "new"
    SKIP = "skip"
    RETRY = "retry"
    REINDEX = "reindex"
    REUSE_CACHE = "reuse_cache"


class FileStatus(str, Enum):
    PENDING = "pending"
    PROCESSED = "processed"
    FAILED = "failed"


@dataclass
class FileRecord:
    id: int
    file_path: str
    file_name: str
    file_hash: str
    department: str
    file_type: str
    chunk_count: int
    status: str
    error_message: Optional[str]
    chunk_ids: list[str] = field(default_factory=list)


_COLUMNS = (
    "id, file_path, file_name, file_hash, department, file_type, "
    "chunk_count, status, error_message, COALESCE(chunk_ids, '{}') AS chunk_ids"
)


def _row_to_record(row) -> FileRecord:
    m = row._mapping
    return FileRecord(**{k: m[k] for k in FileRecord.__dataclass_fields__})


class FileRegistry:
    def __init__(self) -> None:
        self.engine = get_engine()

    # ---------- schema ----------
    def ensure_schema(self) -> None:
        """Idempotent: works even if init.sql never ran (e.g. managed Postgres on the server)."""
        ddl = [
            "CREATE EXTENSION IF NOT EXISTS vector",
            """
            CREATE TABLE IF NOT EXISTS file_registry (
                id            SERIAL PRIMARY KEY,
                file_path     TEXT NOT NULL UNIQUE,
                file_name     TEXT NOT NULL,
                file_hash     CHAR(64) NOT NULL,
                department    TEXT NOT NULL,
                file_type     TEXT NOT NULL,
                chunk_count   INTEGER DEFAULT 0,
                status        TEXT NOT NULL DEFAULT 'pending',
                error_message TEXT,
                ingested_at   TIMESTAMPTZ DEFAULT NOW(),
                updated_at    TIMESTAMPTZ DEFAULT NOW()
            )
            """,
            # chunk ids let us delete exactly this file's vectors via the public PGVector API
            "ALTER TABLE file_registry ADD COLUMN IF NOT EXISTS chunk_ids TEXT[]",
            "CREATE INDEX IF NOT EXISTS idx_registry_hash ON file_registry (file_hash)",
            "CREATE INDEX IF NOT EXISTS idx_registry_dept ON file_registry (department)",
        ]
        with self.engine.begin() as conn:
            for stmt in ddl:
                conn.execute(text(stmt))
        logger.info("file_registry schema ready")

    # ---------- reads ----------
    def get_by_path(self, file_path: str) -> Optional[FileRecord]:
        with self.engine.connect() as conn:
            row = conn.execute(
                text(f"SELECT {_COLUMNS} FROM file_registry WHERE file_path = :p"),
                {"p": file_path},
            ).first()
        return _row_to_record(row) if row else None

    def get_processed_by_hash(self, file_hash: str, exclude_path: str | None = None) -> Optional[FileRecord]:
        with self.engine.connect() as conn:
            row = conn.execute(
                text(
                    f"""SELECT {_COLUMNS} FROM file_registry
                        WHERE file_hash = :h AND status = 'processed'
                          AND (CAST(:x AS TEXT) IS NULL OR file_path <> :x)
                        LIMIT 1"""
                ),
                {"h": file_hash, "x": exclude_path},
            ).first()
        return _row_to_record(row) if row else None

    def list_files(self, department: str | None = None) -> list[FileRecord]:
        sql = f"SELECT {_COLUMNS} FROM file_registry"
        params = {}
        if department:
            sql += " WHERE department = :d"
            params["d"] = department
        sql += " ORDER BY department, file_path"
        with self.engine.connect() as conn:
            return [_row_to_record(r) for r in conn.execute(text(sql), params)]

    def all_paths(self) -> set[str]:
        with self.engine.connect() as conn:
            return {r[0] for r in conn.execute(text("SELECT file_path FROM file_registry"))}

    def stats(self) -> list[dict]:
        with self.engine.connect() as conn:
            rows = conn.execute(
                text(
                    """SELECT department, status, COUNT(*) AS files, COALESCE(SUM(chunk_count),0) AS chunks
                       FROM file_registry GROUP BY department, status ORDER BY department"""
                )
            )
            return [dict(r._mapping) for r in rows]

    # ---------- decision ----------
    def decide(self, file_path: str, file_hash: str) -> tuple[IngestAction, Optional[FileRecord]]:
        """Returns (action, related_record). related_record = existing row or the identical twin."""
        existing = self.get_by_path(file_path)
        if existing:
            if existing.file_hash == file_hash:
                if existing.status == FileStatus.PROCESSED:
                    return IngestAction.SKIP, existing
                return IngestAction.RETRY, existing
            return IngestAction.REINDEX, existing

        twin = self.get_processed_by_hash(file_hash, exclude_path=file_path)
        if twin:
            return IngestAction.REUSE_CACHE, twin
        return IngestAction.NEW, None

    # ---------- writes ----------
    def upsert_pending(self, file_path: str, file_name: str, file_hash: str,
                       department: str, file_type: str) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO file_registry (file_path, file_name, file_hash, department, file_type, status)
                    VALUES (:p, :n, :h, :d, :t, 'pending')
                    ON CONFLICT (file_path) DO UPDATE SET
                        file_name = EXCLUDED.file_name,
                        file_hash = EXCLUDED.file_hash,
                        department = EXCLUDED.department,
                        file_type = EXCLUDED.file_type,
                        status = 'pending',
                        error_message = NULL,
                        updated_at = NOW()
                    """
                ),
                {"p": file_path, "n": file_name, "h": file_hash, "d": department, "t": file_type},
            )

    def mark_processed(self, file_path: str, chunk_ids: list[str]) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    """UPDATE file_registry
                       SET status = 'processed', chunk_count = :c, chunk_ids = :ids,
                           error_message = NULL, updated_at = NOW()
                       WHERE file_path = :p"""
                ),
                {"p": file_path, "c": len(chunk_ids), "ids": chunk_ids},
            )

    def mark_failed(self, file_path: str, error: str) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    """UPDATE file_registry
                       SET status = 'failed', error_message = :e, updated_at = NOW()
                       WHERE file_path = :p"""
                ),
                {"p": file_path, "e": error[:2000]},
            )

    def delete(self, file_path: str) -> None:
        with self.engine.begin() as conn:
            conn.execute(text("DELETE FROM file_registry WHERE file_path = :p"), {"p": file_path})