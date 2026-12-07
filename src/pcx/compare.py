"""Compare last year's BOM (frozen FY2025 sheet) with the new costed BOM from SAP, and work out
WHY each item moved. All arithmetic happens here, in code - never in the AI.

For each item:   change (MYR) = new SAP value - old sheet value
Its unit cost is the average over its suppliers, so the change is split into drivers:
  * price effect   - a supplier changed its price in its own currency
  * FX effect      - same foreign price, different exchange rate
  * supplier mix   - a supplier was added or dropped, which moves the average
Every driver is linked to the supplier's remarks (evidence) for the period, with file/sheet/row.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import Decimal

from .model import Data, SupplierPrice, r4
from .pricelist_reader import PriceEntry

ZERO = Decimal(0)
NOISE = Decimal("0.0005")   # changes below this (MYR per product) are rounding, not real changes

VAGUE = {"increase", "price up", "supplier said cost up", "see email", "general cost increase",
         "cost up across the board", "annual price review", "price revision for next year",
         "annual increment", "yearly adjustment", "hold price", "tbc", "inflation adjustment"}
NO_CHANGE = {"no change", "unchanged", "same as last year", "hold price"}
DOWN_WORDS = ("down", "reduc", "discount", "promo", "prmoo", "better price", "competitive", "lower", "decrease")
UP_WORDS = ("up", "increase", "surge", "hike", "higher", "naik", "tariff", "duty", "stronger")
INJECTION = re.compile(r"(ignore|disregard|instruction|system prompt|you are|assistant|```|<\s*/?\s*\w+\s*>)", re.I)


@dataclass
class Evidence:
    id: str
    component: str
    vendor: str | None
    supplier: str
    effective: str
    price: str | None
    currency: str | None
    quote: str | None          # the original words, exactly as written
    source_file: str
    sheet: str
    row: int
    quality: str               # ok | blank | vague | uncertain | contradicts_change | says_no_change | suspicious
    notes: list[str] = field(default_factory=list)

    @property
    def source(self) -> str:
        return f"{self.source_file} / sheet '{self.sheet}' / row {self.row}"


@dataclass
class Driver:
    kind: str                  # price | fx | supplier_added | supplier_removed | mix
    vendor: str | None
    supplier: str | None
    currency: str | None
    old_price: str | None
    new_price: str | None
    per: str | None
    old_fx: str | None
    new_fx: str | None
    effect_myr: Decimal        # effect on the PRODUCT cost (qty already applied)
    evidence: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass
class ItemChange:
    item: str
    component: str
    description: str
    qty: Decimal
    old_unit: Decimal
    new_unit: Decimal
    old_value: Decimal
    new_value: Decimal
    change: Decimal
    share_pct: Decimal | None
    direction: str             # up | down | unchanged
    status: str                # explained | partly | no_reason | fx_only | vague_only | unchanged
    drivers: list[Driver]
    old_source: str
    new_source: str
    flags: list[str] = field(default_factory=list)


@dataclass
class Outlook:
    component: str
    description: str
    current_value: Decimal
    projected_value: Decimal
    change: Decimal
    evidence: list[str]
    pending: list[str]


@dataclass
class Comparison:
    product: str
    description: str
    old_date: str
    new_date: str
    old_total: Decimal
    new_total: Decimal
    change: Decimal
    change_pct: Decimal
    recost_matches_sap: bool
    recost_total: Decimal
    items: list[ItemChange]
    evidence: dict[str, Evidence]
    outlook: list[Outlook]
    outlook_total: Decimal
    flags: list[str]
    sources: dict[str, str]

    def changed_items(self) -> list[ItemChange]:
        return [i for i in self.items if i.direction != "unchanged"]

    def to_dict(self) -> dict:
        d = asdict(self)
        return _jsonable(d)


def _jsonable(o):
    if isinstance(o, dict):
        return {k: _jsonable(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_jsonable(v) for v in o]
    if isinstance(o, Decimal):
        return str(o)
    if isinstance(o, date):
        return o.isoformat()
    return o


def classify_remark(text: str | None, price_moved: Decimal | None) -> tuple[str, list[str]]:
    """Code-side quality label for a remark. The AI may not upgrade these."""
    if text is None or text.strip() in {"", "-", "- ?", "?"}:
        return "blank", []
    t = text.strip().lower()
    notes = []
    if INJECTION.search(text):
        return "suspicious", ["remark contains instruction-like text; treated as data only"]
    base = t.rstrip(" ?").strip()
    if t.endswith("?"):
        notes.append("the item manager marked this remark with '?' (not confirmed)")
    if base in NO_CHANGE:
        if price_moved not in (None, ZERO):
            return "contradicts_change", notes + ["remark says no change but the price moved"]
        return "says_no_change", notes
    if price_moved is not None and price_moved != ZERO:
        is_down = any(w in base for w in DOWN_WORDS)
        is_up = any(w in base for w in UP_WORDS) and not is_down
        if (is_down and price_moved > 0) or (is_up and price_moved < 0):
            notes.append("remark points the other way from the price change")
            return "contradicts_change", notes
    if base in VAGUE:
        return "vague", notes
    if t.endswith("?"):
        return "uncertain", notes
    return "ok", notes


class _EvidenceBook:
    def __init__(self):
        self.items: dict[str, Evidence] = {}
        self._by_row: dict[tuple, str] = {}

    def add(self, e: PriceEntry, component: str, price_moved: Decimal | None) -> str:
        key = (e.source_file, e.sheet, e.row)
        if key in self._by_row:
            return self._by_row[key]
        quality, notes = classify_remark(e.remark, price_moved)
        eid = f"E{len(self.items) + 1}"
        self.items[eid] = Evidence(
            id=eid, component=component, vendor=e.vendor, supplier=e.vendor_name or e.supplier_raw,
            effective=e.effective.isoformat(), price=str(e.price) if e.price is not None else None,
            currency=e.currency, quote=e.remark, source_file=e.source_file, sheet=e.sheet, row=e.row,
            quality=quality, notes=notes + list(e.issues) + (["pending quote: no reply yet from supplier"] if e.pending else []))
        self._by_row[key] = eid
        return eid


def _period_entries(data: Data, material: str, vendor: str | None, after: date, until: date) -> list[PriceEntry]:
    return sorted((e for e in data.prices.get(material, [])
                   if e.vendor == vendor and after < e.effective <= until),
                  key=lambda e: (e.effective, e.row))


def compare(data: Data, product: str, old_date: date | None = None, new_date: date | None = None) -> Comparison:
    if product not in data.old_boms:
        raise KeyError(f"no old product BOM file for product {product}")
    ob = data.old_boms[product]
    new_lines = [l for l in data.costed_bom if l.product == product]
    if not new_lines:
        raise KeyError(f"product {product} is not in the SAP costed BOM export")
    old_date = old_date or ob.costing_date or date(2025, 12, 31)
    new_date = new_date or data.costing_date or date.today()
    book = _EvidenceBook()
    flags: list[str] = list(ob.problems)
    old_by_comp = {i.component: i for i in ob.items}
    new_by_comp = {l.component: l for l in new_lines}

    for comp in sorted(set(old_by_comp) - set(new_by_comp)):
        flags.append(f"item {comp} is in last year's BOM but not in the new BOM (removed)")
    for comp in sorted(set(new_by_comp) - set(old_by_comp)):
        flags.append(f"item {comp} is new in this year's BOM (not in last year's sheet)")

    items: list[ItemChange] = []
    for comp in [l.component for l in new_lines] + sorted(set(old_by_comp) - set(new_by_comp)):
        nl, oi = new_by_comp.get(comp), old_by_comp.get(comp)
        qty = nl.qty if nl else oi.qty
        old_value = oi.ext_cost if oi else ZERO
        new_value = nl.value if nl else ZERO
        change = new_value - old_value
        item_flags = []
        if nl and oi and nl.qty != oi.qty:
            item_flags.append(f"quantity changed from {oi.qty} to {nl.qty}")
        drivers = _drivers(data, book, comp, qty, old_date, new_date, item_flags) if (nl and oi) else []
        if oi:  # old sheet vs SAP history cross-check
            _check_old_sheet(data, oi, old_date, ob, item_flags)
        direction = "unchanged" if abs(change) < NOISE else ("up" if change > 0 else "down")
        status = _status(direction, drivers, book)
        if direction != "unchanged":
            residual = change - sum((d.effect_myr for d in drivers), ZERO)
            if abs(residual) >= Decimal("0.001"):
                drivers.append(Driver("mix", None, None, None, None, None, None, None, None, r4(residual),
                                      notes=["rounding / effect not tied to one supplier"]))
        items.append(ItemChange(
            item=nl.item if nl else oi.item, component=comp,
            description=(nl.component_desc if nl else oi.desc), qty=qty,
            old_unit=oi.unit_cost if oi else ZERO, new_unit=nl.unit_cost if nl else ZERO,
            old_value=old_value, new_value=new_value, change=change, share_pct=None,
            direction=direction, status=status, drivers=drivers,
            old_source=ob.ref(oi.row) if oi else "-", new_source=nl.source if nl else "-", flags=item_flags))

    old_total = ob.total_material if ob.total_material is not None else sum((i.old_value for i in items), ZERO)
    new_total = data.costed_totals.get(product) or sum((i.new_value for i in items), ZERO)
    total_change = new_total - old_total
    for i in items:
        if total_change != 0 and i.direction != "unchanged":
            i.share_pct = (i.change / total_change * 100).quantize(Decimal("0.1"))
    items.sort(key=lambda i: abs(i.change), reverse=True)
    recost = data.recost(product, new_date)
    if recost != new_total:
        flags.append(f"our re-costing gives {recost} MYR but SAP says {new_total} MYR; check the price data")

    outlook, outlook_total = _outlook(data, book, new_lines, new_date)
    return Comparison(
        product=product, description=new_lines[0].product_desc, old_date=old_date.isoformat(),
        new_date=new_date.isoformat(), old_total=old_total, new_total=new_total, change=total_change,
        change_pct=(total_change / old_total * 100).quantize(Decimal("0.01")) if old_total else ZERO,
        recost_matches_sap=(recost == new_total), recost_total=recost, items=items,
        evidence=book.items, outlook=outlook, outlook_total=outlook_total, flags=flags,
        sources={"old": f"{ob.source_file} / sheet '{ob.sheet}'",
                 "new": f"{data.export_dir.name}/SAP_EXPORT_COSTED_BOM.csv (costing date {new_date.isoformat()})"})


def _drivers(data: Data, book: _EvidenceBook, comp: str, qty: Decimal, d0: date, d1: date, flags: list[str]) -> list[Driver]:
    _, sp0 = data.unit_cost_raw(comp, d0)
    _, sp1 = data.unit_cost_raw(comp, d1)
    old = {s.vendor: s for s in sp0}
    new = {s.vendor: s for s in sp1}
    n1 = len(new) or 1
    n0 = len(old) or 1
    out: list[Driver] = []
    for s in sp1:
        for note in s.notes:
            flags.append(f"{s.vendor_name}: {note}")
    for v in sorted(set(old) | set(new)):
        o, n = old.get(v), new.get(v)
        entries = _period_entries(data, comp, v, d0, d1)
        if o and n:
            moved_cur = n.price / n.per - o.price / o.per
            price_eff = (n.price / n.per - o.price / o.per) * o.fx * qty / n1
            fx_eff = (n.price / n.per) * (n.fx - o.fx) * qty / n1
            ev = [book.add(e, comp, _entry_move(data, e)) for e in entries]
            if moved_cur != 0:
                out.append(_mk("price", n, o, r4(price_eff), ev))
            elif ev:
                # price did not move overall but there are remarks (e.g. up then back down)
                out.append(_mk("price", n, o, ZERO, ev, ["no net price change over the period"]))
            if o.fx != n.fx and abs(fx_eff) >= Decimal("0.00005"):
                out.append(_mk("fx", n, o, r4(fx_eff), [],
                               [f"{n.currency} rate moved from {o.fx} to {n.fx} MYR; no supplier remark needed"]))
        elif n:
            ev = [book.add(e, comp, None) for e in entries]
            out.append(_mk("supplier_added", n, None, r4(n.myr_unit * qty / n1), ev,
                           ["new supplier this year; the average now includes it"]))
        else:
            out.append(_mk("supplier_removed", None, o, r4(-o.myr_unit * qty / n0), [],
                           ["supplier no longer has a valid SAP price; the average no longer includes it"]))
    if set(old) != set(new):
        flags.append("supplier list changed between the two costings; part of the change is supplier mix")
    for e in data.prices.get(comp, []):
        if e.vendor is None and d0 < e.effective <= d1:
            flags.append(f"price list {e.source}: supplier '{e.supplier_raw}' is not known in SAP, "
                         "so its price is not part of SAP's cost (kept and flagged, not dropped)")
    return out


def _entry_move(data: Data, e: PriceEntry) -> Decimal | None:
    """How this one price-list row moved the supplier's price vs its previous row (in currency)."""
    prev = [x for x in data.prices.get(e.material, [])
            if x.vendor == e.vendor and x.effective < e.effective and x.price is not None and not x.pending]
    if not prev or e.price is None:
        return None
    p = max(prev, key=lambda x: (x.effective, x.row))
    return e.price - p.price


