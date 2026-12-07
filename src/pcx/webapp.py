"""Local web app (FastAPI). Serves one page and a small JSON API on 127.0.0.1 only.

Protection points:
  * only requests from 127.0.0.1 are answered (the app also binds to 127.0.0.1)
  * every POST needs the per-start token embedded in the page (blocks other websites / CSRF)
  * security headers: CSP, no sniffing, no framing
  * the AI key is never returned to the browser (only ****last4)
  * AI calls are rate limited
"""
from __future__ import annotations

import secrets
import threading
import time
from collections import deque
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, Field

from . import settings as cfg
from .compare import compare
from .explain import explain, fallback_answer, mock_model
from .llm import LLMClient
from .model import EXPORT_FILES, load

TOKEN = secrets.token_urlsafe(24)
AI_CALLS_PER_MINUTE = 10
_ai_calls: deque[float] = deque()
_state = {"data": None, "error": None, "loaded_from": None}
_lock = threading.Lock()

app = FastAPI(title="Price Change Explainer", docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def guard(request: Request, call_next):
    host = request.client.host if request.client else ""
    if host not in ("127.0.0.1", "::1", "testclient"):
        return JSONResponse({"error": "local access only"}, status_code=403)
    if request.method == "POST" and request.headers.get("x-token") != TOKEN:
        return JSONResponse({"error": "missing or wrong page token; reload the page"}, status_code=403)
    if int(request.headers.get("content-length") or 0) > 64_000:
        return JSONResponse({"error": "request too large"}, status_code=413)
    resp = await call_next(request)
    resp.headers["Content-Security-Policy"] = ("default-src 'self'; script-src 'self'; "
                                               "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                                               "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Cache-Control"] = "no-store"
    return resp


def _data(force: bool = False):
    s = cfg.load_settings()
    if not s.configured:
        raise HTTPException(409, "first-run setup not completed")
    folders = s.data_folders()
    with _lock:
        if force or _state["data"] is None or _state["loaded_from"] != folders:
            try:
                _state["data"], _state["error"] = load(*folders), None
            except Exception as exc:  # noqa: BLE001 - shown in plain words
                _state["data"], _state["error"] = None, f"{type(exc).__name__}: {exc}"
            _state["loaded_from"] = folders
        if _state["data"] is None:
            raise HTTPException(422, f"could not read the data folders: {_state['error']}")
        return _state["data"], s


def _static(name: str) -> Path:
    return Path(__file__).resolve().parent / "static" / name


@app.get("/", response_class=HTMLResponse)
def index():
    return _static("index.html").read_text(encoding="utf-8").replace("__TOKEN__", TOKEN)


@app.get("/app.js")
def app_js():
    return Response(_static("app.js").read_text(encoding="utf-8"), media_type="text/javascript")


@app.get("/api/status")
def status():
    s = cfg.load_settings()
    return {"settings": s.public(), "ai_calls_per_minute": AI_CALLS_PER_MINUTE}


@app.get("/api/products")
def products():
    d, _ = _data()
    return {"products": [{"id": p, "name": n, "has_old_bom": p in d.old_boms} for p, n in d.products()],
            "costing_date": d.costing_date.isoformat() if d.costing_date else None,
            "problems": d.problems[:200], "cleaned": _cleaned_summary(d.cleaned)}


def _cleaned_summary(cleaned: list[str]) -> dict:
    """Group the automatic fixes by kind for one quiet line on the page; details stay available."""
    kinds = {"price typed as text": "prices typed as text (e.g. 'MYR 8.14')", "price unit typed as": "price units written as 'pc' (read as per 1)"}
    counts: dict[str, int] = {}
    for c in cleaned:
        label = next((v for k, v in kinds.items() if k in c), "other formatting")
        counts[label] = counts.get(label, 0) + 1
    return {"total": len(cleaned), "by_kind": counts, "rows": cleaned[:300]}


class ExplainIn(BaseModel):
    product: str = Field(pattern=r"^\d{1,18}$")
    use_ai: bool = True


@app.post("/api/explain")
def do_explain(body: ExplainIn):
    d, s = _data()
    try:
        c = compare(d, body.product)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    if body.use_ai and s.get("LLM_PROVIDER") in ("mock", "none"):
        body.use_ai, no_ai_note = False, "no AI service configured (rule-based mode)"
    else:
        no_ai_note = None
    if body.use_ai:
        now = time.monotonic()
        while _ai_calls and now - _ai_calls[0] > 60:
            _ai_calls.popleft()
        if len(_ai_calls) >= AI_CALLS_PER_MINUTE:
            use_ai, note = False, "AI rate limit reached; showing the rule-based answer"
        else:
            _ai_calls.append(now)
            use_ai, note = True, None
    else:
        use_ai, note = False, None
    if use_ai:
        answer = explain(c, LLMClient.from_settings(s, mock_fn=mock_model), log_dir=s.log_dir(), settings=s)
    else:
        answer = fallback_answer(c, note or no_ai_note or "AI switched off by the user")
    return {"comparison": c.to_dict(), "answer": answer.__dict__}


@app.post("/api/reload")
def reload_data():
    d, _ = _data(force=True)
    return {"ok": True, "problems": len(d.problems)}


# ------------------------------------------------------------- first-run setup
class KeyIn(BaseModel):
    provider: str = Field(pattern=r"^(openai|anthropic|mock)$")
    model: str = Field(min_length=1, max_length=100)
    api_key: str = Field(default="", max_length=300)
    base_url: str = Field(default="", max_length=300)


@app.post("/api/setup/test-key")
def test_key(body: KeyIn):
    s = cfg.load_settings()
    key = body.api_key or s.get("LLM_API_KEY") or ""
    ok, msg = LLMClient(body.provider, key, body.model, body.base_url or None, timeout=15, retries=0).test_key()
    return {"ok": ok, "message": msg}


class FolderIn(BaseModel):
    path: str = Field(min_length=1, max_length=500)
    kind: str = Field(pattern=r"^(exports|company)$")


@app.post("/api/setup/check-folder")
def check_folder(body: FolderIn):
    p = Path(body.path)
    if not p.is_dir():
        return {"ok": False, "message": "This folder does not exist."}
    if body.kind == "exports":
        found = [f for f in EXPORT_FILES.values() if (p / f).is_file()]
        ok = len(found) == len(EXPORT_FILES)
        msg = f"Found {len(found)} of {len(EXPORT_FILES)} SAP export files." + ("" if ok else " Missing: " + ", ".join(sorted(set(EXPORT_FILES.values()) - set(found))))
    else:
        pl = len(list((p / "price_lists").glob("*.xlsx"))) if (p / "price_lists").is_dir() else 0
        ob = len(list((p / "Old Product Bom").glob("*.xlsx"))) if (p / "Old Product Bom").is_dir() else 0
        ok = pl > 0 and ob > 0
        msg = f"Found {pl} price lists and {ob} old product BOM files." + ("" if ok else " Expected sub-folders 'price_lists' and 'Old Product Bom'.")
    return {"ok": ok, "message": msg}


@app.post("/api/setup/pick-folder")
def pick_folder():
    """Opens a native folder picker on this computer (the server runs on the user's PC)."""
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        path = filedialog.askdirectory()
        root.destroy()
        return {"path": path or ""}
    except Exception:  # noqa: BLE001 - no GUI available: user types the path
        return {"path": "", "message": "Folder picker not available; type the path instead."}


class SaveIn(BaseModel):
    provider: str = Field(pattern=r"^(openai|anthropic|mock)$")
    model: str = Field(min_length=1, max_length=100)
    api_key: str = Field(default="", max_length=300)
    base_url: str = Field(default="", max_length=300)
    use_sample: bool = False
    export_dir: str = Field(default="", max_length=500)
    company_dir: str = Field(default="", max_length=500)


@app.post("/api/setup/save")
def save(body: SaveIn):
    s = cfg.load_settings()
    key = body.api_key or s.get("LLM_API_KEY") or ""
    if body.provider != "mock":
        ok, msg = LLMClient(body.provider, key, body.model, body.base_url or None, timeout=15, retries=0).test_key()
        if not ok:
            return {"ok": False, "message": "Key test failed: " + msg}
    if not body.use_sample:
        for path, kind in ((body.export_dir, "exports"), (body.company_dir, "company")):
            r = check_folder(FolderIn(path=path or ".", kind=kind))
            if not r["ok"]:
                return {"ok": False, "message": r["message"]}
    cfg.save_settings({"LLM_PROVIDER": body.provider, "LLM_MODEL": body.model, "LLM_API_KEY": key,
                       "LLM_BASE_URL": body.base_url, "USE_SAMPLE_DATA": "true" if body.use_sample else "false",
                       "EXPORT_DIR": body.export_dir, "COMPANY_DIR": body.company_dir})
    with _lock:
        _state["data"] = None
    return {"ok": True, "message": "Saved."}
