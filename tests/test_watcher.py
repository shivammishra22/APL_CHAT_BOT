"""
Folder-watcher tests (no Postgres / Ollama). Run: pytest -q tests/test_watcher.py
"""
import contextlib
import os

import pytest

from app.config import get_settings
from app.ingestion.cache import ChunkCache
from app.ingestion.pipeline import IngestionPipeline
from app.ingestion.watcher import FolderWatcher
from tests.test_pipeline import FakeRegistry, FakeVectors


@pytest.fixture
def env(tmp_path, monkeypatch):
    data = tmp_path / "data"
    for d in get_settings().departments:
        (data / d).mkdir(parents=True)
    monkeypatch.setattr(get_settings(), "data_dir", data)
    reg, vec = FakeRegistry(), FakeVectors()
    pipe = IngestionPipeline(registry=reg, vectors=vec, cache=ChunkCache(tmp_path / "cache"),
                             lock=contextlib.nullcontext)
    return data, FolderWatcher(pipe, interval_s=1), reg, vec


def _write(path, rows):
    path.write_text("Rule,Value\n" + "".join(f"rule{i},{i}\n" for i in range(rows)))


def test_new_file_ingested_after_it_is_stable(env):
    data, w, reg, vec = env
    _write(data / "HR" / "password_policy.csv", 3)
    assert w.tick() is None                       # 1st scan: seen, waiting to be stable
    out = w.tick()                                # 2nd scan: unchanged -> ingested
    assert out["ingested"] == ["HR/password_policy.csv"]
    assert reg.rows["HR/password_policy.csv"].status == "processed" and vec.store
    assert w.tick() is None                       # nothing new afterwards


def test_file_still_copying_waits(env):
    data, w, reg, vec = env
    f = data / "IT" / "big.csv"
    _write(f, 3)
    w.tick()
    _write(f, 50)                                 # size changed between scans (still copying)
    assert w.tick() is None and not reg.rows
    assert w.tick()["ingested"] == ["IT/big.csv"]


def test_edit_and_delete(env):
    data, w, reg, vec = env
    f = data / "Product" / "prices.csv"
    _write(f, 3)
    w.tick(); w.tick()
    _write(f, 10)
    os.utime(f, ns=(f.stat().st_atime_ns, f.stat().st_mtime_ns + 5_000_000_000))
    w.tick()
    assert w.tick()["ingested"] == ["Product/prices.csv"]          # re-indexed
    f.unlink()
    assert w.tick()["removed"] == ["Product/prices.csv"]
    assert not reg.rows and not vec.store


def test_office_temp_files_ignored(env):
    data, w, reg, vec = env
    (data / "HR" / "~$policy.docx").write_bytes(b"lock")
    w.tick()
    assert w.tick() is None and not reg.rows