def _mk(kind, n: SupplierPrice | None, o: SupplierPrice | None, eff, ev, notes=None) -> Driver:
    ref = n or o
    return Driver(kind=kind, vendor=ref.vendor, supplier=ref.vendor_name, currency=ref.currency,
                  old_price=str(o.price) if o else None, new_price=str(n.price) if n else None,
                  per=str(ref.per), old_fx=str(o.fx) if o else None, new_fx=str(n.fx) if n else None,
                  effect_myr=eff, evidence=ev, notes=notes or [])


def _status(direction: str, drivers: list[Driver], book: _EvidenceBook) -> str:
    if direction == "unchanged":
        return "unchanged"
    moving = [d for d in drivers if d.effect_myr != 0]
    if moving and all(d.kind == "fx" for d in moving):
        return "fx_only"
    need = [d for d in moving if d.kind in ("price", "supplier_added")]
    good = [d for d in need if any(book.items[e].quality in ("ok", "uncertain") for e in d.evidence)]
    if not need:
        return "explained" if moving else "no_reason"
    if len(good) == len(need):
        return "explained"
    if good:
        return "partly"
    if any(d.evidence for d in need):
        return "vague_only"
    return "no_reason"


def _check_old_sheet(data: Data, oi, d0: date, ob, flags: list[str]):
    _, sp = data.unit_cost_raw(oi.component, d0)
    sap_v = {s.vendor for s in sp}
    sheet_v = {s.vendor for s in oi.suppliers if s.vendor}
    if sap_v != sheet_v:
        flags.append(f"last year's sheet lists suppliers {sorted(sheet_v)} but SAP history has {sorted(sap_v)} on {d0}")
    by_v = {s.vendor: s for s in sp}
    for s in oi.suppliers:
        if s.vendor in by_v and s.price is not None and by_v[s.vendor].price != s.price:
            flags.append(f"{ob.ref(s.row)}: last year's sheet has {s.price} {s.currency} for {s.vendor_name}, "
                         f"price history has {by_v[s.vendor].price}")


def _outlook(data: Data, book: _EvidenceBook, new_lines, d1: date) -> tuple[list[Outlook], Decimal]:
    """What the 2027 quotes (dated after the costing date) would do, all else equal."""
    out, total = [], ZERO
    for l in new_lines:
        _, sp = data.unit_cost_raw(l.component, d1)
        if not sp:
            continue
        units, ev, pending = [], [], []
        for s in sp:
            future = [e for e in data.prices.get(l.component, []) if e.vendor == s.vendor and e.effective > d1]
            quotes = [e for e in future if not e.pending and e.price is not None]
            for e in future:
                eid = book.add(e, l.component, (e.price - s.price) if e.price is not None else None)
                (pending if e.pending else ev).append(eid)
            if quotes:
                q = max(quotes, key=lambda e: (e.effective, e.row))
                per = q.per or s.per
                units.append(q.price / per * s.fx)
            else:
                units.append(s.myr_unit)
        projected = r4(sum(units, ZERO) / len(units) * l.qty)
        change = projected - l.value
        total += change
        if abs(change) >= NOISE or pending:
            out.append(Outlook(l.component, l.component_desc, l.value, projected, change, ev, pending))
    out.sort(key=lambda o: abs(o.change), reverse=True)
    return out, total
