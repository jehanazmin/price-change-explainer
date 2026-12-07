"""One settings loader for developers and for the installed program.

Order: environment variables (and a .env file next to the project, for developers) first, then
%APPDATA%/PriceChangeExplainer/settings.json written by the first-run pop-up.
Setting names are the same as in .env.example. The key is never logged or sent to the browser.
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path

APP_NAME = "PriceChangeExplainer"
KEYS = ["LLM_PROVIDER", "LLM_API_KEY", "LLM_MODEL", "LLM_BASE_URL", "LLM_TIMEOUT_SECONDS",
        "LLM_MAX_RETRIES", "LLM_PRICE_INPUT_PER_MTOK", "LLM_PRICE_OUTPUT_PER_MTOK",
        "EXPORT_DIR", "COMPANY_DIR", "USE_SAMPLE_DATA", "APP_PORT", "LOG_DIR"]
DEFAULTS = {"LLM_PROVIDER": "openai", "LLM_MODEL": "gpt-4o-mini", "LLM_TIMEOUT_SECONDS": "30",
            "LLM_MAX_RETRIES": "2", "APP_PORT": "8765", "USE_SAMPLE_DATA": "false"}


def app_root() -> Path:
    """Folder of the program (PyInstaller unpacks to sys._MEIPASS)."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parents[2]


def data_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    p = Path(base) / APP_NAME
    p.mkdir(parents=True, exist_ok=True)
    return p


def settings_file() -> Path:
    return data_dir() / "settings.json"


def _read_dotenv(path: Path) -> dict[str, str]:
    out = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    return out


@dataclass
class Settings:
    values: dict[str, str]
    from_env: set[str]

    def get(self, key: str, default: str | None = None) -> str | None:
        return self.values.get(key) or DEFAULTS.get(key) or default

    @property
    def configured(self) -> bool:
        has_data = self.use_sample or (self.get("EXPORT_DIR") and self.get("COMPANY_DIR"))
        return bool(self.get("LLM_API_KEY") or self.get("LLM_PROVIDER") in ("mock", "none")) and bool(has_data)

    @property
    def use_sample(self) -> bool:
        return str(self.get("USE_SAMPLE_DATA", "false")).lower() in ("1", "true", "yes")

    def data_folders(self) -> tuple[Path, Path]:
        if self.use_sample:
            root = app_root() / "sample_data"
            return root / "exports", root / "company_files"
        return Path(self.get("EXPORT_DIR")), Path(self.get("COMPANY_DIR"))

    def log_dir(self) -> Path:
        p = Path(self.get("LOG_DIR") or (app_root() / "logs" if not getattr(sys, "frozen", False) else data_dir() / "logs"))
        p.mkdir(parents=True, exist_ok=True)
        return p

    def public(self) -> dict:
        """What the browser may see: never the key, only its last 4 characters."""
        key = self.get("LLM_API_KEY") or ""
        return {"provider": self.get("LLM_PROVIDER"), "model": self.get("LLM_MODEL"),
                "key_hint": ("****" + key[-4:]) if key else "", "use_sample": self.use_sample,
                "export_dir": "" if self.use_sample else (self.get("EXPORT_DIR") or ""),
                "company_dir": "" if self.use_sample else (self.get("COMPANY_DIR") or ""),
                "configured": self.configured}


def load_settings() -> Settings:
    values: dict[str, str] = {}
    from_env: set[str] = set()
    f = settings_file()
    if f.is_file():
        try:
            values.update({k: str(v) for k, v in json.loads(f.read_text(encoding="utf-8")).items() if k in KEYS})
        except (ValueError, OSError):
            pass
    dotenv = _read_dotenv(app_root() / ".env") if not getattr(sys, "frozen", False) else {}
    for k in KEYS:
        v = os.environ.get(k) or dotenv.get(k)
        if v:
            values[k] = v
            from_env.add(k)
    return Settings(values, from_env)


def save_settings(new: dict[str, str]) -> None:
    f = settings_file()
    current = {}
    if f.is_file():
        try:
            current = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            current = {}
    current.update({k: v for k, v in new.items() if k in KEYS and v is not None})
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(current, indent=2), encoding="utf-8")
    tmp.replace(f)
