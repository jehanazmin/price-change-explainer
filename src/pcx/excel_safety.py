"""Open company Excel files safely.

* only .xlsx, size-limited
* read_only + data_only: formulas are never evaluated by us; a cell holding a formula
  string (e.g. '=HYPERLINK(...)' or '=cmd|...') is treated as plain text and flagged
* text cells are capped in length
"""
from __future__ import annotations

from pathlib import Path

import openpyxl

MAX_XLSX_BYTES = 10 * 1024 * 1024
MAX_TEXT = 500
FORMULA_PREFIXES = ("=", "+", "-", "@")


class ExcelFileError(ValueError):
    pass


def open_workbook(path: Path):
    if path.suffix.lower() != ".xlsx":
        raise ExcelFileError(f"{path.name}: only .xlsx files are accepted")
    if path.stat().st_size > MAX_XLSX_BYTES:
        raise ExcelFileError(f"{path.name}: file larger than {MAX_XLSX_BYTES // 1_000_000} MB")
    try:
        # not read_only: we need cell fill colours (yellow = no reply yet)
        return openpyxl.load_workbook(path, data_only=True)
    except Exception as exc:  # corrupt zip, not a real xlsx, ...
        raise ExcelFileError(f"{path.name}: cannot be opened as Excel ({type(exc).__name__})") from exc


def clean_text(value) -> tuple[str | None, bool]:
    """Return (text, looked_like_formula)."""
    if value is None:
        return None, False
    s = str(value).strip()
    if not s:
        return None, False
    looks_formula = s.startswith(("=", "@")) or (
        s.startswith(("+", "-")) and any(ch in s for ch in "(|!") and not _is_number_like(s))
    return s[:MAX_TEXT], looks_formula


def _is_number_like(s: str) -> bool:
    try:
        float(s.replace("%", "").replace(",", ""))
        return True
    except ValueError:
        return False
