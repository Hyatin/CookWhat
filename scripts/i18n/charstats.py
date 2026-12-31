"""Local-only character statistics for translation cost estimation.

Counts source-text characters that actually need translation across all
active recipes, split by direction (zh->en / en->zh) and field category.
No API calls. Excludes: already-translated fields, ingredient names
(canonical library), JSON/prompt overhead, and strings with no
translatable letters (pure numbers/units/punctuation).

Reports totals before and after exact-string deduplication.
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

from .prepare import SOURCE_LOCALE, TARGET_LOCALE, build_work_item, open_db

# field category per user's cost model
CATEGORIES = {
    "name_variant": "菜名",
    "name_dish": "菜名",
    "description": "简介",
    "step.instruction": "步骤",
    "step.tips": "备注",
    "ing.quantity_text": "食材描述",
    "ing.notes": "备注",
}

_NO_LETTER_RE = re.compile(r"[^\W\d_]", re.UNICODE)  # any letter incl. CJK


def needs_translation(text: str) -> bool:
    """False for empty or letter-less strings (pure numbers/punct/units tokens)."""
    t = (text or "").strip()
    return bool(t) and bool(_NO_LETTER_RE.search(t))


def collect(con: sqlite3.Connection) -> dict:
    ids = [r[0] for r in con.execute(
        "SELECT id FROM recipe_variants WHERE status='active' ORDER BY id")]
    rows = []
    for rid in ids:
        item = build_work_item(con, rid)
        if item is None:
            continue
        p = item.payload
        fields: list[tuple[str, str]] = []
        if p.get("name_variant"):
            fields.append(("name_variant", p["name_variant"]))
        if p.get("name_dish"):
            fields.append(("name_dish", p["name_dish"]))
        if p.get("description"):
            fields.append(("description", p["description"]))
        for s in p.get("steps") or []:
            if s.get("instruction"):
                fields.append(("step.instruction", s["instruction"]))
            if s.get("tips"):
                fields.append(("step.tips", s["tips"]))
        for i in p.get("ingredients") or []:
            if i.get("quantity_text"):
                fields.append(("ing.quantity_text", i["quantity_text"]))
            if i.get("notes"):
                fields.append(("ing.notes", i["notes"]))
        for key, text in fields:
            if not needs_translation(text):
                continue
            rows.append((item.direction, CATEGORIES[key], text))
    return {"rows": rows, "recipes": len(ids)}


def summarize(rows: list[tuple[str, str, str]]) -> dict:
    out: dict = {
        "by_direction": {},
        "total": {
            "chars_before_dedup": 0, "chars_after_exact_dedup": 0,
            "utf8_bytes_before_dedup": 0, "field_instances": 0,
        },
    }
    global_seen: set[str] = set()
    global_dedup_chars = 0
    for direction in ("en2zh", "zh2en"):
        sub = [r for r in rows if r[0] == direction]
        by_cat: dict[str, dict] = {}
        seen: set[str] = set()
        dedup_chars = 0
        chars = 0
        nbytes = 0
        for _, cat, text in sub:
            n = len(text)
            chars += n
            nbytes += len(text.encode("utf-8"))
            d = by_cat.setdefault(cat, {
                "chars": 0, "utf8_bytes": 0, "instances": 0, "dedup_chars": 0})
            d["chars"] += n
            d["utf8_bytes"] += len(text.encode("utf-8"))
            d["instances"] += 1
            if text not in seen:
                seen.add(text)
                d["dedup_chars"] += n
                dedup_chars += n
            if text not in global_seen:
                global_seen.add(text)
                global_dedup_chars += n
        out["by_direction"][direction] = {
            "field_instances": len(sub),
            "chars_before_dedup": chars,
            "chars_after_exact_dedup": dedup_chars,
            "utf8_bytes_before_dedup": nbytes,
            "by_category": by_cat,
        }
        t = out["total"]
        t["chars_before_dedup"] += chars
        t["utf8_bytes_before_dedup"] += nbytes
        t["field_instances"] += len(sub)
    out["total"]["chars_after_exact_dedup"] = global_dedup_chars
    return out


def run(db_path: Path, out_path: Path) -> dict:
    con = open_db(db_path)
    data = collect(con)
    con.close()
    res = summarize(data["rows"])
    res["active_variants_scanned"] = data["recipes"]
    res["note"] = (
        "chars = Unicode codepoints of in-scope source text only; excludes "
        "translated fields, ingredient names (canonical library), empty/"
        "letter-less strings, JSON and prompt overhead. dedup = exact string."
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    return res
