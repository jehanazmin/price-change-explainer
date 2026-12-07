"""Load everything once and link it: product -> BOM items -> suppliers -> prices -> remarks.

Costing rule (worked out from CS03, the costed BOM export and the old costing sheets; the old sheet
says it in words): unit cost = simple average of ALL suppliers' prices valid on the costing date,
each converted to MYR at the exchange rate valid on that date and divided by its price unit
('per 1/100/1000'). Each supplier's MYR unit price is rounded to 5 decimals, the average is shown rounded to 5
decimals, and the line value is qty x (unrounded average) rounded to 4. This reproduces all 214
lines of SAP_EXPORT_COSTED_BOM.csv exactly and all unit costs of the FY2025 sheets.

Why prices come from the Excel price lists and not only from SAP: the SAP price export rounds the
net price to 2 decimals (EUR 0.3061 -> 0.31), which cannot reproduce SAP's own cost. The price list
holds the precise figure. SAP decides WHICH suppliers are valid on a date; the price list gives the
precise price and the reason. When they disagree it is flagged, never silently fixed.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from . import sap_reader as sap
from .oldbom_reader import OldBom, read_old_bom
from .pricelist_reader import PriceEntry, match_vendor, read_price_list

Q5, Q4, Q2 = Decimal("0.00001"), Decimal("0.0001"), Decimal("0.01")
EXPORT_FILES = {
    "costed_bom": "SAP_EXPORT_COSTED_BOM.csv",
    "price_conditions": "SAP_EXPORT_PRICE_CONDITIONS.csv",
    "vendors": "SE16_LFA1.txt",
    "materials": "SE16_MARA.txt",
    "fx": "SE16_TCURR.txt",
}


def r5(x: Decimal) -> Decimal:
    return x.quantize(Q5, ROUND_HALF_UP)


def display5(x: Decimal) -> Decimal:
    """SAP and Excel round the shown unit cost in binary floating point, so an exact tie such as
    0.018885 shows as 0.01888 (0.0188849999...). Emulate that for the display value only."""
    return Decimal("%.5f" % float(x))


def r4(x: Decimal) -> Decimal:
    return x.quantize(Q4, ROUND_HALF_UP)


@dataclass
class SupplierPrice:
    """One supplier's price for one item on one date, in MYR per base unit."""
    vendor: str
    vendor_name: str
    currency: str
    price: Decimal
    per: Decimal
    fx: Decimal
    myr_unit: Decimal
    entry: PriceEntry | None          # the price-list row the price came from
    sap_source: str | None
    notes: list[str] = field(default_factory=list)


@dataclass
class Data:
    export_dir: Path
    company_dir: Path
    costed_bom: list[sap.BomLine]
    costed_totals: dict[str, Decimal]
    conditions: list[sap.PriceCondition]
    vendors: dict[str, sap.Vendor]
    materials: dict[str, dict]
    fx: list[sap.FxRate]
    prices: dict[str, list[PriceEntry]]        # material -> entries
    old_boms: dict[str, OldBom]
    problems: list[str]                       # need a person to check them
    costing_date: date | None = None
    cleaned: list[str] = field(default_factory=list)   # formatting fixed automatically (traceability)

    # ---------------------------------------------------------------- lookups
    def products(self) -> list[tuple[str, str]]:
        seen = {}
        for line in self.costed_bom:
            seen.setdefault(line.product, line.product_desc)
        return sorted(seen.items())

    def fx_rate(self, currency: str, on: date) -> tuple[Decimal, str | None]:
        if currency == "MYR":
            return Decimal(1), None
        rate = sap.fx_on(self.fx, currency, on)
        if rate is None:
            raise ValueError(f"no exchange rate for {currency} on {on}")
        return rate.rate, rate.source

    def supplier_prices(self, material: str, on: date) -> list[SupplierPrice]:
        out = []
        for cond in [c for c in self.conditions if c.material == material and c.valid_on(on)]:
            notes = []
            entries = [e for e in self.prices.get(material, [])
                       if e.vendor == cond.vendor and e.effective <= on and not e.pending and e.price is not None]
            entry = max(entries, key=lambda e: (e.effective, e.row)) if entries else None
            price = cond.price
            if entry is None:
                notes.append("no matching row in the price list; SAP's rounded price used")
            else:
                per_xl = entry.per or cond.per
                if per_xl != cond.per:
                    notes.append(f"price list says per {per_xl}, SAP says per {cond.per}")
                if entry.price.quantize(Q2, ROUND_HALF_UP) != cond.price.quantize(Q2, ROUND_HALF_UP):
                    notes.append(f"price list {entry.price} {entry.currency} differs from SAP {cond.price} {cond.currency}"
                                 f" (SAP valid from {cond.valid_from}, price list effective {entry.effective})")
                else:
                    price = entry.price
                if entry.currency and entry.currency != cond.currency:
                    notes.append(f"currency differs: price list {entry.currency}, SAP {cond.currency}")
            rate, _ = self.fx_rate(cond.currency, on)
            out.append(SupplierPrice(cond.vendor, self.vendors.get(cond.vendor, sap.Vendor(cond.vendor, cond.vendor_name, "", "", "")).name,
                                     cond.currency, price, cond.per, rate, r5(price / cond.per * rate), entry, cond.source, notes))
        return out

    def unit_cost(self, material: str, on: date) -> tuple[Decimal | None, list[SupplierPrice]]:
        """Unit cost shown by SAP (5 decimals)."""
        raw, sp = self.unit_cost_raw(material, on)
        return (display5(raw) if raw is not None else None), sp

    def unit_cost_raw(self, material: str, on: date) -> tuple[Decimal | None, list[SupplierPrice]]:
        sp = self.supplier_prices(material, on)
        if not sp:
            return None, sp
        return sum((s.myr_unit for s in sp), Decimal(0)) / len(sp), sp

    def line_value(self, material: str, qty: Decimal, on: date) -> Decimal | None:
        """SAP rounds qty x UNROUNDED unit cost to 4 decimals."""
        raw, _ = self.unit_cost_raw(material, on)
        return r4(raw * qty) if raw is not None else None

    def recost(self, product: str, on: date) -> Decimal:
        return sum((self.line_value(l.component, l.qty, on) or Decimal(0))
                   for l in self.costed_bom if l.product == product)


