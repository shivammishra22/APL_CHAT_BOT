"""Shared dependencies: singletons + API-key auth."""
import logging
import secrets
from functools import lru_cache
from typing import Optional

from fastapi import Depends, HTTPException, Security, status
from fastapi.security import APIKeyHeader

from app.config import get_settings

logger = logging.getLogger(__name__)
_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


@lru_cache
def get_rag():
    from app.rag.chain import RAGService
    return RAGService()


@lru_cache
def get_pipeline():
    from app.ingestion.pipeline import IngestionPipeline
    return IngestionPipeline()


@lru_cache
def get_registry():
    from app.db.registry import FileRegistry
    return FileRegistry()


def require_api_key(key: Optional[str] = Security(_api_key_header)) -> None:
    """If API_KEY is set in .env, every /api call must send header X-API-Key."""
    expected = get_settings().api_key
    if not expected:
        return
    if not key or not secrets.compare_digest(key, expected):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or missing API key")


Authorized = Depends(require_api_key)