"""Liveness (/health) and readiness (/ready) probes for Docker / load balancers."""
import logging

import httpx
from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.config import get_settings

logger = logging.getLogger(__name__)
router = APIRouter(tags=["health"])


@router.get("/health")
def health():
    return {"status": "ok"}


@router.get("/ready")
def ready():
    s = get_settings()
    checks, ok = {}, True
    try:
        from app.db.session import check_db
        checks["database"] = check_db()
    except Exception as e:
        ok, checks["database"] = False, f"error: {e}"
    try:
        r = httpx.get(f"{s.ollama_base_url}/api/tags", timeout=5)
        r.raise_for_status()
        names = {m["name"] for m in r.json().get("models", [])}
        def has(model: str) -> bool:
            return model in names or f"{model}:latest" in names
        checks["ollama"] = {"embedding_model": has(s.embedding_model), "llm_model": has(s.llm_model)}
        if not all(checks["ollama"].values()):
            ok = False
            checks["ollama"]["hint"] = f"run: ollama pull {s.llm_model} && ollama pull {s.embedding_model}"
    except Exception as e:
        ok, checks["ollama"] = False, f"error: {e}"
    return JSONResponse({"status": "ready" if ok else "not_ready", "checks": checks},
                        status_code=200 if ok else 503)