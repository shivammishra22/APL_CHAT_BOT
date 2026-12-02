"""
Auto-ingestion: watches data/<Department>/ and ingests new, changed and deleted files
without anyone running `python -m app.ingest`.

- Polling (not OS file events): works the same on Windows, Linux and Docker bind mounts,
  where file-system events are often not delivered.
- A file is ingested only after its size + modified-time stayed the same for one full
  interval, so a large PDF that is still being copied is never parsed half-written.
- On startup every file is checked once: anything added while the app was down is picked up
  (unchanged files are skipped by hash, so this is cheap).
- Uses the same pipeline + Postgres lock as the CLI/API, so it never runs twice in parallel.
"""
import logging
import threading
from pathlib import Path
from typing import Optional

from app.config import get_settings
from app.ingestion.pipeline import IngestionBusyError, _is_candidate
from app.utils.files import to_relative_key

logger = logging.getLogger(__name__)

Signature = tuple[int, int]          # (size, mtime_ns)


class FolderWatcher:
    def __init__(self, pipeline, interval_s: Optional[int] = None):
        s = get_settings()
        self.pipeline = pipeline
        self.interval = interval_s or s.watch_interval_s
        self._known: dict[str, Signature] = {}      # already handled
        self._pending: dict[str, Signature] = {}    # changed, waiting to be stable
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    # ---------------------------------------------------------------- scanning
    def _snapshot(self) -> dict[str, tuple[Path, Signature]]:
        s = get_settings()
        snap = {}
        for dept in s.departments:
            folder = s.data_dir / dept
            if not folder.is_dir():
                continue
            for p in folder.rglob("*"):
                try:
                    if _is_candidate(p):
                        st = p.stat()
                        snap[to_relative_key(p)] = (p, (st.st_size, st.st_mtime_ns))
                except OSError:          # file vanished / locked while scanning
                    continue
        return snap

    def tick(self) -> Optional[dict]:
        """One scan. Returns a small summary when something was ingested/removed."""
        snap = self._snapshot()
        ready: list[tuple[str, Path, Signature]] = []
        for key, (path, sig) in snap.items():
            if self._known.get(key) == sig:
                self._pending.pop(key, None)
            elif self._pending.get(key) == sig:
                ready.append((key, path, sig))          # unchanged for one interval -> stable
            else:
                self._pending[key] = sig                # new/changed -> wait one more tick
        removed = [k for k in self._known if k not in snap]
        for k in list(self._pending):
            if k not in snap:
                self._pending.pop(k)

        if not ready and not removed:
            return None

        try:
            summary = {"ingested": [], "failed": [], "removed": []}
            if ready:
                logger.info("Watcher: %d new/changed file(s): %s", len(ready),
                            ", ".join(k for k, _, _ in ready[:5]) + (" ..." if len(ready) > 5 else ""))
                report = self.pipeline.run(paths=[p for _, p, _ in ready], prune=False)
                for o in report.outcomes:
                    if o.status == "failed":
                        summary["failed"].append(f"{o.file_path}: {o.error}")
                    elif o.status == "ok":
                        summary["ingested"].append(o.file_path)
            if removed:
                with self.pipeline.lock():
                    for k in removed:
                        self.pipeline.delete_file(k)
                summary["removed"] = removed
        except IngestionBusyError:
            logger.info("Watcher: another ingestion is running — will retry next scan")
            return None
        except Exception:
            logger.exception("Watcher: ingestion error — will retry next scan")
            return None

        # mark as handled (failed files too: they are retried when the file changes,
        # on restart, or with `python -m app.ingest` — avoids a retry loop every 30 s)
        for key, _, sig in ready:
            self._known[key] = sig
            self._pending.pop(key, None)
        for k in removed:
            self._known.pop(k, None)

        for f in summary["failed"]:
            logger.warning("Watcher: FAILED %s", f)
        if summary["ingested"] or summary["removed"]:
            logger.info("Watcher: ingested=%d removed=%d failed=%d", len(summary["ingested"]),
                        len(summary["removed"]), len(summary["failed"]))
        return summary

    # ---------------------------------------------------------------- thread
    def _loop(self) -> None:
        logger.info("Watcher started: scanning %s every %ds", get_settings().data_dir, self.interval)
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:
                logger.exception("Watcher scan failed")
            self._stop.wait(self.interval)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="folder-watcher", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=10)