"""Tiny in-memory job tracker for background ingestion (single API process).
For multiple API replicas, move this to Postgres/Redis; the advisory lock already
prevents two ingestions from running at the same time."""
import threading
import uuid
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Optional

_MAX_JOBS = 200


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class JobStore:
    def __init__(self):
        self._jobs: "OrderedDict[str, dict]" = OrderedDict()
        self._lock = threading.Lock()

    def create(self, kind: str, detail: Optional[str] = None) -> dict:
        job = {"job_id": uuid.uuid4().hex[:12], "kind": kind, "status": "queued",
               "created_at": _now(), "finished_at": None, "detail": detail,
               "summary": None, "files": None}
        with self._lock:
            self._jobs[job["job_id"]] = job
            while len(self._jobs) > _MAX_JOBS:
                self._jobs.popitem(last=False)
        return job

    def update(self, job_id: str, **fields) -> None:
        with self._lock:
            if job_id in self._jobs:
                if fields.get("status") in ("done", "failed", "busy"):
                    fields.setdefault("finished_at", _now())
                self._jobs[job_id].update(fields)

    def get(self, job_id: str) -> Optional[dict]:
        with self._lock:
            j = self._jobs.get(job_id)
            return dict(j) if j else None

    def list(self, limit: int = 20) -> list[dict]:
        with self._lock:
            return [dict(j) for j in list(self._jobs.values())[-limit:]][::-1]


job_store = JobStore()