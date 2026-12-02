"""
CSV parser (pandas, not LangChain's CSVLoader: CSVLoader makes 1 doc per row with no header
context, which retrieves badly).
- Auto-detects delimiter and encoding
- 1 SUMMARY element: columns, types, row count, sample values (answers "what columns...")
- TABLE elements of CSV_ROWS_PER_ELEMENT rows (Step 4 splits them further, repeating headers)
"""
import csv
import logging
from pathlib import Path

import pandas as pd

from app.config import get_settings
from app.parsers.base import BaseParser, ContentType, ParseResult, make_element
from app.parsers.table_utils import clean_rows, make_header, rows_to_markdown

logger = logging.getLogger(__name__)
_ENCODINGS = ("utf-8-sig", "utf-8", "cp1252", "latin-1")


def _read_csv(path: Path) -> pd.DataFrame:
    last_err = None
    for enc in _ENCODINGS:
        try:
            with open(path, "r", encoding=enc, newline="") as f:
                sample = f.read(64 * 1024)
            try:
                sep = csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
            except csv.Error:
                sep = ","
            return pd.read_csv(path, sep=sep, encoding=enc, dtype=str,
                               keep_default_na=False, on_bad_lines="warn")
        except (UnicodeDecodeError, pd.errors.ParserError) as e:
            last_err = e
    raise ValueError(f"Could not read CSV: {last_err}")


class CSVParser(BaseParser):
    file_type = "csv"

    def parse(self, path: Path) -> ParseResult:
        s = get_settings()
        df = _read_csv(path)
        df = df.loc[:, ~df.columns.astype(str).str.startswith("Unnamed")]  # index junk
        if df.empty:
            return ParseResult([], "csv", None, ["empty CSV"])

        header = make_header([str(c).strip() for c in df.columns])
        rows = [r[: len(header)] for r in clean_rows(df.values.tolist(), drop_empty_cols=False)]

        docs = [self._summary(path, df, header)]
        step = s.csv_rows_per_element
        for start in range(0, len(rows), step):
            block = rows[start:start + step]
            docs.append(make_element(
                rows_to_markdown(header, block), source=path, file_type=self.file_type,
                content_type=ContentType.TABLE, table_columns=header,
                row_start=start + 1, row_end=start + len(block), table_rows=len(block),
            ))
        return ParseResult(self._index(docs), "csv", None, [])

    def _summary(self, path: Path, df: pd.DataFrame, header: list[str]):
        lines = [f"Dataset: {path.stem}", f"Total rows: {len(df)}", f"Columns ({len(header)}):"]
        for name, col in zip(header, df.columns):
            series = df[col].replace("", pd.NA).dropna()
            numeric = pd.to_numeric(series, errors="coerce")
            if len(series) and numeric.notna().mean() > 0.9:
                lines.append(f"- {name} (numeric): min={numeric.min()}, max={numeric.max()}, "
                             f"sum={round(numeric.sum(), 2)}")
            else:
                samples = ", ".join(series.astype(str).unique()[:5])
                lines.append(f"- {name} (text, {series.nunique()} unique): e.g. {samples}")
        return make_element("\n".join(lines), source=path, file_type=self.file_type,
                            content_type=ContentType.SUMMARY, table_columns=header,
                            table_rows=len(df))
    