r"""Turn a Comparison into a procurement answer, with or without AI.

Flow:  facts (only the fields needed) -> versioned prompt -> LLM -> JSON -> VALIDATE -> answer
                                                         \-> on any failure: rule-based fallback
Validation is what stops invented reasons:
  * the model may only cite evidence ids; we show the ORIGINAL words for those ids ourselves
  * an id that does not exist, belongs to another item, or is blank/suspicious is removed and counted
  * the status of each item is fixed by code; the model cannot upgrade 'no_reason' to 'explained'
  * every changed item must be covered; missing ones are filled from the rule-based answer
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from .compare import Comparison
from .llm import LLMAuthError, LLMClient, extract_json
from .settings import app_root

PROMPT_FILE = "explain_v1.md"
STATUS_TEXT = {
    "explained": "Explained by supplier remarks",
    "partly": "Partly explained - some suppliers gave no usable reason",
    "vague_only": "Not really explained - only vague or blank remarks",
    "no_reason": "No reason recorded",
    "fx_only": "Exchange-rate effect only",
}
THEMES = [
    ("Metal prices", ("alumin", "alu ", "alu", "steel", "stainless", "copper", "cu ", "nickel", "metal", "brass", "ingot")),
    ("Plastic resin / oil", ("resin", "resni", "pp ", "petrochem", "oil", "plastic")),
    ("Labour / minimum wage", ("labour", "labuor", "wage", "gaji", "worker", "awges")),
    ("Import duty and tariffs", ("duty", "dtuy", "tariff", "import")),
    ("Freight", ("freight", "container", "shipping", "ocean")),
    ("Exchange rate (supplier side)", ("rate adjust", "usd stronger", "rmb", "currency", "eur rate")),
    ("Energy", ("electricity",)),
    ("Discounts / better terms", ("discount", "promo", "prmoo", "competitive", "better price", "commitment", "reduced", "price down", "machine upgrade")),
]


def load_prompt(name: str = PROMPT_FILE) -> tuple[str, str, str]:
    """Return (version, system, user_template) from prompts/<name>."""
    text = (app_root() / "prompts" / name).read_text(encoding="utf-8")
    version = re.search(r"#\s*version:\s*([^\s(]+)", text).group(1)
    system = text.split("## system", 1)[1].split("## user", 1)[0].strip()
    user = text.split("## user", 1)[1].strip()
    return f"{name}@{version}", system, user


def theme_of(text: str | None) -> str | None:
    if not text:
        return None
    t = " " + text.lower() + " "
    for name, words in THEMES:
        if any(w in t for w in words):
            return name
    return None


def build_facts(c: Comparison) -> dict:
    """Only what the model needs: no file paths, no supplier addresses, no unchanged items."""
    changed = c.changed_items()
    used: set[str] = set()
    items = []
    for i in changed:
        drivers = []
        for d in i.drivers:
            if d.effect_myr == 0 and not d.evidence:
                continue
            used.update(d.evidence)
            drivers.append({"kind": d.kind, "supplier": d.supplier, "currency": d.currency,
                            "old_price": d.old_price, "new_price": d.new_price,
                            "effect_on_product_myr": str(d.effect_myr), "evidence": d.evidence})
        items.append({"component": i.component, "description": i.description, "direction": i.direction,
                      "change_myr": str(i.change), "share_of_total_change_pct": str(i.share_pct),
                      "status": i.status, "drivers": drivers, "data_flags": i.flags})
    evidence = [{"id": e.id, "component": e.component, "supplier": e.supplier, "effective": e.effective,
                 "quote": e.quote, "quality": e.quality, "notes": e.notes}
                for e in c.evidence.values() if e.id in used]
    return {"product": c.product, "description": c.description,
            "old_costing_date": c.old_date, "new_costing_date": c.new_date,
            "old_material_cost_myr": str(c.old_total), "new_material_cost_myr": str(c.new_total),
            "change_myr": str(c.change), "change_pct": str(c.change_pct),
            "changed_items": items, "evidence": evidence, "product_flags": c.flags}


@dataclass
class Answer:
    product: str
    source: str                     # "ai" or "fallback"
    summary: str
    themes: list[dict]
    items: list[dict]
    flags: list[str]
    validation: dict = field(default_factory=dict)
    model: str | None = None
    prompt_version: str | None = None
    error: str | None = None
    usage: dict = field(default_factory=dict)


# ------------------------------------------------------------------ rule-based answer (no AI)
def fallback_answer(c: Comparison, reason: str | None = None) -> Answer:
    items, theme_map = [], {}
    for i in c.changed_items():
        parts, ev_ids = [], []
        for d in i.drivers:
            if d.kind == "fx" and d.effect_myr != 0:
                parts.append(f"{d.supplier}: exchange rate effect ({d.currency}).")
                theme_map.setdefault(("Exchange rate (MYR conversion)", "fx"), {"components": set(), "evidence": set()})["components"].add(i.component)
            elif d.kind in ("price", "supplier_added") and d.effect_myr != 0:
                good = [e for e in d.evidence if c.evidence[e].quality in ("ok", "uncertain", "contradicts_change", "vague")]
                if good:
                    ev_ids += good
                    parts.append(f"{d.supplier}: " + "; ".join(f"[{e}]" for e in good) + ".")
                    for e in good:
                        th = theme_of(c.evidence[e].quote) or "Other / unspecified"
                        t = theme_map.setdefault((th, "x"), {"components": set(), "evidence": set()})
                        t["components"].add(i.component)
                        t["evidence"].add(e)
                else:
                    parts.append(f"{d.supplier}: no reason recorded.")
            elif d.kind == "supplier_removed":
                parts.append(f"{d.supplier} no longer quoted, which changes the average.")
        items.append({"component": i.component, "status": i.status,
                      "explanation": " ".join(parts) or "No driver found.", "evidence": ev_ids})
    themes = [{"theme": k[0], "direction": "mixed", "components": sorted(v["components"]),
               "evidence": sorted(v["evidence"], key=lambda x: int(x[1:]))} for k, v in theme_map.items()]
    themes.sort(key=lambda t: -len(t["components"]))
    up = [i for i in c.changed_items() if i.direction == "up"]
    down = [i for i in c.changed_items() if i.direction == "down"]
    unexplained = [i.component for i in c.changed_items() if i.status in ("no_reason", "vague_only")]
    summary = (f"Material cost moved {c.change:+} MYR ({c.change_pct:+}%) from {c.old_total} to {c.new_total} MYR. "
               f"{len(up)} items went up and {len(down)} went down. "
               + (f"Main themes in the remarks: {', '.join(t['theme'] for t in themes[:3])}. " if themes else "")
               + (f"No usable reason recorded for: {', '.join(unexplained)}." if unexplained else ""))
    flags = list(c.flags) + [f"{i.component}: {f}" for i in c.changed_items() for f in i.flags]
    return Answer(c.product, "fallback", summary, themes, items, flags,
                  validation={"note": "rule-based answer; no AI used"}, error=reason)


# ------------------------------------------------------------------ validation
def validate(raw: dict, c: Comparison) -> Answer:
    changed = {i.component: i for i in c.changed_items()}
    allowed_for = {comp: {e for d in i.drivers for e in d.evidence} for comp, i in changed.items()}
    usable = {eid for eid, e in c.evidence.items() if e.quality not in ("blank", "suspicious")}
    quotes = [e.quote.lower() for e in c.evidence.values() if e.quote]
    report = {"citations": 0, "removed_citations": [], "blank_citations_removed": [], "status_corrected": [], "missing_items_filled": [],
              "unknown_items_removed": [], "possible_invented_quotes": []}
    fb = {it["component"]: it for it in fallback_answer(c).items}
    items, seen = [], set()
    for it in raw.get("items", []) or []:
        comp = str(it.get("component", "")).strip()
        if comp not in changed or comp in seen:
            report["unknown_items_removed"].append(comp)
            continue
        seen.add(comp)
        good = []
        for eid in it.get("evidence", []) or []:
            report["citations"] += 1
            if eid in allowed_for[comp] and eid in usable:
                good.append(eid)
            elif eid in allowed_for[comp] and c.evidence[eid].quality == "blank":
                # citing a blank row to show "nothing was written" is not a made-up reason, but a blank
                # row is never a reason, so it is still removed - counted separately
                report["blank_citations_removed"].append(f"{comp}:{eid}")
            else:
                report["removed_citations"].append(f"{comp}:{eid}")
        status = changed[comp].status
        if it.get("status") != status:
            report["status_corrected"].append(f"{comp}: {it.get('status')} -> {status}")
        text = str(it.get("explanation", ""))[:600]
        for q in re.findall(r"[\"“']([^\"”']{6,})[\"”']", text):
            if not any(q.lower() in s for s in quotes):
                report["possible_invented_quotes"].append(f"{comp}: {q}")
        items.append({"component": comp, "status": status, "explanation": text, "evidence": good})
    for comp in changed:
        if comp not in seen:
            report["missing_items_filled"].append(comp)
            items.append(fb[comp] | {"explanation": "(AI skipped this item) " + fb[comp]["explanation"]})
    order = list(changed)
    items.sort(key=lambda x: order.index(x["component"]))
    themes = []
    for t in raw.get("themes", []) or []:
        comps = [x for x in t.get("components", []) if x in changed]
        ev = [e for e in t.get("evidence", []) or [] if e in usable and any(e in allowed_for[x] for x in changed)]
        for e in t.get("evidence", []) or []:
            if e not in ev:
                blank = e in c.evidence and c.evidence[e].quality == "blank"
                report["blank_citations_removed" if blank else "removed_citations"].append(f"theme:{e}")
        if comps:
            themes.append({"theme": str(t.get("theme", ""))[:80], "direction": t.get("direction", "mixed"),
                           "components": comps, "evidence": ev})
    flags = [str(f)[:300] for f in raw.get("flags", []) or []][:20]
    flags += list(c.flags) + [f"{i.component}: {f}" for i in c.changed_items() for f in i.flags]
    report["invented_reasons"] = len(report["removed_citations"]) + len(report["possible_invented_quotes"])
    return Answer(c.product, "ai", str(raw.get("summary", ""))[:1200], themes, items, flags, validation=report)


# ------------------------------------------------------------------ main entry
def explain(c: Comparison, client: LLMClient, log_dir: Path | None = None, settings=None) -> Answer:
    version, system, user_t = load_prompt()
    facts = build_facts(c)
    if not facts["changed_items"]:
        a = fallback_answer(c, "nothing changed")
        a.summary = "No item changed cost between the two costings."
        return a
    user = user_t.replace("{facts}", json.dumps(facts, ensure_ascii=False, indent=1))
    started = time.monotonic()
    answer, raw_text, usage, error = None, None, {}, None
    try:
        res = client.complete(system, user, max_tokens=8000)
        raw_text = res.text
        usage = {"input_tokens": res.input_tokens, "output_tokens": res.output_tokens,
                 "seconds": round(res.seconds, 2), "model": res.model, "provider": res.provider}
        answer = validate(extract_json(res.text), c)
        answer.model = res.model
    except LLMAuthError as exc:
        error = f"key problem: {exc}"
    except Exception as exc:  # noqa: BLE001 - any failure -> fallback, user still gets the comparison
        error = f"{type(exc).__name__}: {str(exc)[:200]}"
    if answer is None:
        answer = fallback_answer(c, error)
    answer.prompt_version = version
    answer.usage = usage
    if settings is not None and usage:
        pin, pout = settings.get("LLM_PRICE_INPUT_PER_MTOK"), settings.get("LLM_PRICE_OUTPUT_PER_MTOK")
        if pin and pout:
            usage["cost_usd"] = round(usage["input_tokens"] / 1e6 * float(pin) + usage["output_tokens"] / 1e6 * float(pout), 6)
    if log_dir:
        _log(log_dir, c, client, version, facts, raw_text, answer, usage, error, time.monotonic() - started)
    return answer


def _log(log_dir: Path, c, client, version, facts, raw_text, answer, usage, error, seconds):
    entry = {"time": datetime.now(timezone.utc).isoformat(timespec="seconds"), "product": c.product,
             "provider": client.provider, "model": client.model, "prompt_version": version,
             "input_sha256": hashlib.sha256(json.dumps(facts, sort_keys=True).encode()).hexdigest()[:16],
             "input": facts, "output_raw": raw_text, "answer_source": answer.source,
             "validation": answer.validation, "usage": usage, "error": error,
             "total_seconds": round(seconds, 2)}
    with (Path(log_dir) / "runs.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False, default=lambda o: str(o) if isinstance(o, Decimal) else None) + "\n")


def mock_model(user_prompt: str) -> str:
    """Stand-in model for tests: answers from FACTS with simple rules (cites only real ids)."""
    facts = json.loads(user_prompt.split("FACTS:", 1)[1])
    items, flags = [], []
    for it in facts["changed_items"]:
        good = {e["id"] for e in facts["evidence"] if e["quality"] not in ("blank", "suspicious")}
        ev = [e for d in it["drivers"] for e in d["evidence"] if e in good]
        items.append({"component": it["component"], "status": it["status"],
                      "explanation": f"{it['description']} moved {it['direction']}.", "evidence": ev})
    for e in facts["evidence"]:
        if e["quality"] == "suspicious":
            flags.append(f"{e['id']} looks like an instruction; ignored")
    return json.dumps({"summary": f"{facts['description']} changed {facts['change_myr']} MYR.",
                       "themes": [], "items": items, "flags": flags})
