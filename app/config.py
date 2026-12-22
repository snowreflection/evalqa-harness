"""Configuration and defect-injection switches for EvalQA Harness.

Secrets are only ever read from the local .env file (via python-dotenv) or the
process environment. They must never be logged or written to artifacts.
"""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = BASE_DIR / "data" / "evalqa.db"
DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-chat"
APP_VERSION = "1.0.0"

# Every defect id that can be activated through BUG_INJECT_MODE.
KNOWN_BUGS = [f"BUG-{i:02d}" for i in range(1, 11)]


def load_local_env() -> None:
    """Load .env if present without failing when the file is absent."""
    try:
        from dotenv import load_dotenv
    except Exception:  # pragma: no cover - dotenv is a declared dependency
        return
    load_dotenv(BASE_DIR / ".env", override=False)


def get_bug_mode() -> str:
    """Return the active BUG_INJECT_MODE (empty string in production mode)."""
    return os.getenv("BUG_INJECT_MODE", "").strip().upper()


def is_bug_active(bug_id: str) -> bool:
    return get_bug_mode() == bug_id.upper()


def get_db_path() -> Path:
    raw = os.getenv("EVALQA_DB_PATH", "").strip()
    return Path(raw) if raw else DEFAULT_DB_PATH


def get_deepseek_api_key() -> str:
    return os.getenv("DEEPSEEK_API_KEY", "").strip()


def get_deepseek_base_url() -> str:
    return os.getenv("DEEPSEEK_BASE_URL", "").strip() or DEFAULT_BASE_URL


def get_deepseek_model() -> str:
    return os.getenv("DEEPSEEK_MODEL", "").strip() or DEFAULT_MODEL


def has_deepseek_key() -> bool:
    return bool(get_deepseek_api_key())