def load(export_dir: Path, company_dir: Path) -> Data:
    export_dir, company_dir = Path(export_dir), Path(company_dir)
    missing = [f for f in EXPORT_FILES.values() if not (export_dir / f).is_file()]
    if missing:
        raise FileNotFoundError("missing SAP export files: " + ", ".join(missing))
    problems: list[str] = []
    cb = export_dir / EXPORT_FILES["costed_bom"]
    data = Data(
        export_dir=export_dir, company_dir=company_dir,
        costed_bom=sap.read_costed_bom(cb), costed_totals=sap.read_costed_totals(cb),
        conditions=sap.read_price_conditions(export_dir / EXPORT_FILES["price_conditions"]),
        vendors=sap.read_vendors(export_dir / EXPORT_FILES["vendors"]),
        materials=sap.read_materials(export_dir / EXPORT_FILES["materials"]),
        fx=sap.read_fx(export_dir / EXPORT_FILES["fx"]),
        prices={}, old_boms={}, problems=problems, costing_date=sap.read_costing_date(cb),
    )
    all_vendors = {k: v.name for k, v in data.vendors.items()}

    pl_dir = company_dir / "price_lists"
    for f in sorted(pl_dir.glob("*.xlsx")) if pl_dir.is_dir() else []:
        try:
            entries, probs = read_price_list(f)
        except ValueError as exc:
            problems.append(str(exc))
            continue
        problems.extend(probs)
        for e in entries:
            item_vendors = {c.vendor: all_vendors.get(c.vendor, c.vendor_name)
                            for c in data.conditions if c.material == e.material}
            v = match_vendor(e.supplier_raw, item_vendors)
            if v is None and match_vendor(e.supplier_raw, all_vendors):
                v = match_vendor(e.supplier_raw, all_vendors)
                e.issues.append("supplier is in SAP but has no SAP price for this item")
            if v is None:
                e.issues.append(f"supplier '{e.supplier_raw}' is not known in SAP (kept, flagged)")
            e.vendor, e.vendor_name = v, all_vendors.get(v) if v else None
            if e.material not in data.materials:
                e.issues.append(f"item {e.material} is not known in SAP (kept, flagged)")
            data.prices.setdefault(e.material, []).append(e)
            problems.extend(f"{e.source}: {i}" for i in e.issues)
            data.cleaned.extend(f"{e.source}: {c}" for c in e.cleaned)
    if not data.prices:
        problems.append("no price lists found in company_files/price_lists")

    ob_dir = company_dir / "Old Product Bom"
    for f in sorted(ob_dir.glob("*.xlsx")) if ob_dir.is_dir() else []:
        try:
            ob = read_old_bom(f)
        except ValueError as exc:
            problems.append(str(exc))
            continue
        for item in ob.items:
            cand = {c.vendor: all_vendors.get(c.vendor, c.vendor_name) for c in data.conditions if c.material == item.component}
            for s in item.suppliers:
                s.vendor = match_vendor(s.supplier_raw, cand) or match_vendor(s.supplier_raw, all_vendors)
                s.vendor_name = all_vendors.get(s.vendor) if s.vendor else None
                if s.vendor is None:
                    ob.problems.append(f"{ob.ref(s.row)}: supplier '{s.supplier_raw}' not known in SAP")
        problems.extend(ob.problems)
        data.old_boms[ob.product] = ob
    return data
