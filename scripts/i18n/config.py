"""CookWhat 1.5.0 bilingual content — batch translation configuration.

Design rules (see docs/recovery/PRODUCT_SPRINT_01.md and CLAUDE.md §15a):
- zero secrets in logs; API key comes from env or the local router config
- structured, resumable, cacheable jobs keyed by content hash
- ingredient names always come from the canonical 3631-ingredient library
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from pathlib import Path

# Bump when prompt/schema changes invalidate cached jobs.
PROMPT_VERSION = "i18n-recipe-v2"

DEFAULT_MODEL = "mimo-v2.6-pro"
DEFAULT_BASE_URL = "https://token-plan-cn.xiaomimimo.com/v1"
CCR_CONFIG_DB = Path.home() / ".claude-code-router" / "config.sqlite"
CCR_PROVIDER_ID = "xiaomi-token-plan-china"

DEFAULT_WORKERS = 3
MIN_REQUEST_INTERVAL_S = 0.4
MAX_ATTEMPTS = 4
REQUEST_TIMEOUT_S = 600

SUPPORTED_SOURCES = {"foodcom", "xiachufang", "recipenlg"}


def resolve_api_key() -> str:
    """Return the MiMo API key without ever printing it.

    Order: MIMO_API_KEY env var, else the provider key stored locally by
    claude-code-router (same Xiaomi Token Plan credential — no extra channel).
    """
    key = os.environ.get("MIMO_API_KEY", "").strip()
    if key:
        return key
    if CCR_CONFIG_DB.exists():
        con = sqlite3.connect(f"file:{CCR_CONFIG_DB}?mode=ro", uri=True)
        try:
            row = con.execute(
                "SELECT value_json FROM app_config WHERE key='default'"
            ).fetchone()
            if row:
                cfg = json.loads(row[0])
                for prov in cfg.get("Providers", []):
                    if prov.get("id") == CCR_PROVIDER_ID:
                        k = (prov.get("api_key") or "").strip()
                        if k:
                            return k
        finally:
            con.close()
    raise RuntimeError(
        "MiMo API key not found: set MIMO_API_KEY or keep claude-code-router config"
    )


def resolve_base_url() -> str:
    return os.environ.get("MIMO_API_BASE", DEFAULT_BASE_URL).rstrip("/")


def content_hash(payload: dict) -> str:
    blob = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def job_id_for(recipe_id: int, direction: str, source_hash: str, model: str) -> str:
    raw = f"{recipe_id}|{direction}|{source_hash}|{PROMPT_VERSION}|{model}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
