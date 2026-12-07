"""Read last year's frozen costing sheets (company_files/Old Product Bom/OldBOM_FY2025_*.xlsx).

Layout (sheet 'Costing FY2025'): a header row 'Item | Part No | ... | Ext. Cost', category
headings ('METAL PARTS'), one row per component with its first supplier, then one extra row per
additional supplier (component cells merged/blank), sub-totals and totals. Sheet 'FX Rates'
holds the exchange rates used.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

from .excel_safety import clean_text, open_workbook
from .pricelist_reader import parse_date, parse_decimal

COLS = {"item": "item", "part no": "part", "part description": "desc", "qty": "qty", "uom": "uom",
        "supplier": "supplier", "origin": "origin", "cur": "currency", "price": "price", "per": "per",
        "myr / unit": "myr_unit", "unit cost (avg)": "unit_cost", "ext. cost": "ext_cost"}


@dataclass
class OldSupplierPrice:
    supplier_raw: str
    currency: str
    price: Decimal
    per: Decimal
    myr_unit: Decimal
    row: int
    vendor: str | None = None
    vendor_name: str | None = None


@dataclass
class OldBomItem:
    item: str
    component: str
    desc: str
    qty: Decimal
    uom: str
    unit_cost: Decimal
    ext_cost: Decimal
    row: int
    suppliers: list[OldSupplierPrice] = field(default_factory=list)


@dataclass
class OldBom:
    product: str
    product_desc: str
    costing_date: date | None
    items: list[OldBomItem]
    total_material: Decimal | None
    fx: dict[str, Decimal]
    source_file: str
    sheet: str
    problems: list[str] = field(default_factory=list)

    def ref(self, row: int) -> str:
        return f"{self.source_file} / sheet '{self.sheet}' / row {row}"


def product_from_filename(path: Path) -> str | None:
    m = re.match(r"OldBOM_FY\d{4}_(\d+)_", path.name)
    return m.group(1) if m else None


def read_old_bom(path: Path) -> OldBom:
    wb = open_workbook(path)
    ws = next((w for w in wb.worksheets if w.title.lower().startswith("costing")), wb.worksheets[0])
    problems = []
    product = product_from_filename(path) or ""
    product_desc, costing_date, total = "", None, None
    header_row, cols = None, {}
    for row in ws.iter_rows(min_row=1, max_row=15):
        labels = {str(c.value).strip().lower(): c.column for c in row if c.value is not None}
        if "item" in labels and "ext. cost" in labels:
            header_row = row[0].row
            cols = {COLS[k]: col for k, col in labels.items() if k in COLS}
            break
        first = str(row[0].value or "").strip().lower()
        if first == "product":
            cells = [c.value for c in row if c.value is not None]
            if len(cells) >= 2 and str(cells[1]) != product:
                problems.append(f"{path.name}: product number in sheet ({cells[1]}) differs from file name")
            product_desc = str(cells[2]) if len(cells) >= 3 else ""
        for c in row:
            if isinstance(c.value, str) and c.value.strip().lower().startswith("costing date"):
                costing_date = parse_date(ws.cell(row=c.row, column=c.column + 1).value)
    if header_row is None:
        raise ValueError(f"{path.name}: costing table header not found")

    def get(row, key):
        col = cols.get(key)
        return row[col - 1].value if col else None

    items: list[OldBomItem] = []
    current = None
    for row in ws.iter_rows(min_row=header_row + 1):
        first = row[0].value
        label = str(first).strip().upper() if first is not None else ""
        if label.startswith("TOTAL MATERIAL"):
            total = parse_decimal(get(row, "ext_cost"))
            continue
        part = get(row, "part")
        supplier, _ = clean_text(get(row, "supplier"))
        if part is not None:
            current = OldBomItem(
                item=str(get(row, "item")).strip().zfill(4), component=str(part).strip(),
                desc=str(get(row, "desc") or "").strip(), qty=parse_decimal(get(row, "qty")),
                uom=str(get(row, "uom") or "").strip(), unit_cost=parse_decimal(get(row, "unit_cost")),
                ext_cost=parse_decimal(get(row, "ext_cost")), row=row[0].row)
            items.append(current)
        elif supplier is None:
            current = None  # heading / subtotal / blank
            continue
        if supplier and current is not None:
            current.suppliers.append(OldSupplierPrice(
                supplier_raw=supplier, currency=str(get(row, "currency") or "").strip().upper(),
                price=parse_decimal(get(row, "price")), per=parse_decimal(get(row, "per")) or Decimal(1),
                myr_unit=parse_decimal(get(row, "myr_unit")), row=row[0].row))

    fx = {}
    if "FX Rates" in wb.sheetnames:
        for r in wb["FX Rates"].iter_rows(min_row=3, values_only=True):
            if r and r[0] and r[1] is not None:
                fx[str(r[0]).strip().upper()] = parse_decimal(r[1])
    if total is not None:
        s = sum((i.ext_cost for i in items), Decimal(0))
        if abs(s - total) > Decimal("0.001"):
            problems.append(f"{path.name}: item costs add up to {s}, sheet total says {total}")
    return OldBom(product, product_desc, costing_date, items, total, fx, path.name, ws.title, problems)
