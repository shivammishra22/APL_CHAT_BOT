"""File helpers: hashing, relative keys, department detection."""
import hashlib
from pathlib import Path

from app.config import get_settings

_HASH_BLOCK = 1024 * 1024  # 1 MB


def compute_file_hash(path: Path) -> str:
    """SHA-256 of file *content* (renaming a file does not change it)."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(_HASH_BLOCK), b""):
            h.update(block)
    return h.hexdigest()


def to_relative_key(path: Path) -> str:
    """
    Store paths relative to DATA_DIR in POSIX form, e.g. 'HR/leave_policy.pdf'.
    This keeps registry keys identical on Windows, Linux and inside Docker.
    """
    data_dir = get_settings().data_dir.resolve()
    return path.resolve().relative_to(data_dir).as_posix()


def detect_department(path: Path) -> str:
    """The first folder under DATA_DIR is the department."""
    s = get_settings()
    rel = Path(to_relative_key(path))
    dept = rel.parts[0] if len(rel.parts) > 1 else "General"
    return dept if dept in s.departments else "General"


def detect_file_type(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".pdf":
        return "pdf"
    if ext == ".docx":
        return "docx"
    if ext == ".csv":
        return "csv"
    if ext in {".png", ".jpg", ".jpeg", ".tiff", ".bmp"}:
        return "image"
    return "unknown"