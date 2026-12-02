"""Single shared SQLAlchemy engine (connection pool) for the whole app."""
from functools import lru_cache

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from app.config import get_settings


@lru_cache
def get_engine() -> Engine:
    s = get_settings()
    return create_engine(
        s.sqlalchemy_url,
        pool_size=5,
        max_overflow=10,
        pool_pre_ping=True,   # drop dead connections automatically
        pool_recycle=1800,    # recycle every 30 min
    )


def check_db() -> dict:
    """Health check: connectivity + pgvector extension."""
    with get_engine().connect() as conn:
        conn.execute(text("SELECT 1"))
        ext = conn.execute(
            text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
        ).scalar()
    return {"database": "ok", "pgvector_version": ext}
