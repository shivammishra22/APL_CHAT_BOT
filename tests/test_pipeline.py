"""
Pipeline logic tests with in-memory fakes (no Postgres / Ollama needed).
Run:  pytest -q tests/test_pipeline.py
"""
import contextlib
import shutil
from pathlib import Path

import pandas as pd
import pytest

from app.config import get_settings
from app.db.registry import FileRecord, FileStatus, IngestAction
from app.ingestion.cache import ChunkCache
from app.ingestion.pipeline import IngestionPipeline


class FakeRegistry:
    """Same decision rules as FileRegistry, stored in a dict."""

    def __init__(self):
        self.rows: dict[str, FileRecord] = {}

    def ensure_schema(self): ...

    def get_by_path(self, p):
        return self.rows.get(p)

    def get_processed_by_hash(self, h, exclude_path=None):
        return next((r for r in self.rows.values() if r.file_hash == h
                     and r.status == FileStatus.PROCESSED and r.file_path != exclude_path), None)

    def all_paths(self):
        return set(self.rows)

    def decide(self, p, h):
        ex = self.rows.get(p)
        if ex:
            if ex.file_hash == h:
                return (IngestAction.SKIP if ex.status == FileStatus.PROCESSED else IngestAction.RETRY), ex
            return IngestAction.REINDEX, ex
        twin = self.get_processed_by_hash(h, exclude_path=p)
        return (IngestAction.REUSE_CACHE, twin) if twin else (IngestAction.NEW, None)

    def upsert_pending(self, p, n, h, d, t):
        old = self.rows.get(p)
        self.rows[p] = FileRecord(0, p, n, h, d, t, old.chunk_count if old else 0, "pending", None,
                                  list(old.chunk_ids) if old else [])

    def mark_processed(self, p, ids):
        r = self.rows[p]
        r.status, r.chunk_ids, r.chunk_count = "processed", list(ids), len(ids)

    def mark_failed(self, p, e):
        self.rows[p].status, self.rows[p].error_message = "failed", e

    def delete(self, p):
        self.rows.pop(p, None)


class FakeVectors:
    def __init__(self):
        self.store: dict[str, object] = {}
        self.fail_next = False

    def add(self, docs, ids):
        if self.fail_next:
            self.fail_next = False
            raise ConnectionError("ollama down")
        self.store.update(zip(ids, docs))

    def delete(self, ids):
        for i in ids:
            self.store.pop(i, None)


@pytest.fixture
def env(tmp_path, monkeypatch):
    data = tmp_path / "data"
    for d in ("IT", "HR", "Plant_Quantity", "Product"):
        (data / d).mkdir(parents=True)
    s = get_settings()
    monkeypatch.setattr(s, "data_dir", data)
    reg, vec = FakeRegistry(), FakeVectors()
    pipe = IngestionPipeline(registry=reg, vectors=vec, cache=ChunkCache(tmp_path / "cache"),
                             lock=contextlib.nullcontext)
    return data, pipe, reg, vec


def _csv(path: Path, rows: int):
    pd.DataFrame({"Plant": [f"P{i}" for i in range(rows)], "Qty": range(rows)}).to_csv(path, index=False)


def test_new_then_skip(env):
    data, pipe, reg, vec = env
    _csv(data / "Plant_Quantity" / "a.csv", 30)
    r1 = pipe.run()
    assert r1.summary()["processed"] == 1 and len(vec.store) == 3   # summary + 2 table chunks
    r2 = pipe.run()
    assert r2.summary()["skipped"] == 1 and r2.summary()["processed"] == 0


def test_identical_copy_reuses_cache(env, monkeypatch):
    data, pipe, reg, vec = env
    _csv(data / "Plant_Quantity" / "a.csv", 10)
    pipe.run()
    shutil.copy(data / "Plant_Quantity" / "a.csv", data / "Product" / "copy.csv")

    import app.ingestion.pipeline as pl
    monkeypatch.setattr(pl, "parse_file", lambda p: pytest.fail("must not re-parse"))
    out = pipe.run()
    copy = next(o for o in out.outcomes if o.file_path == "Product/copy.csv")
    assert copy.action == "reuse_cache" and copy.cache_hit
    depts = {d.metadata["department"] for d in vec.store.values()}
    assert depts == {"Plant_Quantity", "Product"}                    # re-tagged correctly


def test_edited_file_reindexes(env):
    data, pipe, reg, vec = env
    f = data / "Plant_Quantity" / "a.csv"
    _csv(f, 10)
    pipe.run()
    old_ids = set(reg.rows["Plant_Quantity/a.csv"].chunk_ids)
    _csv(f, 60)
    out = pipe.run()
    assert out.outcomes[0].action == "reindex"
    assert not (old_ids & set(vec.store))                            # old vectors gone
    assert set(vec.store) == set(reg.rows["Plant_Quantity/a.csv"].chunk_ids)


def test_deleted_file_is_pruned(env):
    data, pipe, reg, vec = env
    f = data / "HR" / "x.csv"
    _csv(f, 5)
    pipe.run()
    f.unlink()
    out = pipe.run()
    assert out.pruned == ["HR/x.csv"] and not vec.store and not reg.rows


def test_failure_then_retry(env):
    data, pipe, reg, vec = env
    _csv(data / "IT" / "y.csv", 5)
    vec.fail_next = True
    out = pipe.run()
    assert out.summary()["failed"] == 1 and reg.rows["IT/y.csv"].status == "failed"
    out = pipe.run()
    assert out.outcomes[0].action == "retry" and out.outcomes[0].cache_hit
    assert reg.rows["IT/y.csv"].status == "processed"


def test_office_lock_files_ignored(env):
    data, pipe, reg, vec = env
    (data / "HR" / "~$report.docx").write_bytes(b"junk")
    assert pipe.discover() == []

    