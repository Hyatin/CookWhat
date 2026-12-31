"""Offline model comparison: baseline (cached) vs candidate arms.

Recomputes quality checks with the current checker for every arm so the
comparison is apples-to-apples, and renders a line-by-side bilingual
document for manual review (naturalness, ingredient accuracy, quantities/
units, temperatures, step completeness).
"""

from __future__ import annotations

import json
from pathlib import Path

from .quality import checks_passed, run_checks
from .store import JobStore


def collect(store_path: Path, recipe_ids: list[int]) -> dict[int, dict]:
    store = JobStore(store_path)
    out = {}
    for job_id, rid in store.done_jobs():
        if rid in recipe_ids:
            rec = store.get_output(job_id)
            if rec:
                job = store.con.execute(
                    "SELECT tokens_in, tokens_out, reasoning_tokens, latency_ms, model"
                    " FROM jobs WHERE job_id=?", (job_id,)).fetchone()
                rec["usage"] = {
                    "tokens_in": job[0], "tokens_out": job[1],
                    "reasoning_tokens": job[2], "latency_ms": job[3],
                    "model": job[4],
                }
                out[rid] = rec
    store.close()
    return out


def rerun_checks(rec: dict, target_lang: str) -> dict:
    checks = run_checks(rec["source"], rec["output"], target_lang)
    rec["checks_fixed"] = checks
    rec["passed_fixed"] = checks_passed(checks)
    return rec


def aggregate(arms: dict[str, dict[int, dict]]) -> dict:
    agg = {}
    for arm, recs in arms.items():
        n = len(recs) or 1
        toks_in = sum(r["usage"]["tokens_in"] for r in recs.values())
        toks_out = sum(r["usage"]["tokens_out"] for r in recs.values())
        reason = sum(r["usage"]["reasoning_tokens"] for r in recs.values())
        lats = sorted(r["usage"]["latency_ms"] for r in recs.values())
        fails = sum(1 for r in recs.values() if not r["passed_fixed"])
        agg[arm] = {
            "recipes": len(recs),
            "tokens_in": toks_in, "tokens_out": toks_out,
            "reasoning_tokens": reason,
            "tokens_in_avg": round(toks_in / n, 1),
            "tokens_out_avg": round(toks_out / n, 1),
            "latency_ms_avg": round(sum(lats) / n) if lats else None,
            "latency_ms_p50": lats[len(lats) // 2] if lats else None,
            "latency_ms_p95": lats[int(len(lats) * 0.95) - 1 if len(lats) > 1 else 0] if lats else None,
            "check_fail_recipes": fails,
        }
    return agg


def render_md(arms: dict[str, dict[int, dict]], arm_labels: list[str],
              manifest_by_id: dict, out_path: Path, target_lang_of) -> None:
    lines = ["# 模型对照（逐条人工复核版）", "",
             "arm 顺序: " + " | ".join(arm_labels), ""]
    for rid in sorted(arms[arm_labels[0]]):
        meta = manifest_by_id.get(rid, {})
        lines.append(f"\n## recipe_id={rid} [{meta.get('source_family')}] "
                     f"{meta.get('direction')} steps={meta.get('n_steps')} "
                     f"ings={meta.get('n_ingredients')}")
        base = arms[arm_labels[0]][rid]
        src = base["source"]
        tgt_lang = target_lang_of(meta.get("direction", ""))

        def fld(label, s, versions):
            if s is None and all(not (v or "").strip() for v in versions):
                return
            lines.append(f"### {label}")
            lines.append(f"- SRC: {(s or '').replace(chr(10), ' ⏎ ')[:600]}")
            for lab, v in zip(arm_labels, versions):
                lines.append(f"- {lab}: {(v or '').replace(chr(10), ' ⏎ ')[:600]}")

        fld("name", src.get("name_variant"),
            [arms[a][rid]["output"].get("name_variant") for a in arm_labels])
        if src.get("description"):
            fld("description", src["description"],
                [arms[a][rid]["output"].get("description") for a in arm_labels])
        for i, s_ing in enumerate(src.get("ingredients") or []):
            for f in ("quantity_text", "notes"):
                if s_ing.get(f):
                    fld(f"ing[{s_ing['index']}].{f}", s_ing[f],
                        [arms[a][rid]["output"]["ingredients"][i].get(f)
                         for a in arm_labels])
        for i, s_st in enumerate(src.get("steps") or []):
            for f in ("instruction", "tips"):
                if s_st.get(f):
                    fld(f"step[{s_st['number']}].{f}", s_st[f],
                        [arms[a][rid]["output"]["steps"][i].get(f)
                         for a in arm_labels])
        verdict = []
        for a in arm_labels:
            rec = arms[a][rid]
            bad = {k: v for k, v in rec["checks_fixed"].items()
                   if not k.startswith("_") and v.get("status") == "fail"}
            warn = {k: v for k, v in rec["checks_fixed"].items()
                    if not k.startswith("_") and v.get("status") == "warn"}
            verdict.append(f"{a}: {'PASS' if rec['passed_fixed'] else 'FAIL ' + str(bad)}"
                           + (f" warn={list(warn)}" if warn else ""))
        lines.append("- checks: " + " || ".join(verdict))
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run(baseline_store: Path, arm_stores: dict[str, Path], manifest_path: Path,
        outdir: Path) -> dict:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest_by_id = {m["recipe_id"]: m for m in manifest}
    ids = set(manifest_by_id)
    tgt = lambda d: "zh-CN" if d == "en2zh" else "en"  # noqa: E731

    arms = {"baseline_pro_think": collect(baseline_store, ids)}
    for name, path in arm_stores.items():
        arms[name] = collect(path, ids)
    for name, recs in arms.items():
        for rid, rec in recs.items():
            rerun_checks(rec, tgt(manifest_by_id[rid]["direction"]))

    agg = aggregate(arms)
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / "comparison.json").write_text(
        json.dumps({"aggregate": agg,
                    "per_recipe": {
                        rid: {a: {
                            "passed": arms[a][rid]["passed_fixed"],
                            "checks": {k: v for k, v in arms[a][rid]["checks_fixed"].items()
                                       if not k.startswith("_")},
                            "usage": arms[a][rid]["usage"],
                        } for a in arms if rid in arms[a]}
                        for rid in sorted(ids)}},
                   ensure_ascii=False, indent=2),
        encoding="utf-8")
    render_md(arms, list(arms), manifest_by_id, outdir / "comparison.md", tgt)
    return agg
