"""Trial reporting: metrics, extrapolation, bilingual samples for review."""

from __future__ import annotations

import json
from pathlib import Path

from .store import JobStore


def build_report(store: JobStore, manifest: list[dict], run_summary: dict | None,
                 full_scale: dict) -> dict:
    stats = store.stats()
    checks = store.check_summary()
    rep = {
        "sample": {
            "recipes": len(manifest),
            "by_source": {},
            "by_direction": {},
        },
        "run": run_summary or {},
        "jobs": stats,
        "quality_checks": checks,
        "full_scale_estimate": full_scale,
    }
    for row in manifest:
        rep["sample"]["by_source"][row["source_family"]] = \
            rep["sample"]["by_source"].get(row["source_family"], 0) + 1
        rep["sample"]["by_direction"][row["direction"]] = \
            rep["sample"]["by_direction"].get(row["direction"], 0) + 1

    done = stats["by_status"].get("done", 0)
    total = stats["jobs"] or 1
    rep["success_rate"] = round(done / total, 4)
    if done:
        rep["avg_per_recipe"] = {
            "tokens_in": round(stats["tokens_in"] / done, 1),
            "tokens_out": round(stats["tokens_out"] / done, 1),
            "reasoning_tokens": round(stats["reasoning_tokens"] / done, 1),
            "latency_ms": stats.get("latency_ms_avg"),
        }
    return rep


def export_results(store: JobStore, manifest_by_id: dict, out_path: Path) -> int:
    n = 0
    with out_path.open("w", encoding="utf-8") as f:
        for job_id, recipe_id in store.done_jobs():
            rec = store.get_output(job_id)
            if not rec:
                continue
            meta = manifest_by_id.get(recipe_id, {})
            f.write(json.dumps({
                "job_id": job_id,
                "recipe_id": recipe_id,
                "dish_id": meta.get("dish_id"),
                "source_family": meta.get("source_family"),
                "direction": meta.get("direction"),
                "source_hash": meta.get("source_hash"),
                "checks_passed": rec["checks_passed"],
                "checks": {k: v for k, v in rec["checks"].items() if not k.startswith("_")},
                "check_detail": rec["checks"].get("_detail", {}),
                "pairs": rec["output"],
                "source_payload": rec["source"],
            }, ensure_ascii=False) + "\n")
            n += 1
    return n


