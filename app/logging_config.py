"""Logging setup: console + rotating file in storage/logs/ (file always keeps INFO+)."""
import logging
import logging.handlers
from typing import Optional

from app.config import get_settings

_CONFIGURED = False


def setup_logging(console_level: Optional[str] = None) -> None:
    global _CONFIGURED
    if _CONFIGURED:
        return
    s = get_settings()
    s.logs_dir.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s | %(levelname)-7s | %(name)s | %(message)s")

    console = logging.StreamHandler()
    console.setFormatter(fmt)
    console.setLevel((console_level or s.log_level).upper())

    file_handler = logging.handlers.RotatingFileHandler(
        s.logs_dir / "app.log", maxBytes=10 * 1024 * 1024, backupCount=5, encoding="utf-8")
    file_handler.setFormatter(fmt)
    file_handler.setLevel(s.log_level.upper())

    root = logging.getLogger()
    root.setLevel(logging.DEBUG if s.log_level.upper() == "DEBUG" else logging.INFO)
    root.addHandler(console)
    root.addHandler(file_handler)
    for noisy in ("httpx", "httpcore", "urllib3", "pdfminer", "multipart"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    _CONFIGURED = True