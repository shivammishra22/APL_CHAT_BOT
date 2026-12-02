"""Parse + chunk + tag every file in data/ and show the result (no DB needed)."""
import argparse
import statistics
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings  # noqa: E402
from app.parsers import SUPPORTED_EXTENSIONS  # noqa: E402
from app.processing import process_file  # noqa: E402

_SHOW_KEYS = ("department", "content_type", "extraction", "page", "section",
              "row_start", "row_end", "chunk_index", "chunk_total")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path", nargs="?", default=None)
    ap.add_argument("--show", type=int, default=3, help="chunks to print per file")
    ap.add_argument("--chars", type=int, default=300)
    args = ap.parse_args()

    s = get_settings()
    files = [Path(args.path)] if args.path else sorted(
        p for p in s.data_dir.rglob("*") if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS)

    all_sizes, per_dept, failed = [], Counter(), 0
    for f in files:
        print("=" * 90 + f"\n{f}")
        try:
            docs, ids, warnings = process_file(f)
        except Exception as e:
            failed += 1
            print(f"  FAILED: {e}")
            continue
        assert len(set(ids)) == len(ids), "duplicate chunk ids!"
        sizes = [len(d.page_content) for d in docs]
        all_sizes += sizes
        per_dept[docs[0].metadata["department"] if docs else "?"] += len(docs)
        types = Counter(d.metadata["content_type"] for d in docs)
        print(f"  chunks={len(docs)} types={dict(types)} "
              f"size min/avg/max={min(sizes, default=0)}/{int(statistics.mean(sizes or [0]))}/{max(sizes, default=0)}")
        for w in warnings:
            print(f"  ! {w}")
        for d in docs[: args.show]:
            meta = {k: d.metadata[k] for k in _SHOW_KEYS if k in d.metadata}
            print(f"  --- {meta}")
            print("      " + d.page_content[: args.chars].replace("\n", "\n      "))
    print("=" * 90)
    print(f"Files: {len(files)}  failed: {failed}  total chunks: {len(all_sizes)}  per department: {dict(per_dept)}")


if __name__ == "__main__":
    main()