"""Phase-1 batch selection (local only, zero model quota).

Picks 1000 distinct recipes from the 23301 active translation candidates:
  P1  real photo + common home dishes              500
  P2  no photo + common high-frequency dishes      250  (zh 200 / en 50)
  P3  real photo + other recipes                   200
  P4  stratified random over the remainder          50  (zh 25 / en 25)

Real photo = raw_json.images contains a usable http(s) dish photo
(img.sndimg.com); character(0) artifacts and category placeholders are
excluded. No anonymous usage/favorites/recommendation stats exist in the
1.4.3 library, so commonness is scored heuristically (name frequency,
common ingredients, cooking simplicity, daily practicality, equipment
popularity). One variant per dish; full ranked list is kept for later
batches. Trial-100 ids are excluded (their qualified outputs are reused).
"""

from __future__ import annotations

import json
import math
import random
import re
import sqlite3
from pathlib import Path

from .prepare import SOURCE_LOCALE, TARGET_LOCALE, open_db

GROUPS = [("P1", 500), ("P2", 250), ("P3", 200), ("P4", 50)]

_NAME_CLEAN_RE = re.compile(r"[^0-9a-z一-鿿]+")


def _norm_name(s: str) -> str:
    return _NAME_CLEAN_RE.sub("", (s or "").lower())


def _tokens(s: str) -> list[str]:
    s = (s or "").lower()
    en = re.findall(r"[a-z]{2,}", s)
    zh = [s[i:i + 2] for i in range(len(s) - 1) if "一" <= s[i] <= "鿿"]
    return en + zh


class Features:
    pass


def build_features(con: sqlite3.Connection) -> list[dict]:
    """One feature row per candidate recipe (active + missing translation)."""
    rows = con.execute("""
        SELECT rv.id, rv.dish_id, COALESCE(rs.name,'') fam, rv.servings,
               rv.prep_minutes, rv.cook_minutes, rv.difficulty,
               (SELECT COUNT(*) FROM recipe_steps s WHERE s.recipe_id=rv.id) nsteps,
               (SELECT COUNT(*) FROM recipe_ingredients i WHERE i.recipe_id=rv.id) nings,
               COALESCE((SELECT n.name FROM recipe_variant_names n
                         WHERE n.recipe_id=rv.id ORDER BY n.is_primary DESC LIMIT 1),'') name
        FROM recipe_variants rv
        LEFT JOIN recipe_sources rs ON rs.id=rv.source_id
        WHERE rv.status='active'
          AND (NOT EXISTS(SELECT 1 FROM recipe_variant_names n WHERE n.recipe_id=rv.id AND n.locale LIKE 'zh%')
           OR  NOT EXISTS(SELECT 1 FROM recipe_variant_names n WHERE n.recipe_id=rv.id AND n.locale LIKE 'en%'))
        ORDER BY rv.id""").fetchall()

    # feature priors across the whole catalog
    ing_freq = dict(con.execute("""
        SELECT ingredient_id, COUNT(*) FROM recipe_ingredients GROUP BY ingredient_id"""))
    equip_freq = dict(con.execute("""
        SELECT equipment_id, COUNT(*) FROM recipe_equipment
        WHERE relation='REQUIRED' GROUP BY equipment_id"""))
    name_freq: dict[str, int] = {}
    for (nm,) in con.execute("SELECT name FROM dish_names"):
        for t in _tokens(nm):
            name_freq[t] = name_freq.get(t, 0) + 1
    # curated common-dish names (already-bilingual recipes: howtocook/V3/V4…)
    common_names = set()
    for (nm,) in con.execute("""
        SELECT n.name FROM recipe_variant_names n
        WHERE n.locale LIKE 'zh%' AND EXISTS(
          SELECT 1 FROM recipe_variant_names m WHERE m.recipe_id=n.recipe_id AND m.locale LIKE 'en%')"""):
        common_names.add(_norm_name(nm))

    ing_ids = {}
    for rid, iid in con.execute("SELECT recipe_id, ingredient_id FROM recipe_ingredients"):
        ing_ids.setdefault(rid, []).append(iid)
    req_equip = {}
    for rid, eid in con.execute(
            "SELECT recipe_id, equipment_id FROM recipe_equipment WHERE relation='REQUIRED'"):
        req_equip.setdefault(rid, []).append(eid)

    feats = []
    for rid, dish_id, fam, servings, prep, cook, diff, nsteps, nings, name in rows:
        raw = con.execute(
            "SELECT raw_json FROM phase_ii_frozen_recipe WHERE recipe_id=?", (rid,)).fetchone()
        photo = False
        if raw and raw[0]:
            try:
                imgs = json.loads(raw[0]).get("images") or []
                photo = any(str(u).startswith("http") for u in imgs)
            except Exception:
                photo = False

        toks = _tokens(name)
        name_score = (sum(math.log(1 + name_freq.get(t, 0)) for t in toks) / len(toks)) if toks else 0.0
        common_hit = 1.0 if _norm_name(name) in common_names else 0.0

        ilist = ing_ids.get(rid, [])
        ing_score = (sum(math.log(1 + ing_freq.get(i, 0)) for i in ilist) / len(ilist)) if ilist else 0.0
        elist = req_equip.get(rid, [])
        equip_score = (sum(math.log(1 + equip_freq.get(e, 0)) for e in elist) / len(elist)) if elist else 2.0

        simple = 1.0 / (1.0 + nsteps / 8.0) * 1.0 / (1.0 + nings / 8.0)
        pract = 0.0
        if servings and 1 <= servings <= 8:
            pract += 0.5
        total_min = (prep or 0) + (cook or 0)
        if 0 < total_min <= 90:
            pract += 0.5

        feats.append({
            "recipe_id": rid, "dish_id": dish_id, "source_family": fam,
            "direction": "zh2en" if SOURCE_LOCALE[fam] == "zh-CN" else "en2zh"
            if fam in SOURCE_LOCALE else None,
            "name": name, "photo": photo, "n_steps": nsteps, "n_ings": nings,
            "common_hit": common_hit,
            "f_name": name_score, "f_ing": ing_score, "f_equip": equip_score,
            "f_simple": simple, "f_pract": pract,
        })

    # min-max normalise, then weighted score
    def mm(key):
        vals = [f[key] for f in feats]
        lo, hi = min(vals), max(vals)
        rng = (hi - lo) or 1.0
        return {f["recipe_id"]: (f[key] - lo) / rng for f in feats}

    n_name, n_ing, n_eq, n_sim, n_pr = (mm(k) for k in
                                        ("f_name", "f_ing", "f_equip", "f_simple", "f_pract"))
    for f in feats:
        f["score"] = round(
            0.22 * n_name[f["recipe_id"]]
            + 0.28 * n_ing[f["recipe_id"]]
            + 0.22 * n_sim[f["recipe_id"]]
            + 0.10 * n_pr[f["recipe_id"]]
            + 0.10 * n_eq[f["recipe_id"]]
            + 0.08 * f["common_hit"], 4)
    return feats


