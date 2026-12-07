"""Read the item manager's master price lists (company_files/price_lists/*.xlsx).

The 49 files are kept by hand and use four different layouts (sheet names vary too):
  A  Date | Supplier | Cur | Price | Why                         (no 'per' column)
  B  Eff. Date | Supplier Name | Origin | CCY | UOM Qty | Unit Price | chg % | Supplier remarks | Recv
     with '--- 2025 ---' separator rows
  C  Supplier | Local/OS | Effective | Cur | Per | Old Price | New Price | % | Reason (supplier) | Date rec'd
     supplier written once per block (merged cell) -> must be filled down
  D  No. | Date | Vendor | Curr | Before | After | Chg | Remarks   (no 'per' column)
Dates are real dates or text in several formats; supplier names are spelled many ways.
A yellow row = "no reply yet from supplier" (a pending quote, not a price).

Instead of four parsers, we find the header row and map each header to a standard field.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .excel_safety import clean_text, open_workbook

HEADER_MAP = {
    "date": "date", "eff. date": "date", "effective": "date",
    "supplier": "supplier", "supplier name": "supplier", "vendor": "supplier",
    "cur": "currency", "ccy": "currency", "curr": "currency",
    "price": "price", "unit price": "price", "new price": "price", "after": "price",
    "old price": "old_price", "before": "old_price",
    "per": "per", "uom qty": "per",
    "why": "remark", "supplier remarks": "remark", "reason (supplier)": "remark", "remarks": "remark",
    "recv": "received", "date rec'd": "received",
    "origin": "origin", "local/os": "origin",
    "chg %": "chg", "%": "chg", "chg": "chg",
    "no.": "no",
}
PENDING_FILL = {"00FFF2CC", "FFFFF2CC", "00FFFF00", "FFFFFF00"}
MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}


def parse_date(value) -> date | None:
    """Accepts datetime, '01-Jan-27', '01/09/2024' (day first, Malaysian usage), '2026-01-01'."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    s = str(value).strip()
    m = re.fullmatch(r"(\d{1,2})-([A-Za-z]{3})-(\d{2,4})", s)
    if m:
        y = int(m.group(3))
        return date(y + 2000 if y < 100 else y, MONTHS[m.group(2).lower()], int(m.group(1)))
    m = re.fullmatch(r"(\d{1,2})[/.](\d{1,2})[/.](\d{4})", s)
    if m:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    return None


CURRENCY_TEXT = re.compile(r"^\s*(?:(MYR|RM|USD|EUR|CNY|RMB)\s*)?([-+]?[\d,]*\.?\d+)\s*(MYR|USD|EUR|CNY|RMB)?\s*$", re.I)
PER_WORDS = {"pc": Decimal(1), "pcs": Decimal(1), "ea": Decimal(1), "each": Decimal(1), "unit": Decimal(1)}


