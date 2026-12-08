# Price Change Explainer

The AI Integration that tells procurement at Randicor Epic Sdn Bhd why a finished product's cost changed since last year. It reads the legacy SAP exports and the supplier Excel price lists as they are (read-only, no database access), reproduces SAP's costing exactly, and shows which items went up or down and how much each one contributed. An AI then explains the change in plain language, but every reason it gives is a supplier remark traced to its file, sheet and row, and missing reasons or conflicting data are flagged instead of guessed.

- Author: Jehan Azmin
  
## Which scenario fits you?
This is **Scenario 1**: the company does not change how it works. Suppliers keep emailing prices and the item manager keeps the Excel price lists, and this tool finds the reasons behind a price change.
If your company is **ready to adopt a new supplier price submission system**, go to [Price change explainer extended](https://github.com/jehanazmin/price-change-explainer-extended) (Scenario 2).

## Problem
Distributors and customers ask "why did product X get more expensive?". Today procurement downloads the new BOM from SAP, compares it by hand with last year's frozen costing sheet in `Old Product Bom`, works out which of the 15 to 20 items moved, then opens each item's Excel price list to find the 2026 supplier remarks. One question takes about 50 minutes (see *Time saved*), the reasons are often blank or vague, and nobody notices when the Excel and SAP disagree.

## What it does
- **Built and working**
  - Reads the SAP list exports (paginated, German number format, padded codes, inverted FX dates) and the 49 hand-kept price lists in **4 different layouts**, plus the 12 FY2025 costing sheets. No hand editing.
  - Works out SAP's costing rule from CS03 and the files, and **reproduces SAP's costed BOM exactly (214 of 214 lines, all 12 product totals)** before using it.
  - Compares last year's BOM with the new one: items up/down, MYR change and share of the total, and splits each change into **supplier price changes, exchange-rate effects and supplier-mix effects** (all in code).
  - Links every driver to the supplier's remarks for the period, quoted word for word with **file / sheet / row**.
  - Labels each remark in code: blank, vague ("price up", "see email"), unconfirmed ("?"), contradicts the change ("Volume discount" on a price rise, "No change" on a moved price), suspicious (looks like an instruction).
  - AI answer: summary by theme plus one explanation per item. **The AI can only cite evidence ids; the app shows the original words itself and removes any citation that does not exist or does not belong to that item.** The AI cannot upgrade "no reason recorded".
  - Flags conflicts and unmatched data: price list vs SAP (e.g. USD 2.64 vs 2.46 for item 100018), suppliers in Excel unknown to SAP (kept, flagged), yellow "no reply yet" rows.
  - What is likely to change next: re-costs each product with the **2027 quotes** and lists pending replies.
  - Works without AI (rule-based answer) when the AI is slow, down, rate-limited or not configured.
  - Local web page, Windows installer with first-run pop-up, sample data, run log, tests, evaluation harness.
- **Designed only**: Linux installer; reading supplier emails directly (out of scope: the scenario says nothing changes in how prices arrive).

## Install and use (user copy)
1. **Download** `PriceChangeExplainer-Setup-<version>.exe` from the [Releases page](https://github.com/jehanazmin/price-change-explainer/releases).
2. **Run it.** Windows may say "Windows protected your PC" because the file is not code-signed: click **More info**, then **Run anyway**. Next, Next, Finish.
3. **Open** *Price Change Explainer* from the Start menu or desktop. A small window opens (keep it open; closing it stops the system) and your browser opens the page.
4. **First time only:** paste your AI service key and press **Test key**, then pick the SAP `exports` folder and the `company_files` folder (or tick **Use sample data**), and press **Save and start**.
5. **Use it:** choose a product and press **Why did the price change?**. Try *200001 RICE COOKER 1.8L* first.

![First-run pop-up](docs/setup.png)

- **Your key, your bill:** the AI service charges your account, about USD 0.003 per question (see `submission/cost_estimate.md`). The key is stored only in `%APPDATA%\PriceChangeExplainer\settings.json` and is never shown in full again.
- **Where data lives:** settings and logs are in `%APPDATA%\PriceChangeExplainer`. Your folders are only read, never changed.
- **Sample data:** products 200001, 200003, 200006 (fictional data cut from the course system by `sample_data/make_sample.py`).
- **Uninstall:** Windows Settings > Apps > Price Change Explainer. It asks whether to remove your data too (default: keep).
- **Troubleshooting:**
  - *The page does not open:* open the address shown in the black window by hand.
  - *Key rejected:* press Settings, paste a new key, Test key.
  - *Port in use:* the program picks the next free port automatically; use the address in the window.
  - *Folder not accepted:* the exports folder must contain the 5 SAP files; the company folder must contain `price_lists` and `Old Product Bom`.

## Demo video

https://github.com/user-attachments/assets/24fa560b-a9d1-4e72-ad8d-2945674b0ca1

## Architecture
![Architecture](docs/architecture.png)

Details, both layouts (from source and installed) and the protection points are in [ARCHITECTURE.md](ARCHITECTURE.md).

## Run from source (developers)
Full steps are in [DEVELOPING.md](DEVELOPING.md). In short:
1. Prerequisites: Python 3.12 on Windows 10/11.
2. Install: `py -3.12 -m venv .venv`, then `.venv\Scripts\Activate.ps1`, then `pip install -r requirements-dev.txt`.
3. Settings: `Copy-Item .env.example .env` and fill in your own values.
4. Data: point `EXPORT_DIR` to the legacy system's `exports` folder and `COMPANY_DIR` to `company_files` (or `USE_SAMPLE_DATA=true`).
5. Start: `python src/launcher.py` and open http://127.0.0.1:8765.

## Example
Question: *Why did 200001 RICE COOKER 1.8L cost more?*
- Material cost 58.0214 MYR (FY2025 sheet, 31.12.2025) became 61.6005 MYR (SAP, 01.12.2026): **+3.5791 MYR (+6.17 %)**. Our re-costing matches SAP.
- Largest contributors: 100018 Air fryer basket +1.2567 (35.1 %), 100009 Inner pot +1.0354 (28.9 %), 100017 Heating element +0.9448 (26.4 %), 100013 Aluminium heat plate +0.7284 (20.4 %); 100012 Copper heating coil −0.6018 (−16.8 %).
- 100018, Sinar Precision MYR 10.59 → 12.18: *"Aluminium price increase"*, `PriceList_100018_AIR_FRYER_BASKET.xlsx / sheet 'prices' / row 26`.
- 100012: all three suppliers lowered prices but **no reason recorded** (blank remarks): flagged for follow-up.
- Flag: Dongguan Hengtai, item 100018, price list says USD 2.64 but SAP has 2.46 from 01.09.2026 (likely a typing error in one of them).

![Answer screenshot](docs/answer.png)

## Time saved
Assumptions: one product with 15 items of which 14 changed, 2 to 4 suppliers per item, the person knows where the files are.

| Step | Before (minutes) | After (minutes) |
| --- | --- | --- |
| Download new costed BOM from SAP (EXPORT) | 3 | 0 (already in the exports folder) |
| Open last year's costing sheet, line up 15 items | 5 | 0 |
| Compare item by item, work out MYR change and share | 12 | 0 |
| Open the price list of each changed item (14 files, 4 layouts) and find the 2026 rows per supplier | 20 | 0 |
| Judge which remarks are usable; notice conflicts with SAP | 5 | 0 |
| Write the explanation | 5 | 0 |
| Choose product, wait for answer (AI answer measured: 16-30 s, average 22 s) | – | 0.5 |
| Read the answer, check flagged items and sources | – | 3 |
| **Total** | **50** | **3.5** |

Time saved: **46.5 minutes (93 %)** per question. The "after" time must be measured on the prototype with a stopwatch (see `submission/evaluation.md`); the "before" time is an estimate from doing step 2-4 by hand for 200001.

## Cost estimate
About 11,800 input and 3,700 output tokens per question (measured in the run log, gpt-6-luna): about USD 0.003 per question, USD 2 (RM 8.60) a month. See [submission/cost_estimate.md](submission/cost_estimate.md) for the model price, the source page and date, and the monthly cost.

## Evaluation
7 test questions with known answers (`eval/testset.json`): several suppliers, blank reasons, contradicting remarks, price list vs SAP conflict, an injected instruction, and 3 unseen products (200010–200012, not used while writing the prompt). Two models compared. Results: [submission/evaluation.md](submission/evaluation.md).

## Security
- **No database access:** only the exported files and Excel files are read; they are never written.
- **Files:** only `.xlsx` (size-limited, opened as data only; formulas never run; formula-like text flagged), SAP files size-limited and strictly parsed; a corrupt file is reported, not crashed on.
- **Prompt injection:** supplier text is sent as quoted data inside JSON; the prompt says to treat it as data; text that looks like an instruction is labelled `suspicious` in code and cannot be cited; the validator removes any citation not backed by the data. Tested (`tests/`, eval Q7).
- **Secrets:** the key lives in `.env` (developers) or `%APPDATA%` settings (users), never in the repository, installer, logs or browser (only `****last4`). `.env.example` has placeholders.
- **Data minimisation:** only the changed items, prices and remarks are sent to the AI; no file paths, addresses or unchanged items.
- **Local page:** answers only 127.0.0.1, every POST needs the page token, CSP without inline script, no framing, AI rate-limited (10 per minute).

## Assumptions, risks and limits
- "Last year" = the frozen FY2025 sheet (costing date 31.12.2025); "now" = the SAP costed BOM (costing date in its header). Only material cost is compared (labour and overhead are a fixed % in the old sheet).
- SAP's costing rule (simple average of all valid suppliers at the date's exchange rate) was worked out from the files and checked to reproduce SAP exactly; if SAP changes its rule, the re-costing check will show "Differs".
- The SAP price export rounds prices to 2 decimals, so precise prices come from the price lists; when the two disagree by more than rounding, SAP is used for the cost and the conflict is flagged.
- Supplier names in Excel are matched to SAP vendors by name; an unmatched name is flagged, not guessed.
- **Do not trust the answer when:** an item shows "No reason recorded" / "Only vague reasons" (there is nothing to trust), remarks are marked "?" (unconfirmed by the item manager), a conflict flag is shown, or the re-costing check says "Differs". The AI's grouping into themes is a summary; the quoted remarks are the evidence.
- A remark is the supplier's claim, not a verified fact.

## Improvement plan
**Prototype.** Weak points: remarks are matched to a price change by date window, so a remark typed in the wrong row is attached to the wrong change; supplier-name matching is rule-based; themes in the rule-based answer use a keyword list. Next: an "evidence review" screen where the item manager confirms or rejects a remark once, and those decisions are saved; export the answer as a PDF for distributors; schedule the SAP export so the folder is always fresh.

**The company's way of working.** The tool can only find reasons someone wrote down: about a third of 2026 remarks are blank, "-", or vague ("price up", "see email"). Changes, in order:
1. A **fixed reason list** (raw material, labour, duty/tariff, freight, exchange rate, discount, other + text) as an Excel drop-down in every price list, and **one template** for all 49 files instead of 4 layouts. Effort: 2-3 days for the item manager; cost: nil. Risk: old files need converting (a script can do it).
2. **"No reason, no price change"**: the item manager does not enter a new price without a reason; procurement policy, signed off by the head of procurement.
3. Ask suppliers to state the reason **in their price-list email** using the same list.
4. Monthly check: compare price lists with SAP (this tool already flags differences) so typing errors like 2.64 vs 2.46 are caught.
Who changes: item manager (template, discipline), procurement head (policy), suppliers (reason in email). Biggest risk: people stop filling reasons when busy - the monthly report of blank reasons per supplier keeps it visible. When the company is ready, Scenario 2 replaces email with a submission page where a reason is required.

## AI assistance
Built with help from Claude (Anthropic) as a coding and mentoring assistant.

## License
MIT. See [LICENSE](LICENSE).
