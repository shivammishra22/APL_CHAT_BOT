"""Request / response models for the HTTP API."""
from typing import Literal, Optional

from pydantic import BaseModel, Field


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=8000)


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    department: Optional[str] = Field(None, description="IT | HR | Plant_Quantity | Product; empty = auto")
    history: list[ChatMessage] = Field(default_factory=list, max_length=20)
    content_types: Optional[list[Literal["text", "table", "image", "summary"]]] = None


class SourceOut(BaseModel):
    ref: int
    file_name: str
    file_path: str
    department: str
    page: Optional[int] = None
    section: Optional[str] = None
    content_type: Optional[str] = None
    rows: Optional[str] = None
    snippet: str = ""
    distance: Optional[float] = None
    cited: bool = False


class ChatResponse(BaseModel):
    answer: str
    standalone_question: str
    department: Optional[str]
    route_reason: str
    sources: list[SourceOut]
    timings: dict


class IngestRequest(BaseModel):
    department: Optional[str] = None
    force: bool = False
    prune: bool = True


class JobOut(BaseModel):
    job_id: str
    kind: str
    status: Literal["queued", "running", "done", "failed", "busy"]
    created_at: str
    finished_at: Optional[str] = None
    detail: Optional[str] = None
    summary: Optional[dict] = None
    files: Optional[list[dict]] = None


class FileOut(BaseModel):
    file_path: str
    file_name: str
    department: str
    file_type: str
    status: str
    chunk_count: int
    error_message: Optional[str] = None