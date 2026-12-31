"""Work-item extraction and stratified sampling from the 1.4.3 recipe DB copy.

Read-only against the database. Produces:
- inventory stats (missing zh/en per field family)
- stratified sample manifest (sources × length × complexity)
- per-recipe source payloads (name, description, ingredient lines, steps)
"""

from __future__ import annotations

import json
import random
import sqlite3
from pathlib import Path

from .config import SUPPORTED_SOURCES, content_hash

SOURCE_LOCALE = {"foodcom": "en", "recipenlg": "en", "xiachufang": "zh-CN"}
TARGET_LOCALE = {"en": "zh-CN", "zh-CN": "en"}


def open_db(path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def _nonempty(s) -> bool:
    return bool((s or "").strip())


def inventory(con: sqlite3.Connection) -> dict:
    """Bilingual gap statistics for the report."""
    q = lambda sql: con.execute(sql).fetchall()  # noqa: E731

    stats: dict = {}

    rows = q("""
        SELECT COUNT(*) total,
               SUM(CASE WHEN EXISTS(SELECT 1 FROM recipe_variant_names n
                     WHERE n.recipe_id=rv.id AND n.locale LIKE 'zh%') THEN 1 ELSE 0 END) zh,
               SUM(CASE WHEN EXISTS(SELECT 1 FROM recipe_variant_names n
                     WHERE n.recipe_id=rv.id AND n.locale LIKE 'en%') THEN 1 ELSE 0 END) en
        FROM recipe_variants rv WHERE rv.status='active'""")
    r = rows[0]
    stats["recipe_variant_names"] = {
        "total": r["total"], "has_zh": r["zh"], "has_en": r["en"],
        "missing_zh": r["total"] - r["zh"], "missing_en": r["total"] - r["en"],
    }

    rows = q("""
        SELECT COUNT(*) total,
               SUM(CASE WHEN EXISTS(SELECT 1 FROM dish_names n
                     WHERE n.dish_id=d.id AND n.locale LIKE 'zh%') THEN 1 ELSE 0 END) zh,
               SUM(CASE WHEN EXISTS(SELECT 1 FROM dish_names n
                     WHERE n.dish_id=d.id AND n.locale LIKE 'en%') THEN 1 ELSE 0 END) en
        FROM dishes d""")
    r = rows[0]
    stats["dish_names"] = {
        "total": r["total"], "has_zh": r["zh"], "has_en": r["en"],
        "missing_zh": r["total"] - r["zh"], "missing_en": r["total"] - r["en"],
    }

    rows = q("""
        SELECT COUNT(*) total,
               SUM(CASE WHEN zh.step_id IS NOT NULL THEN 1 ELSE 0 END) zh,
               SUM(CASE WHEN en.step_id IS NOT NULL THEN 1 ELSE 0 END) en
        FROM recipe_steps s
        LEFT JOIN (SELECT DISTINCT step_id FROM recipe_step_texts
                   WHERE locale LIKE 'zh%' AND TRIM(COALESCE(instruction,''))<>'') zh
             ON zh.step_id = s.id
        LEFT JOIN (SELECT DISTINCT step_id FROM recipe_step_texts
                   WHERE locale LIKE 'en%' AND TRIM(COALESCE(instruction,''))<>'') en
             ON en.step_id = s.id""")
    r = rows[0]
    stats["recipe_steps"] = {
        "total": r["total"], "has_zh": r["zh"], "has_en": r["en"],
        "missing_zh": r["total"] - r["zh"], "missing_en": r["total"] - r["en"],
    }

    rows = q("""
        SELECT COUNT(*) total,
               SUM(CASE WHEN zh.id IS NOT NULL THEN 1 ELSE 0 END) zh,
               SUM(CASE WHEN en.id IS NOT NULL THEN 1 ELSE 0 END) en
        FROM recipe_ingredients i
        LEFT JOIN (SELECT recipe_ingredient_id, MIN(id) id FROM recipe_ingredient_texts
                   WHERE locale LIKE 'zh%'
                     AND (TRIM(COALESCE(quantity_text,''))<>'' OR TRIM(COALESCE(notes,''))<>'')
                   GROUP BY recipe_ingredient_id) zh ON zh.recipe_ingredient_id=i.id
        LEFT JOIN (SELECT recipe_ingredient_id, MIN(id) id FROM recipe_ingredient_texts
                   WHERE locale LIKE 'en%'
                     AND (TRIM(COALESCE(quantity_text,''))<>'' OR TRIM(COALESCE(notes,''))<>'')
                   GROUP BY recipe_ingredient_id) en ON en.recipe_ingredient_id=i.id""")
    r = rows[0]
    stats["recipe_ingredient_texts"] = {
        "total": r["total"], "has_zh": r["zh"], "has_en": r["en"],
        "missing_zh": r["total"] - r["zh"], "missing_en": r["total"] - r["en"],
    }

    rows = q("""
        SELECT COUNT(*) total,
               SUM(CASE WHEN zh.id IS NOT NULL THEN 1 ELSE 0 END) zh,
               SUM(CASE WHEN en.id IS NOT NULL THEN 1 ELSE 0 END) en
        FROM recipe_steps s
        LEFT JOIN (SELECT step_id, MIN(id) id FROM recipe_step_texts
                   WHERE locale LIKE 'zh%' AND TRIM(COALESCE(tips,''))<>''
                   GROUP BY step_id) zh ON zh.step_id=s.id
        LEFT JOIN (SELECT step_id, MIN(id) id FROM recipe_step_texts
                   WHERE locale LIKE 'en%' AND TRIM(COALESCE(tips,''))<>''
                   GROUP BY step_id) en ON en.step_id=s.id""")
    r = rows[0]
    stats["step_tips_notes"] = {
        "total": r["total"], "has_zh": r["zh"], "has_en": r["en"],
        "missing_zh": r["total"] - r["zh"], "missing_en": r["total"] - r["en"],
    }

    # 简介/description: canonical schema has no description column; the only
    # source is phase_ii_frozen_recipe.raw_json.description (source language).
    desc = {"frozen_recipes": 0, "with_description": 0, "by_locale": {}}
    for (loc, raw) in q("SELECT original_locale, raw_json FROM phase_ii_frozen_recipe"):
        desc["frozen_recipes"] += 1
        try:
            d = (json.loads(raw).get("description") or "").strip()
        except Exception:
            d = ""
        if d:
            desc["with_description"] += 1
            desc["by_locale"][loc] = desc["by_locale"].get(loc, 0) + 1
    qwen = {"receipts": 0, "intro_zh_drafts": 0, "intro_en_drafts": 0}
    for (raw,) in q("SELECT receipt FROM phase_ii_qwen_archive"):
        qwen["receipts"] += 1
        try:
            e = (json.loads(raw).get("enhancement") or {})
        except Exception:
            e = {}
        if _nonempty(e.get("intro_zh")):
            qwen["intro_zh_drafts"] += 1
        if _nonempty(e.get("intro_en")):
            qwen["intro_en_drafts"] += 1
    stats["description_intro"] = {
        "canonical_storage": "absent (no description column in canonical schema)",
        "frozen_source": desc,
        "qwen_draft_archive": qwen,
    }

    rows = q("""
        SELECT COALESCE(rs.name,'(null)') src, COUNT(*) n,
               SUM(CASE WHEN EXISTS(SELECT 1 FROM recipe_variant_names x
                     WHERE x.recipe_id=rv.id AND x.locale LIKE 'zh%') THEN 1 ELSE 0 END) zh,
               SUM(CASE WHEN EXISTS(SELECT 1 FROM recipe_variant_names x
                     WHERE x.recipe_id=rv.id AND x.locale LIKE 'en%') THEN 1 ELSE 0 END) en
        FROM recipe_variants rv LEFT JOIN recipe_sources rs ON rs.id=rv.source_id
        GROUP BY src ORDER BY n DESC""")
    stats["by_source"] = [
        {"source": r["src"], "variants": r["n"], "has_zh_name": r["zh"], "has_en_name": r["en"]}
        for r in rows
    ]
    return stats


class WorkItem:
    __slots__ = ("recipe_id", "dish_id", "source_family", "direction",
                 "source_locale", "target_locale", "payload", "source_hash",
                 "n_steps", "n_ings", "has_description")

    def __init__(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)

    def as_manifest_row(self) -> dict:
        return {
            "recipe_id": self.recipe_id,
            "dish_id": self.dish_id,
            "source_family": self.source_family,
            "direction": self.direction,
            "source_locale": self.source_locale,
            "target_locale": self.target_locale,
            "source_hash": self.source_hash,
            "n_steps": self.n_steps,
            "n_ingredients": self.n_ings,
            "has_description": self.has_description,
        }


def build_work_item(con: sqlite3.Connection, recipe_id: int) -> WorkItem | None:
    """Assemble the translation payload for one recipe variant (read-only).

    Field sentinel values in the payload:
      null  -> out of scope (already translated, or no separate dish name)
      ""    -> source text empty; must stay empty (no fabrication)
      text  -> needs translation
    """
    row = con.execute(
        """SELECT rv.id, rv.dish_id, COALESCE(rs.name,'') src,
                  f.original_locale, f.raw_json
           FROM recipe_variants rv
           LEFT JOIN recipe_sources rs ON rs.id=rv.source_id
           LEFT JOIN phase_ii_frozen_recipe f ON f.recipe_id=rv.id
           WHERE rv.id=? AND rv.status='active'""",
        (recipe_id,),
    ).fetchone()
    if row is None:
        return None
    family = row["src"]
    if family not in SUPPORTED_SOURCES:
        return None
    src_locale = SOURCE_LOCALE[family]
    tgt_locale = TARGET_LOCALE[src_locale]

    def text_row(table: str, key: str, ref_id: int, locale: str):
        return con.execute(
            f"SELECT * FROM {table} WHERE {key}=? AND locale=?",
            (ref_id, locale),
        ).fetchone()

    def name_row(table: str, key: str, ref_id: int, locale: str):
        return con.execute(
            f"SELECT name FROM {table} WHERE {key}=? AND locale=? ORDER BY is_primary DESC",
            (ref_id, locale),
        ).fetchone()

    def scoped(src_val: str | None, tgt_exists: bool) -> str | None:
        """Field goes to the model only when it lacks a qualified target."""
        if tgt_exists:
            return None
        return (src_val or "")

    # -- names --------------------------------------------------------
    v_src = name_row("recipe_variant_names", "recipe_id", recipe_id, src_locale)
    v_tgt = name_row("recipe_variant_names", "recipe_id", recipe_id, tgt_locale)
    name_variant = scoped((v_src["name"] if v_src else "") or "", bool(v_tgt))
    if not name_variant:
        return None  # already translated, or no source name to work from

    d_src = name_row("dish_names", "dish_id", row["dish_id"], src_locale)
    d_tgt = name_row("dish_names", "dish_id", row["dish_id"], tgt_locale)
    d_src_name = ((d_src["name"] if d_src else "") or "").strip()
    if d_tgt or not d_src_name or d_src_name == name_variant:
        name_dish = None  # already translated, absent, or mirrors variant name
    else:
        name_dish = d_src_name

    # -- description (简介): only source-language copy exists ----------
    description = ""
    if row["raw_json"]:
        try:
            description = (json.loads(row["raw_json"]).get("description") or "").strip()
        except Exception:
            description = ""
    description = scoped(description, False)  # no qualified target exists

    # -- ingredient lines ---------------------------------------------
    ings = []
    for i, ir in enumerate(con.execute(
        """SELECT ri.id, ri.ingredient_id FROM recipe_ingredients ri
           WHERE ri.recipe_id=? ORDER BY ri.sort_order, ri.id""",
        (recipe_id,),
    ).fetchall(), start=1):
        s_row = text_row("recipe_ingredient_texts", "recipe_ingredient_id", ir["id"], src_locale)
        t_row = text_row("recipe_ingredient_texts", "recipe_ingredient_id", ir["id"], tgt_locale)
        nm = name_row("ingredient_names", "ingredient_id", ir["ingredient_id"], src_locale)
        nm_tgt = name_row("ingredient_names", "ingredient_id", ir["ingredient_id"], tgt_locale)
        ings.append({
            "index": i,
            "ingredient_id": ir["ingredient_id"],
            "name_source": (nm["name"] if nm else ir["ingredient_id"]),
            "name_target_library": (nm_tgt["name"] if nm_tgt else None),
            "quantity_text": scoped(
                (s_row["quantity_text"] if s_row else "") or "",
                bool(t_row and _nonempty(t_row["quantity_text"])),
            ),
            "notes": scoped(
                (s_row["notes"] if s_row else "") or "",
                bool(t_row and _nonempty(t_row["notes"])),
            ),
        })
    if all(it["quantity_text"] is None and it["notes"] is None for it in ings):
        ings = []

    # -- steps ---------------------------------------------------------
    steps = []
    for sr in con.execute(
        "SELECT id, step_number FROM recipe_steps WHERE recipe_id=? ORDER BY step_number, id",
        (recipe_id,),
    ).fetchall():
        s_row = text_row("recipe_step_texts", "step_id", sr["id"], src_locale)
        t_row = text_row("recipe_step_texts", "step_id", sr["id"], tgt_locale)
        steps.append({
            "number": sr["step_number"],
            "instruction": scoped(
                (s_row["instruction"] if s_row else "") or "",
                bool(t_row and _nonempty(t_row["instruction"])),
            ),
            "tips": scoped(
                (s_row["tips"] if s_row else "") or "",
                bool(t_row and _nonempty(t_row["tips"])),
            ),
        })
    if all(s["instruction"] is None and s["tips"] is None for s in steps):
        steps = []

    payload = {
        "name_variant": name_variant,
        "name_dish": name_dish,
        "description": description,
        "ingredients": ings,
        "steps": steps,
    }

    return WorkItem(
        recipe_id=recipe_id,
        dish_id=row["dish_id"],
        source_family=family,
        direction="zh2en" if src_locale.startswith("zh") else "en2zh",
        source_locale=src_locale,
        target_locale=tgt_locale,
        payload=payload,
        source_hash=content_hash(payload),
        n_steps=len(steps),
        n_ings=len(ings),
        has_description=bool(description and description is not None),
    )


def candidate_ids(con: sqlite3.Connection, family: str) -> list[int]:
    """Active variant ids of one source family missing the target name."""
    locale = SOURCE_LOCALE[family]
    tgt = TARGET_LOCALE[locale]
    rows = con.execute(
        """SELECT rv.id FROM recipe_variants rv
           JOIN recipe_sources rs ON rs.id=rv.source_id
           WHERE rv.status='active' AND rs.name=?
             AND NOT EXISTS(SELECT 1 FROM recipe_variant_names n
                            WHERE n.recipe_id=rv.id AND n.locale LIKE ?)
           ORDER BY rv.id""",
        (family, tgt.split("-")[0] + "%"),
    ).fetchall()
    return [r[0] for r in rows]


def stratified_sample(
    con: sqlite3.Connection,
    plan: dict[str, int],
    seed: int = 20261231,
    buckets: int = 3,
) -> list[WorkItem]:
    """Sample per source family, balanced across recipe-length buckets.

    plan: {family: count}. Length is measured in step count tertiles within
    each family; ingredient count adds the complexity axis inside a bucket.
    """
    rng = random.Random(seed)
    picked: list[WorkItem] = []
    for family, want in plan.items():
        ids = candidate_ids(con, family)
        metrics = {}
        for rid in ids:
            ns = con.execute(
                "SELECT COUNT(*) FROM recipe_steps WHERE recipe_id=?", (rid,)
            ).fetchone()[0]
            ni = con.execute(
                "SELECT COUNT(*) FROM recipe_ingredients WHERE recipe_id=?", (rid,)
            ).fetchone()[0]
            metrics[rid] = (ns, ni)
        ids.sort(key=lambda r: (metrics[r][0], metrics[r][1], r))
        n = len(ids)
        slices = [ids[i * n // buckets : (i + 1) * n // buckets] for i in range(buckets)]
        per = want // buckets
        extra = want - per * buckets
        for bi, sl in enumerate(slices):
            k = per + (1 if bi < extra else 0)
            if not sl or k <= 0:
                continue
            # inside a bucket spread across complexity (ingredient count)
            sl_sorted = sorted(sl, key=lambda r: (metrics[r][1], r))
            stride = max(1, len(sl_sorted) // k)
            chosen = sl_sorted[::stride][:k]
            if len(chosen) < k:
                rest = [r for r in sl_sorted if r not in chosen]
                rng.shuffle(rest)
                chosen += rest[: k - len(chosen)]
            for rid in chosen:
                item = build_work_item(con, rid)
                if item is not None:
                    picked.append(item)
    return picked