def select(feats: list[dict], exclude_ids: set[int], seed: int = 1500) -> tuple[list[dict], dict]:
    rng = random.Random(seed)
    pool = [f for f in feats if f["recipe_id"] not in exclude_ids and f["direction"]]
    pool.sort(key=lambda f: (-f["score"], f["recipe_id"]))
    picked: list[dict] = []
    used_dish: set[str] = set()
    stats = {"pool": len(pool), "photo": sum(1 for f in pool if f["photo"])}

    def take(rows, n, group):
        got = 0
        for f in rows:
            if got >= n:
                break
            if f["dish_id"] in used_dish:
                continue
            used_dish.add(f["dish_id"])
            f = dict(f, group=group)
            picked.append(f)
            got += 1
        return got

    def rows(**kw):
        out = pool
        if "photo" in kw:
            out = [f for f in out if f["photo"] == kw["photo"]]
        if "direction" in kw:
            out = [f for f in out if f["direction"] == kw["direction"]]
        if "family" in kw:
            out = [f for f in out if f["source_family"] == kw["family"]]
        return [f for f in out if f["dish_id"] not in used_dish]

    # P1: photo + common home dishes
    p1 = take(rows(photo=True), 500, "P1")
    # P2: no photo + common high-frequency (zh home cooking + western corpus)
    p2a = take(rows(photo=False, direction="zh2en"), 200, "P2")
    p2b = take(rows(photo=False, direction="en2zh", family="recipenlg"), 50, "P2")
    if p2a + p2b < 250:
        p2b += take(rows(photo=False, direction="en2zh"), 250 - p2a - p2b, "P2")
    # P3: photo + other
    p3 = take(rows(photo=True), 200, "P3")
    # P4: stratified random over remainder (zh 25 / en 25), length-tertile spread
    p4 = 0
    for direction, quota in (("zh2en", 25), ("en2zh", 25)):
        rest = rows(direction=direction)
        rest.sort(key=lambda f: (f["n_steps"], f["recipe_id"]))
        n = len(rest)
        sl = [rest[i * n // 3:(i + 1) * n // 3] for i in range(3)]
        per, extra = quota // 3, quota % 3
        for bi, chunk in enumerate(sl):
            k = per + (1 if bi < extra else 0)
            cand = rng.sample(chunk, min(k, len(chunk))) if chunk else []
            for f in cand:
                if f["dish_id"] in used_dish or k <= 0:
                    continue
                used_dish.add(f["dish_id"])
                picked.append(dict(f, group="P4"))
                k -= 1
                p4 += 1
    stats["groups"] = {"P1": p1, "P2": p2a + p2b, "P3": p3, "P4": p4}
    stats["direction"] = {}
    stats["source"] = {}
    stats["photo_picked"] = sum(1 for f in picked if f["photo"])
    for f in picked:
        stats["direction"][f["direction"]] = stats["direction"].get(f["direction"], 0) + 1
        stats["source"][f["source_family"]] = stats["source"].get(f["source_family"], 0) + 1
    return picked, stats


def run(db_path: Path, outdir: Path, exclude_ids: set[int], seed: int = 1500) -> dict:
    con = open_db(db_path)
    feats = build_features(con)
    con.close()
    picked, stats = select(feats, exclude_ids, seed)
    outdir.mkdir(parents=True, exist_ok=True)

    ranked = sorted(feats, key=lambda f: (-f["score"], f["recipe_id"]))
    picked_ids = {f["recipe_id"] for f in picked}
    with (outdir / "ranked-list.jsonl").open("w", encoding="utf-8") as fh:
        for rank, f in enumerate(ranked, start=1):
            fh.write(json.dumps({"rank": rank, **f,
                                 "selected": f["recipe_id"] in picked_ids},
                                ensure_ascii=False) + "\n")
    manifest = [{k: f[k] for k in ("recipe_id", "dish_id", "source_family", "direction",
                                   "name", "photo", "n_steps", "n_ings", "score", "group")}
                for f in picked]
    (outdir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    stats["excluded_reuse_ids"] = sorted(exclude_ids)
    (outdir / "selection-stats.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    return stats
