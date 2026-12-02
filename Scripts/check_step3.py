"""Parse every supported file under data/ and print what was extracted (no DB needed)."""
import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings  # noqa: E402
from app.parsers import SUPPORTED_EXTENSIONS, parse_file  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--show", type=int, default=250, help="chars of each element to print")
    ap.add_argument("path", nargs="?", default=None, help="single file (default: all of data/)")
    args = ap.parse_args()

    root = get_settings().data_dir
    files = [Path(args.path)] if args.path else sorted(
        p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS)
    if not files:
        print(f"No files found under {root.resolve()}")
        return

    ok = failed = 0
    for f in files:
        print("=" * 90 + f"\n{f}")
        try:
            res = parse_file(f)
        except Exception as e:
            failed += 1
            print(f"  FAILED: {e}")
            continue
        ok += 1
        types = Counter((d.metadata["content_type"], d.metadata["extraction"]) for d in res.documents)
        print(f"  parser={res.parser} pages={res.page_count} elements={len(res.documents)} "
              f"types={dict(types)}")
        for w in res.warnings:
            print(f"  ! {w}")
        for d in res.documents:
            m = d.metadata
            loc = f"p{m.get('page', '-')}" + (f" §{m['section']}" if m.get("section") else "")
            preview = d.page_content[: args.show].replace("\n", "\n      ")
            print(f"  [{m['element_index']}] {m['content_type']}/{m['extraction']} {loc}\n      {preview}")
    print("=" * 90 + f"\nParsed OK: {ok}   Failed: {failed}")


if __name__ == "__main__":
    main()