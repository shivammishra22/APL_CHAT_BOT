"""Clean raw table cells and render them as Markdown (LLMs read Markdown tables well)."""
import re
from typing import Optional, Sequence

_WS = re.compile(r"\s+")


def _clean_cell(cell: Optional[object]) -> str:
    if cell is None:
        return ""
    text = _WS.sub(" ", str(cell)).strip()
    return text.replace("|", "\\|")


def clean_rows(rows: Sequence[Sequence[Optional[object]]], drop_empty_cols: bool = True) -> list[list[str]]:
    """Normalise cells, drop fully-empty rows (and optionally columns), pad ragged rows."""
    cleaned = [[_clean_cell(c) for c in row] for row in rows if row]
    cleaned = [r for r in cleaned if any(c for c in r)]
    if not cleaned:
        return []
    width = max(len(r) for r in cleaned)
    cleaned = [r + [""] * (width - len(r)) for r in cleaned]
    if not drop_empty_cols:
        return cleaned
    keep = [j for j in range(width) if any(r[j] for r in cleaned)]
    return [[r[j] for j in keep] for r in cleaned]


def make_header(first_row: list[str]) -> list[str]:
    """Fill blank header cells and de-duplicate names (Qty, Qty -> Qty, Qty_2)."""
    header, seen = [], {}
    for j, h in enumerate(first_row):
        name = h or f"Column_{j + 1}"
        seen[name] = seen.get(name, 0) + 1
        header.append(name if seen[name] == 1 else f"{name}_{seen[name]}")
    return header


def rows_to_markdown(header: list[str], body: list[list[str]]) -> str:
    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join("---" for _ in header) + " |",
    ]
    lines += ["| " + " | ".join(r) + " |" for r in body]
    return "\n".join(lines)


def table_to_markdown(rows: Sequence[Sequence[Optional[object]]]) -> Optional[tuple[str, list[str], int]]:
    """Returns (markdown, header, body_row_count) or None if the table is empty/trivial."""
    cleaned = clean_rows(rows)
    if len(cleaned) < 2 or len(cleaned[0]) < 2:   # need header + 1 row, >= 2 columns
        return None
    header = make_header(cleaned[0])
    body = cleaned[1:]
    return rows_to_markdown(header, body), header, len(body)
