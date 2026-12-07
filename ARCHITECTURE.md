# Architecture and data flow

![Architecture](docs/architecture.png)

## What comes from the legacy system (read only) and what is new
| Source | File(s) | Used for |
| --- | --- | --- |
| SAP export | `exports/SAP_EXPORT_COSTED_BOM.csv` | "Now": each product's items, qty, unit cost, value, total; costing date (header) |
| SAP export | `exports/SAP_EXPORT_PRICE_CONDITIONS.csv` | Which suppliers are valid for an item on a date, price unit (per 1/100/1000), currency; cross-check of prices |
| SAP export | `exports/SE16_LFA1.txt`, `SE16_MARA.txt`, `SE16_TCURR.txt` | Supplier names, item master, exchange rates (inverted dates) |
| SAP export | `exports/SAP_EXPORT_BOM.csv` | Not needed for costing (same structure as costed BOM); used by `sample_data/make_sample.py` |
| Company Excel | `company_files/price_lists/PriceList_<item>_*.xlsx` | Precise supplier prices and the remarks (reasons), 2027 quotes, "no reply yet" rows |
| Company Excel | `company_files/Old Product Bom/OldBOM_FY2025_<product>_*.xlsx` | "Last year": frozen costing at 31.12.2025 |
| **New** | everything in `src/`, `prompts/`, `logs/`, settings | Cleaning, re-costing, comparison, AI explanation, web page |

The program never connects to the legacy database and never writes to the folders it reads.

## Path from the files to one answer (Scenario 1)
| Step | What happens | File |
| --- | --- | --- |
| 1 | User picks a product on the page; the browser calls `POST /api/explain` with the page token | `static/app.js`, `webapp.py` |
| 2 | Read and clean the SAP lists: skip page headers/separators/subtotals, German numbers, trailing minus, strip leading zeros | `sap_reader.py` |
| 3 | Read 49 price lists in 4 layouts by mapping header names to standard fields; fill down merged supplier cells; parse mixed date formats; mark yellow rows as pending; flag formula-like text | `pricelist_reader.py`, `excel_safety.py` |
| 4 | Match Excel supplier names to SAP vendor numbers (only vendors SAP has for that item first); unmatched -> flagged, kept | `pricelist_reader.match_vendor`, `model.load` |
| 5 | Read last year's sheet (items, suppliers, prices, totals, FX) | `oldbom_reader.py` |
| 6 | Re-cost with SAP's rule (average of all valid suppliers, FX on the date, per-unit, SAP rounding) and check it equals SAP's export | `model.py` |
| 7 | Compare old vs new per item; split each change into supplier price / FX / supplier-mix effects; attach remarks from the period as evidence with file/sheet/row; label remark quality; flag conflicts; 2027 outlook | `compare.py` |
| 8 | Build FACTS (only changed items, prices, remarks, labels), fill the versioned prompt, call the AI (timeout, retries) | `explain.py`, `prompts/explain_v1.md`, `llm.py` |
| 9 | Validate the AI's JSON: drop unknown/blank/suspicious/other-item citations, restore code status, fill skipped items; on any failure use the rule-based answer | `explain.validate`, `explain.fallback_answer` |
| 10 | Log input, output, tokens, time, validation to `logs/runs.jsonl`; return comparison + answer; page shows original words with sources | `explain._log`, `static/app.js` |

## Where the AI is called, what is sent, how it is checked
- Called only in `explain.explain()` -> `llm.LLMClient.complete()`; provider/model from settings (`LLM_PROVIDER`, `LLM_MODEL`).
- Sent: product number/name, totals, changed items with their drivers (supplier name, currency, old/new price, MYR effect), the remarks for those drivers (text, date, code quality label). Not sent: file paths, unchanged items, supplier addresses/countries, anything else.
- Checked: every cited id must exist, belong to that item and not be blank/suspicious; quoted text must appear in the data; statuses come from code; all numbers shown on the page come from code, not from the AI.

## Two layouts
| | From source (developer) | Installed (user) |
| --- | --- | --- |
| Start | `python src/launcher.py` | Start menu shortcut -> `PriceChangeExplainer.exe` (PyInstaller bundle, Python inside) |
| Settings | `.env` / environment variables (then `settings.json`) | `%APPDATA%\PriceChangeExplainer\settings.json` from the first-run pop-up |
| Program files | repository | `%LOCALAPPDATA%\Programs\PriceChangeExplainer` (per user, no admin) |
| Prompts, page, sample | `prompts/`, `src/pcx/static/`, `sample_data/` | inside `_internal\` next to the exe (read only) |
| Logs | `logs/runs.jsonl` | `%APPDATA%\PriceChangeExplainer\logs\runs.jsonl` |
| Address | `http://127.0.0.1:8765` (next free port if busy) | same |

## Protection points
- **Key:** read by `settings.py` from `.env` or `settings.json` only; used only inside `llm.py` on the server; the browser receives `****last4` (`Settings.public`). Never logged (errors are scrubbed of key-like text).
- **Supplier text vs the AI:** remarks are JSON data fields; the prompt says to treat them as data; code labels instruction-like text `suspicious`; the validator refuses citations to it; the AI's output can only reference ids, so it cannot introduce new "reasons".
- **Access:** server binds 127.0.0.1 and rejects other clients; every POST needs a random per-start token from the page (stops other websites calling the API); setup endpoints can only write the settings file; inputs validated with pydantic; request size limited; AI calls limited to 10/minute.
- **Files:** only `.xlsx`, size limits, data-only open (no formulas run), corrupt files reported.
- **Headers:** CSP `script-src 'self'` (no inline script), `X-Frame-Options: DENY`, `nosniff`, `no-referrer`, `no-store`.
