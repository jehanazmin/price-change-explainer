"use strict";
const TOKEN = document.querySelector('meta[name="page-token"]').content;
const $ = (id) => document.getElementById(id);
function el(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) { if (k === "class") e.className = v; else e.setAttribute(k, v); }
  for (const k of kids.flat()) e.append(k instanceof Node ? k : document.createTextNode(k == null ? "" : String(k)));
  return e;
}
async function api(path, body) {
  const opt = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json", "X-Token": TOKEN }, body: JSON.stringify(body) };
  const r = await fetch(path, opt);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.detail || j.error || ("HTTP " + r.status));
  return j;
}
const money = (s) => (Number(s) >= 0 ? "+" : "") + Number(s).toFixed(4);
const statusText = { explained: "Explained", partly: "Partly explained", vague_only: "Only vague/blank reasons", no_reason: "No reason recorded", fx_only: "Exchange rate only", unchanged: "Unchanged" };
const qualText = { ok: "", blank: "no reason recorded", vague: "vague", uncertain: "marked '?' - unconfirmed", contradicts_change: "conflicts with the price change", says_no_change: "says no change", suspicious: "suspicious text - ignored" };

// ---------------- setup
let keyOk = false;
function updateSave() {
  const sample = $("useSample").checked;
  const keyNeeded = $("provider").value !== "mock";
  $("btnSave").disabled = !((keyOk || !keyNeeded) && (sample || ($("exportDir").value && $("companyDir").value)));
}
$("btnTest").onclick = async () => {
  $("keyMsg").textContent = "Testing..."; keyOk = false;
  try {
    const r = await api("/api/setup/test-key", { provider: $("provider").value, model: $("model").value, api_key: $("apiKey").value, base_url: $("baseUrl").value });
    keyOk = r.ok; $("keyMsg").textContent = r.message; $("keyMsg").className = r.ok ? "ok" : "bad";
  } catch (e) { $("keyMsg").textContent = e.message; $("keyMsg").className = "bad"; }
  updateSave();
};
async function checkFolder(id, kind, msgId) {
  if (!$(id).value) { $(msgId).textContent = ""; return; }
  const r = await api("/api/setup/check-folder", { path: $(id).value, kind });
  $(msgId).textContent = r.message; $(msgId).className = r.ok ? "ok" : "bad";
}
$("exportDir").onchange = () => checkFolder("exportDir", "exports", "exportMsg").then(updateSave);
$("companyDir").onchange = () => checkFolder("companyDir", "company", "companyMsg").then(updateSave);
document.querySelectorAll("[data-pick]").forEach((b) => b.onclick = async () => {
  const r = await api("/api/setup/pick-folder", {});
  if (r.path) { $(b.dataset.pick).value = r.path; $(b.dataset.pick).dispatchEvent(new Event("change")); }
});
["useSample", "provider", "apiKey"].forEach((id) => $(id).addEventListener("input", () => { if (id !== "useSample") keyOk = false; updateSave(); }));
$("btnSave").onclick = async () => {
  $("saveMsg").textContent = "Saving...";
  try {
    const r = await api("/api/setup/save", { provider: $("provider").value, model: $("model").value, api_key: $("apiKey").value, base_url: $("baseUrl").value,
      use_sample: $("useSample").checked, export_dir: $("exportDir").value, company_dir: $("companyDir").value });
    $("saveMsg").textContent = r.message; $("saveMsg").className = r.ok ? "ok" : "bad";
    if (r.ok) { $("apiKey").value = ""; await start(); }
  } catch (e) { $("saveMsg").textContent = e.message; $("saveMsg").className = "bad"; }
};
$("btnSettings").onclick = () => { $("setup").classList.toggle("hidden"); };

// ---------------- main
async function start() {
  const st = await api("/api/status");
  const s = st.settings;
  $("provider").value = s.provider || "openai"; $("model").value = s.model || "";
  $("keyHint").textContent = s.key_hint ? "(saved: " + s.key_hint + " - leave empty to keep)" : "";
  $("useSample").checked = s.use_sample; $("exportDir").value = s.export_dir; $("companyDir").value = s.company_dir;
  keyOk = !!s.key_hint; updateSave();
  if (!s.configured) { $("setup").classList.remove("hidden"); $("ask").classList.add("hidden"); return; }
  $("setup").classList.add("hidden"); $("ask").classList.remove("hidden");
  try {
    const p = await api("/api/products");
    $("product").replaceChildren(...p.products.map((x) => el("option", { value: x.id }, `${x.id} - ${x.name}` + (x.has_old_bom ? "" : " (no old BOM)"))));
    $("dataMsg").replaceChildren(`SAP costing date: ${p.costing_date || "?"}. ${p.products.length} products loaded. `,
      p.problems.length
        ? el("details", { class: "flag" }, el("summary", {}, `${p.problems.length} data problem(s) need checking`), el("ul", {}, p.problems.map((x) => el("li", {}, x))))
        : el("span", { class: "ok" }, "No data problems need checking. "),
      p.cleaned && p.cleaned.total
        ? el("details", {}, el("summary", { class: "muted" }, `${p.cleaned.total} cells cleaned automatically: ` + Object.entries(p.cleaned.by_kind).map(([k, n]) => `${n} ${k}`).join(", ")),
            el("p", { class: "muted" }, "The source files are not changed. Each fix is listed for traceability:"), el("ul", { class: "muted" }, p.cleaned.rows.map((x) => el("li", {}, x))))
        : "");
  } catch (e) { $("dataMsg").textContent = e.message; $("dataMsg").className = "bad"; }
}

