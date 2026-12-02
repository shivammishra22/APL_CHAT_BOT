"""Create the data and storage directory layout. Safe to run multiple times."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings  # noqa: E402


def main() -> None:
    s = get_settings()
    dirs = [s.data_dir / d for d in s.departments] + [s.processed_dir, s.logs_dir]
    for d in dirs:
        d.mkdir(parents=True, exist_ok=True)
        print(f"[ok] {d.resolve()}")

    for pkg in ["app/db", "app/parsers", "app/processing", "app/ingestion", "app/rag", "app/api"]:
        p = Path(pkg)
        p.mkdir(parents=True, exist_ok=True)
        (p / "__init__.py").touch(exist_ok=True)
    print("Directory setup complete.")


if __name__ == "__main__":
    main()