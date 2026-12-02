"""Centralised configuration loaded from environment / .env file."""
from functools import lru_cache
from pathlib import Path
from typing import Optional

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # ---------- App ----------
    app_env: str = "local"
    log_level: str = "INFO"
    data_dir: Path = Path("./data")
    storage_dir: Path = Path("./storage")
    departments: list[str] = Field(default_factory=lambda: ["IT", "HR", "Plant_Quantity", "Product"])

    # ---------- Postgres ----------
    postgres_user: str = "rag_user"
    postgres_password: str = "change_me"
    postgres_db: str = "rag_db"
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    vector_collection: str = "company_docs"

    # ---------- Ollama ----------
    ollama_base_url: str = "http://localhost:11434"
    embedding_model: str = "nomic-embed-text"
    llm_model: str = "llama3.1:8b"
    llm_temperature: float = 0.1
    llm_num_ctx: int = 8192

    # ---------- Parsing (Step 3) ----------
    tesseract_cmd: Optional[str] = None
    ocr_lang: str = "eng"
    ocr_dpi: int = 300
    ocr_min_confidence: float = 40.0
    min_text_chars_per_page: int = 30
    min_image_px: int = 150
    csv_rows_per_element: int = 500
    enable_vision_captions: bool = False
    vision_model: str = "llama3.2-vision:11b"

    # ---------- Chunking (Step 4) ----------
    chunk_size: int = 1000
    chunk_overlap: int = 150
    table_rows_per_chunk: int = 20
    csv_rows_per_chunk: int = 25
    min_chunk_chars: int = 200
    drop_chunk_chars: int = 20

    # ---------- Ingestion (Step 5) ----------
    embed_batch_size: int = 64
    max_file_size_mb: int = 200

    # ---------- Retrieval (Step 6) ----------
    top_k: int = 5
    fetch_k: int = 20
    mmr_lambda: float = 0.6
    max_context_chars: int = 12000

    # ---------- API (Step 7) ----------
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    api_key: Optional[str] = None
    cors_origins: list[str] = Field(default_factory=lambda: ["*"])

        # ---------- Ingestion (Step 8) ----------
    embed_batch_size: int = 64
    max_file_size_mb: int = 200
    watch_enabled: bool = True          # auto-ingest files dropped into data/<Department>/
    watch_interval_s: int = 30

    @field_validator("departments", "cors_origins", mode="before")
    @classmethod
    def split_csv(cls, v):
        if isinstance(v, str):
            return [d.strip() for d in v.split(",") if d.strip()]
        return v

    # ---------- Derived ----------
    @property
    def processed_dir(self) -> Path:
        return self.storage_dir / "processed"

    @property
    def logs_dir(self) -> Path:
        return self.storage_dir / "logs"

    @property
    def sqlalchemy_url(self) -> str:
        return (
            f"postgresql+psycopg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()