$("btnExplain").onclick = async () => {
  $("btnExplain").disabled = true; $("result").classList.add("hidden");
  $("status").replaceChildren(el("p", {}, el("span", { class: "spinner", "aria-hidden": "true" }), " Comparing the BOMs" + ($("useAi").checked ? " and asking the AI (up to 30 seconds)..." : "...")));
  try {
    const r = await api("/api/explain", { product: $("product").value, use_ai: $("useAi").checked });
    render(r.comparison, r.answer); $("status").replaceChildren();
  } catch (e) { $("status").replaceChildren(el("p", { class: "bad" }, "Could not answer: " + e.message)); }
  $("btnExplain").disabled = false;
};

function quote(ev) {
  if (!ev) return "";
  const qual = qualText[ev.quality] || "";
  return el("div", { class: "q" },
    el("strong", {}, ev.id + " "), ev.quote ? `"${ev.quote}"` : el("em", {}, "(blank - no reason recorded)"),
    qual ? el("span", { class: "qual" }, "  [" + qual + "]") : "",
    el("span", { class: "src" }, `${ev.supplier} - effective ${ev.effective}${ev.price ? " - price " + ev.price + " " + (ev.currency || "") : ""} - ${ev.source_file} / sheet '${ev.sheet}' / row ${ev.row}`),
    ev.notes && ev.notes.length ? el("span", { class: "src flag" }, ev.notes.join("; ")) : "");
}