def parse_decimal(value) -> Decimal | None:
    """Numbers, also when typed as text with a currency ('MYR 8.14', 'EUR 0.5077') or thousands commas."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return Decimal(str(value))
    s = str(value).strip()
    if s.lower() in PER_WORDS:
        return PER_WORDS[s.lower()]
    m = CURRENCY_TEXT.match(s)
    if not m:
        return None
    try:
        return Decimal(m.group(2).replace(",", ""))
    except InvalidOperation:
        return None


def text_currency(value) -> str | None:
    """'MYR 8.14' -> 'MYR' (RM -> MYR, RMB -> CNY); None for plain numbers."""
    if not isinstance(value, str):
        return None
    m = CURRENCY_TEXT.match(value)
    cur = (m.group(1) or m.group(3)) if m else None
    return {"RM": "MYR", "RMB": "CNY"}.get(cur.upper(), cur.upper()) if cur else None


@dataclass
class PriceEntry:
    material: str
    supplier_raw: str
    effective: date
    currency: str | None
    price: Decimal | None          # None for a pending quote
    per: Decimal | None            # None when the layout has no 'per' column
    remark: str | None
    received: str | None
    pending: bool
    source_file: str
    sheet: str
    row: int
    issues: list[str] = field(default_factory=list)     # real problems: a person should check them
    cleaned: list[str] = field(default_factory=list)    # formatting fixed automatically (kept for traceability)
    vendor: str | None = None      # SAP vendor number after matching
    vendor_name: str | None = None

    @property
    def source(self) -> str:
        return f"{self.source_file} / sheet '{self.sheet}' / row {self.row}"


def _find_header(ws):
    for row in ws.iter_rows(min_row=1, max_row=15):
        mapped = {}
        for cell in row:
            key = str(cell.value).strip().lower() if cell.value is not None else None
            if key in HEADER_MAP:
                mapped[cell.column] = HEADER_MAP[key]
        if {"date", "supplier", "price"} <= set(mapped.values()):
            return row[0].row, mapped
    return None, None


def material_from_filename(path: Path) -> str | None:
    m = re.match(r"PriceList_(\d+)_", path.name)
    return m.group(1) if m else None


def read_price_list(path: Path) -> tuple[list[PriceEntry], list[str]]:
    """Return (entries, file-level problems)."""
    problems: list[str] = []
    material = material_from_filename(path)
    if not material:
        return [], [f"{path.name}: file name does not contain an item number"]
    wb = open_workbook(path)
    entries: list[PriceEntry] = []
    for ws in wb.worksheets:
        hdr_row, cols = _find_header(ws)
        if hdr_row is None:
            continue
        last_supplier = None
        for row in ws.iter_rows(min_row=hdr_row + 1):
            vals = {cols[c.column]: c.value for c in row if c.column in cols}
            if all(v is None for v in vals.values()):
                continue
            if isinstance(vals.get("date"), str) and vals["date"].strip().startswith("---"):
                continue  # '--- 2025 ---' separator
            if isinstance(vals.get("supplier"), str) and vals["supplier"].strip().startswith("---"):
                continue
            issues, cleaned = [], []
            supplier, f1 = clean_text(vals.get("supplier"))
            if supplier is None:
                supplier = last_supplier            # layout C: filled down from merged block
            else:
                last_supplier = supplier
            eff = parse_date(vals.get("date"))
            if eff is None:
                problems.append(f"{path.name} row {row[0].row}: unreadable date {vals.get('date')!r}, row skipped")
                continue
            remark, f2 = clean_text(vals.get("remark"))
            if f1 or f2:
                issues.append("cell text looks like a spreadsheet formula; shown as plain text only")
            fills = {c.fill.fgColor.rgb for c in row if c.fill is not None and c.fill.fill_type}
            price = parse_decimal(vals.get("price"))
            if isinstance(vals.get("price"), str) and price is not None:
                cleaned.append(f"price typed as text '{vals['price']}' - read as {price}")
            if isinstance(vals.get("per"), str) and str(vals["per"]).strip().lower() in PER_WORDS:
                cleaned.append(f"price unit typed as '{vals['per']}' - read as per 1")
            pending = bool(fills & PENDING_FILL) or price is None
            if pending and price is not None:
                issues.append("marked yellow (no reply yet) but a price is filled in")
            received, _ = clean_text(vals.get("received"))
            cur, _ = clean_text(vals.get("currency"))
            tcur = text_currency(vals.get("price"))
            if tcur and cur and tcur != cur.upper():
                issues.append(f"currency column says {cur} but the price says {tcur}")
            entries.append(PriceEntry(
                material=material, supplier_raw=supplier or "", effective=eff,
                currency=cur.upper() if cur else None, price=None if pending else price,
                per=parse_decimal(vals.get("per")), remark=remark,
                received=str(parse_date(received) or received) if received else None,
                pending=pending, source_file=path.name, sheet=ws.title, row=row[0].row, issues=issues, cleaned=cleaned,
            ))
    if not entries:
        problems.append(f"{path.name}: no price table found (header row not recognised)")
    return entries, problems


# ---------------- supplier name matching -----------------
_NOISE = r"\b(SDN|BHD|CO|LTD|GMBH|INC|JSC|CORP|PTE|LIMITED)\b"


def _norm(name: str) -> str:
    s = re.sub(r"[^A-Z0-9 ]", " ", name.upper())
    s = re.sub(_NOISE, " ", s)
    return " ".join(s.split())


def match_vendor(raw: str, candidates: dict[str, str]) -> str | None:
    """candidates: vendor number -> SAP name. Prefer the vendors SAP knows for this item.

    Match when every word of the short name is a prefix of the matching word in the SAP name
    ('Ningbo Sunrise' -> 'NINGBO SUNRISE METAL CO LTD').
    """
    n = _norm(raw)
    if not n:
        return None
    words = n.split()
    hits = []
    for num, sap_name in candidates.items():
        sw = _norm(sap_name).split()
        if len(words) <= len(sw) and all(sw[i].startswith(w) for i, w in enumerate(words)):
            hits.append(num)
    return hits[0] if len(hits) == 1 else None
