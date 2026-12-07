"""Read the files the legacy SAP system exports (read only).

SAP list exports are "printed reports" saved as CSV, not clean tables:
  * semicolon separated, German number format ("1.000" = one thousand, "0,70012" = 0.70012)
  * a negative sign written AFTER the number ("2,06-")
  * a page header repeated every page, dashed separator lines, blank lines
  * subtotal lines starting with "*"
  * material numbers padded to 18 digits, descriptions padded with spaces
SE16 downloads are tab separated; TCURR stores dates "inverted" (99999999 - yyyymmdd).

Every parsed row keeps its source (file name + line number) so it can be traced.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

MAX_FILE_BYTES = 20 * 1024 * 1024  # refuse anything unreasonably large


class SapFileError(ValueError):
    pass


def _read_lines(path: Path) -> list[str]:
    if path.stat().st_size > MAX_FILE_BYTES:
        raise SapFileError(f"{path.name} is larger than {MAX_FILE_BYTES // 1_000_000} MB")
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252")
    return text.splitlines()


def sap_number(text: str) -> Decimal | None:
    """'1.234,50-' -> Decimal('-1234.50'). Empty -> None."""
    s = (text or "").strip()
    if not s:
        return None
    neg = s.endswith("-")
    if neg:
        s = s[:-1]
    s = s.replace(".", "").replace(",", ".")
    value = Decimal(s)
    return -value if neg else value


def sap_date(text: str) -> date:
    """'01.12.2026' -> date(2026, 12, 1). SAP uses 31.12.9999 for 'open ended'."""
    d, m, y = text.strip().split(".")
    return date(int(y), int(m), int(d))


def strip_zeros(code: str) -> str:
    """'000000000000100005' -> '100005'."""
    return code.strip().lstrip("0") or "0"


def _data_rows(path: Path, header_first: str):
    """Yield (line_no, fields) for real data lines of a paginated SAP list."""
    header = None
    for no, line in enumerate(_read_lines(path), start=1):
        fields = [f.strip() for f in line.split(";")]
        if not line.strip() or set(line.strip()) <= {";"}:
            continue
        if fields[0] == header_first:
            header = fields
            continue
        if header is None or fields[0].startswith("-") or fields[0].startswith("*"):
            continue
        if not fields[0][:1].isdigit():
            continue  # repeated page title lines
        if len(fields) < len(header):
            raise SapFileError(f"{path.name} line {no}: expected {len(header)} columns, got {len(fields)}")
        yield no, dict(zip(header, fields))


@dataclass(frozen=True)
class BomLine:
    product: str
    product_desc: str
    item: str
    component: str
    component_desc: str
    qty: Decimal
    uom: str
    unit_cost: Decimal | None
    value: Decimal | None
    currency: str | None
    source: str


def read_costed_bom(path: Path) -> list[BomLine]:
    out = []
    for no, r in _data_rows(path, "Product"):
        out.append(BomLine(
            product=strip_zeros(r["Product"]), product_desc=r["Product description"],
            item=r["Item"], component=strip_zeros(r["Component"]),
            component_desc=r["Component description"], qty=sap_number(r["Qty"]), uom=r["UoM"],
            unit_cost=sap_number(r.get("Unit cost", "")), value=sap_number(r.get("Value", "")),
            currency=r.get("Crcy") or None, source=f"{path.name} line {no}",
        ))
    return out


def read_costing_date(path: Path) -> date | None:
    """'Plant: 1000   Costing date: 01.12.2026' in the page header."""
    for line in _read_lines(path)[:10]:
        if "Costing date:" in line:
            return sap_date(line.split("Costing date:")[1].split(";")[0].strip())
    return None


def read_costed_totals(path: Path) -> dict[str, Decimal]:
    """The '*;;;;Material cost 0000...200001:;;;;61,6005;MYR' subtotal lines."""
    totals = {}
    for line in _read_lines(path):
        f = [x.strip() for x in line.split(";")]
        if f and f[0] == "*" and len(f) > 8 and f[4].startswith("Material cost"):
            totals[strip_zeros(f[4].split()[-1].rstrip(":"))] = sap_number(f[8])
    return totals


@dataclass(frozen=True)
class PriceCondition:
    vendor: str
    vendor_name: str
    material: str
    material_desc: str
    price: Decimal
    currency: str
    per: Decimal
    uom: str
    valid_from: date
    valid_to: date
    change_pct: Decimal | None
    source: str

    def valid_on(self, d: date) -> bool:
        return self.valid_from <= d <= self.valid_to


def read_price_conditions(path: Path) -> list[PriceCondition]:
    out = []
    for no, r in _data_rows(path, "Vendor"):
        out.append(PriceCondition(
            vendor=strip_zeros(r["Vendor"]), vendor_name=r["Vendor name"],
            material=strip_zeros(r["Material"]), material_desc=r["Material description"],
            price=sap_number(r["Net price"]), currency=r["Crcy"], per=sap_number(r["Per"]),
            uom=r["UoM"], valid_from=sap_date(r["Valid from"]), valid_to=sap_date(r["Valid to"]),
            change_pct=sap_number(r["Chg %"]), source=f"{path.name} line {no}",
        ))
    return out


def _read_se16(path: Path) -> list[tuple[int, dict[str, str]]]:
    lines = _read_lines(path)
    header, rows = None, []
    for no, line in enumerate(lines, start=1):
        if "\t" not in line:
            continue
        cells = [c.strip() for c in line.split("\t")]
        if header is None:
            header = cells
            continue
        rows.append((no, dict(zip(header, cells))))
    if header is None:
        raise SapFileError(f"{path.name}: no table header found")
    return rows


@dataclass(frozen=True)
class Vendor:
    number: str
    name: str
    country: str
    city: str
    currency: str


def read_vendors(path: Path) -> dict[str, Vendor]:
    return {strip_zeros(r["LIFNR"]): Vendor(strip_zeros(r["LIFNR"]), r["NAME1"], r["LAND1"], r["ORT01"], r["WAERS"])
            for _, r in _read_se16(path)}


def read_materials(path: Path) -> dict[str, dict]:
    mats = {}
    for _, r in _read_se16(path):
        mats[strip_zeros(r["MATNR"])] = {"type": r["MTART"], "group": r["MATKL"], "desc": r["MAKTX"], "uom": r["MEINS"]}
    return mats


@dataclass(frozen=True)
class FxRate:
    from_cur: str
    to_cur: str
    valid_from: date
    rate: Decimal  # MYR per 1 unit of from_cur
    source: str


def inverted_date(gdatu: str) -> date:
    """SAP TCURR stores 99999999 - yyyymmdd so newest sorts first."""
    s = str(99999999 - int(gdatu))
    return date(int(s[:4]), int(s[4:6]), int(s[6:]))


def read_fx(path: Path) -> list[FxRate]:
    out = []
    for no, r in _read_se16(path):
        ratio = Decimal(r["UKURS"]) * Decimal(r.get("TFACT") or 1) / Decimal(r.get("FFACT") or 1)
        out.append(FxRate(r["FCURR"], r["TCURR"], inverted_date(r["GDATU"]), ratio, f"{path.name} line {no}"))
    return out


def fx_on(rates: list[FxRate], currency: str, on: date) -> FxRate | None:
    """Latest rate for currency->MYR that is valid on the given date."""
    if currency == "MYR":
        return None
    valid = [r for r in rates if r.from_cur == currency and r.to_cur == "MYR" and r.valid_from <= on]
    return max(valid, key=lambda r: r.valid_from) if valid else None
