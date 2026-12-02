"""
API tests with fakes (no Postgres / Ollama needed).
Run:  pytest -q tests/test_api.py
"""
import contextlib
import json

import pytest
from fastapi.testclient import TestClient

from app.api import deps
from app.config import get_settings
from app.ingestion.cache import ChunkCache
from app.ingestion.pipeline import IngestionPipeline
from app.main import create_app
from tests.test_pipeline import FakeRegistry, FakeVectors
from tests.test_rag import make_rag


class ApiFakeRegistry(FakeRegistry):
    def list_files(self, department=None):
        return [r for r in self.rows.values() if department in (None, r.department)]

    def stats(self):
        return [{"department": r.department, "status": r.status, "files": 1, "chunks": r.chunk_count}
                for r in self.rows.values()]


@pytest.fixture
def client(tmp_path, monkeypatch):
    s = get_settings()
    data = tmp_path / "data"
    for d in s.departments:
        (data / d).mkdir(parents=True)
    monkeypatch.setattr(s, "data_dir", data)
    monkeypatch.setattr(s, "storage_dir", tmp_path / "storage")
    monkeypatch.setattr(s, "api_key", "secret")

    reg = ApiFakeRegistry()
    pipe = IngestionPipeline(registry=reg, vectors=FakeVectors(),
                             cache=ChunkCache(tmp_path / "cache"), lock=contextlib.nullcontext)
    app = create_app()
    app.dependency_overrides[deps.get_rag] = lambda: make_rag("12 days of sick leave [1].")
    app.dependency_overrides[deps.get_pipeline] = lambda: pipe
    app.dependency_overrides[deps.get_registry] = lambda: reg
    monkeypatch.setattr(deps, "get_registry", lambda: reg)   # used in lifespan
    with TestClient(app) as c:
        c.headers["X-API-Key"] = "secret"
        yield c


def test_health_and_ui(client):
    assert client.get("/health").json() == {"status": "ok"}
    assert "Company Assistant" in client.get("/").text
    assert client.get("/api/config").json()["auth_required"] is True


def test_auth_required(client):
    r = client.post("/api/chat", json={"question": "hi"}, headers={"X-API-Key": "wrong"})
    assert r.status_code == 401


def test_chat_json(client):
    r = client.post("/api/chat", json={"question": "How many sick leave days?"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert "[1]" in body["answer"] and body["sources"][0]["cited"]


def test_chat_stream(client):
    with client.stream("POST", "/api/chat/stream", json={"question": "sick leave?"}) as r:
        events = [json.loads(line[6:]) for line in r.iter_lines() if line.startswith("data: ")]
    assert events[0]["type"] == "meta" and events[-1]["type"] == "done"
    assert "".join(e.get("content", "") for e in events if e["type"] == "token") == "12 days of sick leave [1]."


def test_upload_ingest_list_delete(client):
    csv = b"Plant,Qty\nPune,1200\nChennai,850\n"
    r = client.post("/api/upload", data={"department": "Plant_Quantity"},
                    files={"file": ("output oct.csv", csv, "text/csv")})
    assert r.status_code == 202, r.text
    job = client.get(f"/api/jobs/{r.json()['job_id']}").json()
    assert job["status"] == "done" and job["summary"]["processed"] == 1

    files = client.get("/api/files", params={"department": "Plant_Quantity"}).json()
    assert files[0]["file_path"] == "Plant_Quantity/output oct.csv" and files[0]["status"] == "processed"

    again = client.post("/api/upload", data={"department": "Plant_Quantity"},
                        files={"file": ("output oct.csv", csv, "text/csv")})
    assert again.status_code == 409                                  # no silent overwrite

    d = client.delete("/api/files/Plant_Quantity/output oct.csv")
    assert d.status_code == 200 and client.get("/api/files").json() == []


def test_upload_rejects_bad_input(client):
    bad_ext = client.post("/api/upload", data={"department": "HR"},
                          files={"file": ("virus.exe", b"x", "application/octet-stream")})
    bad_dept = client.post("/api/upload", data={"department": "Finance"},
                           files={"file": ("a.csv", b"a,b\n1,2", "text/csv")})
    traversal = client.delete("/api/files/../../etc/passwd")
    assert bad_ext.status_code == 400 and bad_dept.status_code == 400
    assert traversal.status_code in (400, 404)


def test_ingest_job(client):
    r = client.post("/api/ingest", json={})
    assert r.status_code == 202
    assert client.get(f"/api/jobs/{r.json()['job_id']}").json()["status"] == "done"