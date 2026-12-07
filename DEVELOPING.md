# Developing

## Get the code
```powershell
git clone https://github.com/<YOUR-USERNAME>/price-change-explainer.git
cd price-change-explainer
```
To suggest a change to someone else's copy: fork on GitHub, clone your fork, open a pull request.

## Run from source (Windows PowerShell, Python 3.12)
```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
Copy-Item .env.example .env      # then edit .env: key, model, folders. Never share this file.
python src/launcher.py           # opens http://127.0.0.1:8765 (next free port if busy)
```
Data: set `EXPORT_DIR` to the legacy system's `exports` folder and `COMPANY_DIR` to its `company_files` folder,
or `USE_SAMPLE_DATA=true` to use `sample_data/`. With `LLM_PROVIDER=mock` no key is needed (rule-based answer).

Settings are read in this order: environment variables / `.env`, then `%APPDATA%\PriceChangeExplainer\settings.json`
(written by the first-run pop-up). Same names as `.env.example`.

## Tests (no AI cost)
```powershell
python -m pytest -q
```
The tests use `sample_data/` and a stand-in model, so they never call an AI service. They cover cleaning (number,
date and layout formats), the re-costing (must reproduce SAP exactly), the comparison (item changes add up), the
validator (invented citations removed, statuses not upgraded), prompt injection, the fallback, and file safety.

## Evaluation (calls the AI service: costs a few cents)
```powershell
$env:OPENAI_API_KEY="..."; $env:ANTHROPIC_API_KEY="..."
python eval/run_eval.py --exports C:\...\exports --company C:\...\company_files --model openai:<model-a> --model anthropic:<model-b>
```
Writes `submission/eval_results.json` and prints the table for `submission/evaluation.md`. Every call is logged in `logs/runs.jsonl`.

## Rebuild the sample data
```powershell
python sample_data/make_sample.py C:\...\exports C:\...\company_files
```

## Build the installer
The installer is built **on Windows** (PyInstaller does not cross-compile).
- Automatic: push a tag, e.g. `git tag v1.0.0` then `git push origin v1.0.0`. `.github/workflows/release.yml` runs the
  tests, bundles the program, builds `PriceChangeExplainer-Setup-1.0.0.exe` with Inno Setup, checks it for keys and
  attaches it to the GitHub Release.
- By hand: install [Inno Setup 6](https://jrsoftware.org/isinfo.php), then
  ```powershell
  pyinstaller --noconfirm --distpath dist --workpath build installer/PriceChangeExplainer.spec
  & "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" /DAppVersion=1.0.0 installer\PriceChangeExplainer.iss
  ```
  The file appears in `dist\`. Test it on a clean Windows PC/VM with no Python (SUBMISSION.md section 7).

## Working rules
Work on a branch and merge through a pull request; commit small; never commit `.env`, installer files, a key or
company files. Before pushing, both must print nothing:
```powershell
git ls-files | Select-String -Pattern '(^|/)\.env$'
git grep -n -I -E "sk-[A-Za-z0-9_-]{20,}"
```

## Where things live
| To change... | Edit |
| --- | --- |
| The AI instructions (bump the version line) | `prompts/explain_v1.md` |
| Reading SAP export files | `src/pcx/sap_reader.py` |
| Reading price lists (layouts, header names, dates, supplier matching) | `src/pcx/pricelist_reader.py` |
| Reading last year's costing sheets | `src/pcx/oldbom_reader.py` |
| Excel safety limits | `src/pcx/excel_safety.py` |
| The costing rule (average of suppliers, FX, rounding) | `src/pcx/model.py` |
| Comparison, drivers, remark quality labels, 2027 outlook | `src/pcx/compare.py` |
| What is sent to the AI, validation, fallback, run log | `src/pcx/explain.py` |
| AI providers, timeouts, retries | `src/pcx/llm.py` |
| Settings and where they are stored | `src/pcx/settings.py` |
| API, security headers, rate limit, first-run endpoints | `src/pcx/webapp.py` |
| The page | `src/pcx/static/index.html`, `src/pcx/static/app.js` |
| Installer | `installer/`, `.github/workflows/release.yml` |
| Test set | `eval/testset.json` |