function render(c, a) {
  const R = $("result"); R.replaceChildren(); R.classList.remove("hidden");
  const dir = Number(c.change) >= 0 ? "up" : "down";
  R.append(el("section", { class: "card" },
    el("h2", {}, `${c.product} ${c.description}`),
    el("div", { class: "kpis" },
      el("div", { class: "kpi" }, el("div", { class: "l" }, `Last year (${c.old_date})`), el("div", { class: "v" }, c.old_total + " MYR")),
      el("div", { class: "kpi" }, el("div", { class: "l" }, `Now - SAP (${c.new_date})`), el("div", { class: "v" }, c.new_total + " MYR")),
      el("div", { class: "kpi" }, el("div", { class: "l" }, "Change"), el("div", { class: "v " + dir }, `${money(c.change)} MYR (${Number(c.change_pct) >= 0 ? "+" : ""}${c.change_pct}%)`)),
      el("div", { class: "kpi" }, el("div", { class: "l" }, "Our re-costing vs SAP"), el("div", { class: "v " + (c.recost_matches_sap ? "ok" : "bad") }, c.recost_matches_sap ? "Matches" : "Differs: " + c.recost_total))),
    el("p", { class: "muted" }, `Material cost only. Old: ${c.sources.old}. New: ${c.sources.new}.`)));

  // Answer
  const ev = c.evidence;
  const ans = el("section", { class: "card" }, el("h2", {}, a.source === "ai" ? "Answer (AI summary, checked against the data)" : "Answer (rule-based, no AI)"));
  if (a.source !== "ai" && a.error) ans.append(el("div", { class: "notice" }, "AI not used: " + a.error + ". The comparison and the original remarks below are complete."));
  ans.append(el("p", {}, a.summary));
  if (a.themes.length) ans.append(el("h3", {}, "Themes"), el("div", { class: "chips" }, a.themes.map((t) => el("span", { class: "chip" }, `${t.theme} - ${t.components.length} item(s)` + (t.evidence.length ? " - " + t.evidence.join(", ") : "")))));
  if (a.validation && a.source === "ai") {
    const v = a.validation;
    ans.append(el("p", { class: "muted" }, `Checks: ${v.citations} citations, ${v.removed_citations.length} removed as not supported by the data, ${(v.blank_citations_removed || []).length} blank remarks removed (not reasons), ${v.status_corrected.length} statuses corrected, ${v.missing_items_filled.length} items the AI skipped (filled in). Model ${a.model}, prompt ${a.prompt_version}` + (a.usage && a.usage.seconds ? `, ${a.usage.seconds}s, ${a.usage.input_tokens}+${a.usage.output_tokens} tokens` : "") + "."));
  }
  R.append(ans);

  // Items
  const tbl = el("table", {}, el("thead", {}, el("tr", {}, el("th", {}, "Item"), el("th", {}, "Description"), el("th", { class: "num hide-sm" }, "Last year"), el("th", { class: "num hide-sm" }, "Now"),
    el("th", { class: "num" }, "Change MYR"), el("th", { class: "num" }, "Share"), el("th", {}, "Reason status"))));
  const tb = el("tbody");
  const aItems = Object.fromEntries(a.items.map((x) => [x.component, x]));
  for (const i of c.items.filter((x) => x.direction !== "unchanged")) {
    const ai = aItems[i.component] || { explanation: "", evidence: [] };
    tb.append(el("tr", {}, el("td", {}, i.component), el("td", {}, i.description), el("td", { class: "num hide-sm" }, i.old_value), el("td", { class: "num hide-sm" }, i.new_value),
      el("td", { class: "num " + i.direction }, (i.direction === "up" ? "▲ " : "▼ ") + money(i.change)), el("td", { class: "num" }, (i.share_pct ?? "") + "%"),
      el("td", {}, el("span", { class: "badge b-" + i.status }, statusText[i.status] || i.status))));
    const drivers = el("ul", {}, i.drivers.filter((d) => Number(d.effect_myr) !== 0 || d.evidence.length).map((d) => el("li", {},
      d.kind === "fx" ? `${d.supplier}: ${d.currency} exchange rate ${d.old_fx} → ${d.new_fx} MYR (${money(d.effect_myr)} MYR)`
      : d.kind === "mix" ? `Rounding / not tied to one supplier: ${money(d.effect_myr)} MYR`
      : `${d.supplier}: ${d.currency} ${d.old_price ?? "-"} → ${d.new_price ?? "-"} per ${d.per} (${money(d.effect_myr)} MYR)` + (d.notes.length ? " - " + d.notes.join("; ") : ""),
      d.evidence.map((id) => quote(ev[id])))));
    tb.append(el("tr", {}, el("td", { colspan: "7" },
      ai.explanation ? el("p", { style: "margin:2px 0 6px" }, el("strong", {}, a.source === "ai" ? "AI: " : "Summary: "), ai.explanation) : "",
      el("details", {}, el("summary", {}, "Suppliers, price changes and original remarks"), drivers,
        el("p", { class: "muted" }, `Old value from ${i.old_source}; new value from ${i.new_source}.`)),
      i.flags.length ? el("p", { class: "flag" }, "⚠ " + i.flags.join(" | ")) : "")));
  }
  tbl.append(tb);
  R.append(el("section", { class: "card" }, el("h2", {}, "Items that changed (largest first)"), el("div", { style: "overflow-x:auto" }, tbl)));

  // Outlook
  if (c.outlook.length) {
    const t = el("table", {}, el("thead", {}, el("tr", {}, el("th", {}, "Item"), el("th", {}, "Description"), el("th", { class: "num" }, "Now"), el("th", { class: "num" }, "With 2027 quotes"), el("th", { class: "num" }, "Change"), el("th", {}, "Quotes / pending"))));
    const b = el("tbody");
    for (const o of c.outlook) b.append(el("tr", {}, el("td", {}, o.component), el("td", {}, o.description), el("td", { class: "num" }, o.current_value), el("td", { class: "num" }, o.projected_value),
      el("td", { class: "num " + (Number(o.change) >= 0 ? "up" : "down") }, money(o.change)),
      el("td", {}, el("details", {}, el("summary", {}, `${o.evidence.length} quote(s)` + (o.pending.length ? `, ${o.pending.length} awaiting reply` : "")), [...o.evidence, ...o.pending].map((id) => quote(ev[id]))))));
    t.append(b);
    R.append(el("section", { class: "card" }, el("h2", {}, `What is likely to change next (2027 quotes): ${money(c.outlook_total)} MYR`),
      el("p", { class: "muted" }, "Assumes today's exchange rates. Yellow 'no reply yet' rows are not counted as prices."), el("div", { style: "overflow-x:auto" }, t)));
  }
  const flags = a.flags.filter((x, i, arr) => arr.indexOf(x) === i);
  R.append(el("section", { class: "card" }, el("h2", {}, "Check before you send this answer"),
    flags.length ? el("ul", {}, flags.map((f) => el("li", { class: "flag" }, f))) : el("p", {}, "No conflicts or unusual data found."),
    el("p", { class: "muted" }, "Reasons are only as good as what suppliers wrote. Items marked 'No reason recorded' or 'Only vague reasons' need a follow-up with the supplier.")));
}
start().catch((e) => $("status").replaceChildren(el("p", { class: "bad" }, e.message)));