def render_samples(store: JobStore, manifest: list[dict], out_path: Path,
                   n_samples: int = 10) -> list[int]:
    """Write n full bilingual pairs for manual review; returns recipe ids used."""
    by_id = {m["recipe_id"]: m for m in manifest}
    done = store.done_jobs()
    # spread across directions and lengths
    picked: list[tuple] = []
    for direction in ("zh2en", "en2zh"):
        pool = [(jid, rid) for jid, rid in done if by_id.get(rid, {}).get("direction") == direction]
        pool.sort(key=lambda t: (by_id[t[1]].get("n_steps", 0), t[1]))
        if pool:
            stride = max(1, len(pool) // (n_samples // 2))
            picked.extend(pool[::stride][: n_samples // 2])
    picked = picked[:n_samples]

    lines = ["# CookWhat 1.5.0 — 100 条试验样本对照 (manual review)\n"]
    ids = []
    for job_id, recipe_id in picked:
        rec = store.get_output(job_id)
        if not rec:
            continue
        ids.append(recipe_id)
        meta = by_id.get(recipe_id, {})
        src, out = rec["source"], rec["output"]
        lines.append(f"\n## recipe_id={recipe_id}  [{meta.get('source_family')}] "
                     f"{meta.get('direction')}  steps={meta.get('n_steps')} "
                     f"ings={meta.get('n_ingredients')}  "
                     f"checks={'PASS' if rec['checks_passed'] else 'FAIL'}\n")

        def pair_row(label: str, s, o) -> None:
            if s is None and not (o or "").strip():
                return
            lines.append(f"- **{label}**")
            lines.append(f"  - source: {s or '(empty)'}")
            lines.append(f"  - target: {o or '(empty)'}")

        pair_row("name", src.get("name_variant"), out.get("name_variant"))
        if src.get("name_dish") or out.get("name_dish"):
            pair_row("dish name", src.get("name_dish"), out.get("name_dish"))
        if src.get("description") or out.get("description"):
            pair_row("description/简介", src.get("description"), out.get("description"))
        for s_ing, o_ing in zip(src.get("ingredients") or [], out.get("ingredients") or []):
            pair_row(f"ing[{s_ing['index']}] {s_ing['ingredient_id']}.quantity_text",
                     s_ing.get("quantity_text"), o_ing.get("quantity_text"))
            if s_ing.get("notes") or o_ing.get("notes"):
                pair_row(f"ing[{s_ing['index']}].notes",
                         s_ing.get("notes"), o_ing.get("notes"))
        for s_st, o_st in zip(src.get("steps") or [], out.get("steps") or []):
            pair_row(f"step[{s_st['number']}]", s_st.get("instruction"), o_st.get("instruction"))
            if s_st.get("tips") or o_st.get("tips"):
                pair_row(f"step[{s_st['number']}].tips", s_st.get("tips"), o_st.get("tips"))
        fails = {k: v for k, v in rec["checks"].items()
                 if not k.startswith("_") and v.get("status") != "pass"}
        if fails:
            lines.append(f"- checks: `{json.dumps(fails, ensure_ascii=False)}`")

    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return ids


def phase1_report(store: JobStore, manifest: list[dict], run_summary: dict | None,
                  outdir: Path, db_path: Path) -> dict:
    """Phase-1 completion report (spec §5, items 1-8)."""
    from .prepare import inventory, open_db

    stats = store.stats()
    # 1. outcome counts
    outcomes = dict(stats.get("by_status", {}))

    # 2. direction / source distribution
    dist = {"direction": {}, "source": {}, "group": {}}
    for m in manifest:
        for k, field in (("direction", "direction"), ("source", "source_family"),
                         ("group", "group")):
            dist[k][m.get(field)] = dist[k].get(m.get(field), 0) + 1

    # 3. photo & common coverage
    photo_cov = {
        "with_photo": sum(1 for m in manifest if m.get("photo")),
        "total": len(manifest),
        "by_group": {g: {"n": 0, "photo": 0, "avg_score": 0.0}
                     for g in ("P1", "P2", "P3", "P4")},
    }
    for m in manifest:
        g = photo_cov["by_group"].setdefault(m.get("group"), {"n": 0, "photo": 0, "avg_score": 0.0})
        g["n"] += 1
        g["photo"] += 1 if m.get("photo") else 0
        g["avg_score"] += m.get("score") or 0.0
    for g in photo_cov["by_group"].values():
        g["avg_score"] = round(g["avg_score"] / g["n"], 4) if g["n"] else 0.0

    # 4. token accounting incl. cache hit/miss and retries
    row = store.con.execute("""
        SELECT COALESCE(SUM(tokens_in),0), COALESCE(SUM(cached_tokens),0),
               COALESCE(SUM(tokens_out),0), COALESCE(SUM(reasoning_tokens),0),
               COUNT(*)
        FROM attempt_log""").fetchone()
    row_retry = store.con.execute("""
        SELECT COALESCE(SUM(tokens_in),0), COALESCE(SUM(cached_tokens),0),
               COALESCE(SUM(tokens_out),0), COALESCE(SUM(reasoning_tokens),0),
               COUNT(*)
        FROM attempt_log WHERE attempt_n > 1""").fetchone()
    tokens = {
        "input_tokens_total": row[0],
        "input_tokens_cache_hit": row[1],
        "input_tokens_cache_miss": row[0] - row[1],
        "output_tokens_total": row[2],
        "reasoning_tokens_total": row[3],
        "api_calls": row[4],
        "retry": {
            "input_tokens": row_retry[0], "input_cache_hit": row_retry[1],
            "output_tokens": row_retry[2], "reasoning_tokens": row_retry[3],
            "calls": row_retry[4],
        },
    }

    # 5. wall time / throughput
    throughput = dict(run_summary or {})

    # 6. projected library coverage
    con = open_db(db_path)
    inv = inventory(con)
    con.close()
    done_n = outcomes.get("done", 0)
    coverage = {
        "variant_names_before": inv["recipe_variant_names"],
        "phase1_newly_bilingual_variants": done_n,
        "variant_bilingual_share_projected": round(
            (inv["recipe_variant_names"]["has_zh"] + done_n)
            / inv["recipe_variant_names"]["total"], 4),
    }

    # 7. remaining workload estimate by direction x length stratum
    def bucket(n):
        return "short(<=4)" if n <= 4 else ("mid(5-9)" if n <= 9 else "long(>=10)")

    strata_means: dict[tuple, list[int]] = {}
    by_id = {m["recipe_id"]: m for m in manifest}
    for job_id, rid in store.done_jobs():
        rec = store.get_output(job_id)
        meta = by_id.get(rid)
        if not meta:
            continue
        att = store.con.execute(
            "SELECT SUM(tokens_in), SUM(tokens_out) FROM attempt_log WHERE job_id=?",
            (job_id,)).fetchone()
        key = (meta.get("direction"), bucket(meta.get("n_steps", 0)))
        strata_means.setdefault(key, []).append((att[0] or 0) + (att[1] or 0))
    ranked_path = outdir / "ranked-list.jsonl"
    remain_strata: dict[tuple, int] = {}
    if ranked_path.exists():
        sel_ids = set(by_id)
        for line in ranked_path.read_text(encoding="utf-8").splitlines():
            f = json.loads(line)
            if f.get("selected") or f.get("recipe_id") in sel_ids:
                continue
            key = (f.get("direction"), bucket(f.get("n_steps", 0)))
            remain_strata[key] = remain_strata.get(key, 0) + 1
    est_total = 0
    est_detail = {}
    for key, n in sorted(remain_strata.items()):
        means = strata_means.get(key) or []
        mean = sum(means) / len(means) if means else 0
        est_detail[f"{key[0]}|{key[1]}"] = {
            "remaining_recipes": n, "phase1_mean_tokens": round(mean),
            "est_tokens": round(mean * n)}
        est_total += mean * n
    remaining_est = {
        "remaining_recipes": sum(remain_strata.values()),
        "estimated_tokens_total": round(est_total),
        "by_stratum": est_detail,
        "bias_note": ("P1 常见菜偏短（中位 4 步），简单按首批均值外推会高估全量单耗；"
                      "此处已按 方向×长度 分层取均值修正"),
    }

    rep = {
        "outcomes": outcomes,
        "distribution": dist,
        "photo_and_common_coverage": photo_cov,
        "tokens": tokens,
        "throughput": throughput,
        "coverage": coverage,
        "remaining_estimate": remaining_est,
    }
    (outdir / "phase1-report.json").write_text(
        json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
    render_phase1_md(rep, outdir / "phase1-report.md")
    render_samples(store, manifest, outdir / "samples-review-20.md", n_samples=20)
    return rep


def render_phase1_md(rep: dict, out_path: Path) -> None:
    t, tk = rep["throughput"], rep["tokens"]
    lines = [
        "# CookWhat 1.5.0 阶段一（1000 道）完成报告",
        "",
        f"1. 结果: {json.dumps(rep['outcomes'], ensure_ascii=False)}"
        f"  重试调用: {t.get('think_retry_calls', 0)}",
        f"2. 分布: 方向 {json.dumps(rep['distribution']['direction'], ensure_ascii=False)}"
        f" | 来源 {json.dumps(rep['distribution']['source'], ensure_ascii=False)}"
        f" | 分组 {json.dumps(rep['distribution']['group'], ensure_ascii=False)}",
        f"3. 真实图片覆盖: {rep['photo_and_common_coverage']['with_photo']}"
        f"/{rep['photo_and_common_coverage']['total']}"
        f" | 分组明细 {json.dumps(rep['photo_and_common_coverage']['by_group'], ensure_ascii=False)}",
        f"4. Token: {json.dumps(tk, ensure_ascii=False)}",
        f"5. 墙钟: {t.get('elapsed_s')}s 吞吐: "
        f"{round(rep['outcomes'].get('done', 0) / max(t.get('elapsed_s', 1), 1) * 60, 2)} 道/分钟",
        f"6. 覆盖率: {json.dumps(rep['coverage'], ensure_ascii=False)}",
        "7. 剩余估算: " + json.dumps(rep['remaining_estimate'], ensure_ascii=False),
        "8. 样本: samples-review-20.md",
    ]
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def render_report_md(rep: dict, out_path: Path) -> None:
    s = rep.get("avg_per_recipe", {})
    j = rep.get("jobs", {})
    lines = [
        "# CookWhat 1.5.0 双语翻译试验报告 (100 条)",
        "",
        f"- 成功率: {rep.get('success_rate')}  (done={j.get('by_status', {}).get('done', 0)}"
        f", failed={j.get('by_status', {}).get('failed', 0)},"
        f" cached_skip={rep.get('run', {}).get('skipped_cached', 0)})",
        f"- Token: 输入 {j.get('tokens_in', 0)} / 输出 {j.get('tokens_out', 0)}"
        f" (含 reasoning {j.get('reasoning_tokens', 0)})",
        f"- 平均每道: 输入 {s.get('tokens_in')} / 输出 {s.get('tokens_out')} tokens,"
        f" 延迟 {s.get('latency_ms')} ms",
        f"- 延迟分布: p50={j.get('latency_ms_p50')}ms p95={j.get('latency_ms_p95')}ms"
        f" max={j.get('latency_ms_max')}ms",
        f"- 用量: {json.dumps(rep.get('run', {}).get('usage', {}), ensure_ascii=False)}",
        f"- 实际额度消耗（含重试）: {json.dumps(rep.get('trial_total_consumption', {}), ensure_ascii=False)}",
        "",
        "## 质量检查汇总",
        "```json",
        json.dumps(rep.get("quality_checks", {}), ensure_ascii=False, indent=2),
        "```",
        "",
        "## 全量预估",
        "```json",
        json.dumps(rep.get("full_scale_estimate", {}), ensure_ascii=False, indent=2),
        "```",
    ]
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
