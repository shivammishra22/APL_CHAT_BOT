"""
CLI for ingestion.

  python -m app.ingest                       # ingest all departments (skips unchanged files)
  python -m app.ingest --department HR       # one department
  python -m app.ingest --path data/HR/x.pdf  # specific file(s)
  python -m app.ingest --force               # re-process everything (after changing chunk settings)
  python -m app.ingest --status              # show registry status, no ingestion
"""
import argparse
import json
import sys
from pathlib import Path

from app.logging_config import setup_logging


def main() -> int:
    ap = argparse.ArgumentParser(description="Ingest company documents into pgvector")
    ap.add_argument("--department", "-d", help="only this department folder")
    ap.add_argument("--path", "-p", action="append", help="specific file (repeatable)")
    ap.add_argument("--force", action="store_true", help="ignore registry + cache, re-process")
    ap.add_argument("--no-prune", action="store_true", help="keep vectors of files deleted from disk")
    ap.add_argument("--status", action="store_true", help="print registry status and exit")
    ap.add_argument("--json", action="store_true", help="print full JSON report")
    args = ap.parse_args()

    setup_logging()
    from app.db.registry import FileRegistry
    from app.ingestion.pipeline import IngestionBusyError, IngestionPipeline

    if args.status:
        reg = FileRegistry()
        reg.ensure_schema()
        print(f"{'DEPARTMENT':<16}{'STATUS':<12}{'FILES':>7}{'CHUNKS':>9}")
        for r in reg.stats():
            print(f"{r['department']:<16}{r['status']:<12}{r['files']:>7}{r['chunks']:>9}")
        for rec in reg.list_files():
            if rec.status != "processed":
                print(f"  ! {rec.file_path}: {rec.status} {rec.error_message or ''}")
        return 0

    try:
        report = IngestionPipeline().run(
            department=args.department,
            paths=[Path(p) for p in args.path] if args.path else None,
            force=args.force,
            prune=not args.no_prune,
        )
    except IngestionBusyError as e:
        print(f"ERROR: {e}")
        return 2

    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print("\n" + "-" * 70)
        for o in report.outcomes:
            mark = {"ok": "[OK]  ", "skipped": "[SKIP]", "failed": "[FAIL]"}[o.status]
            extra = " (cache)" if o.cache_hit else ""
            print(f" {mark} {o.file_path:<45} {o.action:<12} {o.chunks:>4} chunks{extra}")
            if o.error:
                print(f"     error: {o.error}")
        for p in report.pruned:
            print(f" - {p:<45} removed (file deleted from disk)")
        print("-" * 70)
        print(json.dumps(report.summary(), indent=2))
    return 1 if report.failed else 0


if __name__ == "__main__":
    sys.exit(main())
    