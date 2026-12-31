"""CLI for the CookWhat 1.5.0 bilingual batch translation pipeline.

Subcommands:
  inventory  — bilingual gap statistics for a recipe DB copy (read-only)
  sample     — stratified sample manifest (sources × length × complexity)
  run        — batch translation with concurrency, resume, cache, retries
  report     — trial metrics, usage, extrapolation, bilingual samples
  selftest   — built-in assertions for the quality checks
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .config import DEFAULT_MODEL, DEFAULT_WORKERS
from .mimo_client import MimoClient
from .prepare import build_work_item, inventory, open_db, stratified_sample
from .report import build_report, export_results, render_report_md, render_samples
from .runner import run_jobs
from .store import JobStore


def cmd_inventory(args) -> int:
    con = open_db(Path(args.db))
    stats = inventory(con)
    con.close()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


def cmd_sample(args) -> int:
    plan = {}
    for part in args.plan.split(","):
        fam, n = part.split("=")
        plan[fam.strip()] = int(n)
    con = open_db(Path(args.db))
    items = stratified_sample(con, plan, seed=args.seed)
    con.close()
    manifest = [it.as_manifest_row() for it in items]
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"sampled {len(manifest)} recipes -> {out}")
    for fam in plan:
        n = sum(1 for m in manifest if m["source_family"] == fam)
        print(f"  {fam}: {n}")
    return 0


def cmd_run(args) -> int:
    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    con = open_db(Path(args.db))
    store = JobStore(Path(args.store))
    client = MimoClient(model=args.model, min_interval=args.min_interval,
                        reasoning_effort=args.reasoning_effort)

    items = []
    hash_mismatch = 0
    for row in manifest:
        item = build_work_item(con, row["recipe_id"])
        if item is None:
            print(f"  warn: recipe {row['recipe_id']} no longer resolvable, skipped",
                  file=sys.stderr)
            continue
        if row.get("source_hash") and item.source_hash != row.get("source_hash"):
            hash_mismatch += 1
        items.append(item)
    con.close()
    if hash_mismatch:
        print(f"  warn: {hash_mismatch} source hashes differ from manifest "
              "(DB copy changed?)", file=sys.stderr)

    def progress(processed, total, res):
        tag = "ok" if res.ok else f"FAIL {res.error}"
        print(f"[{processed}/{total}] recipe={res.item.recipe_id} "
              f"{res.item.direction} {tag} "
              f"(in={res.tokens_in} out={res.tokens_out} {res.latency_ms}ms)",
              flush=True)

    summary = run_jobs(
        store, client, items, model=args.model, workers=args.workers,
        limit=args.limit, progress=progress,
    )
    store.close()
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["failed"] == 0 else 2


def cmd_report(args) -> int:
    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    store = JobStore(Path(args.store))
    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)

    full_scale = {
        "note": "extrapolation from this trial's per-recipe averages",
        "recipes_needing_zh": args.recipes_zh,
        "recipes_needing_en": args.recipes_en,
        "recipes_total": args.recipes_zh + args.recipes_en,
    }
    stats = store.stats()
    done = stats["by_status"].get("done", 0) or 1
    per = {
        "tokens_in": round(stats["tokens_in"] / done),
        "tokens_out": round(stats["tokens_out"] / done),
        "latency_ms": stats.get("latency_ms_avg", 0),
    }
    full_scale["estimated_tokens_in"] = per["tokens_in"] * (args.recipes_zh + args.recipes_en)
    full_scale["estimated_tokens_out"] = per["tokens_out"] * (args.recipes_zh + args.recipes_en)
    workers = args.workers
    full_scale["estimated_wall_h"] = round(
        per["latency_ms"] / 1000 * (args.recipes_zh + args.recipes_en) / max(1, workers) / 3600, 1
    )
    full_scale["per_recipe_avg"] = per

    rep = build_report(store, manifest, None, full_scale)
    if args.consumed_json:
        rep["trial_total_consumption"] = json.loads(args.consumed_json)
    (outdir / "report.json").write_text(
        json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
    render_report_md(rep, outdir / "report.md")
    n = export_results(store, {m["recipe_id"]: m for m in manifest},
                       outdir / "results.jsonl")
    ids = render_samples(store, manifest, outdir / "samples-review.md",
                         n_samples=args.samples)
    store.close()
    print(f"report -> {outdir}/report.json (+ report.md, results.jsonl x{n}, "
          f"samples {len(ids)})")
    return 0


def cmd_batch(args) -> int:
    """Phase-1 unattended batch: translate -> quality-retry -> report -> stop."""
    from .report import phase1_report
    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    con = open_db(Path(args.db))
    store = JobStore(Path(args.store))
    client = MimoClient(model=args.model, min_interval=args.min_interval,
                        reasoning_effort=args.reasoning_effort)
    think_client = MimoClient(model=args.model, min_interval=args.min_interval,
                              reasoning_effort=None)  # Pro thinking mode

    items = []
    for row in manifest:
        item = build_work_item(con, row["recipe_id"])
        if item is not None:
            items.append(item)
    con.close()
    print(f"batch: {len(items)} work items loaded (manifest {len(manifest)} rows)", flush=True)

    def progress(processed, total, res):
        print(f"[{processed}/{total}] recipe={res.item.recipe_id} "
              f"{res.item.direction} {'ok' if res.ok else 'FAIL:' + str(res.error)[:60]} "
              f"passed={res.passed} (in={res.tokens_in} out={res.tokens_out} "
              f"cached={res.cached_tokens} {res.latency_ms}ms)", flush=True)

    summary = run_jobs(
        store, client, items, model=args.model, workers=args.workers,
        limit=args.limit, progress=progress,
        think_client=think_client, max_think_retries=args.max_think_retries,
        progress_every=args.progress_every,
    )
    if summary.get("interrupted"):
        store.close()
        print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
        print("paused by user: state saved; rerun the same command to resume.",
              flush=True)
        return 130
    rep = phase1_report(store, manifest, summary, Path(args.outdir), Path(args.db))
    store.close()
    (Path(args.outdir) / "BATCH_DONE.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    print("batch complete; auto-stopped (no second batch).", flush=True)
    return 0


def cmd_selftest(_args) -> int:
    from . import quality
    quality.selftest()
    return 0


def cmd_charstats(args) -> int:
    from . import charstats
    res = charstats.run(Path(args.db), Path(args.out))
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


def cmd_compare(args) -> int:
    from . import compare
    arm_stores = {}
    for part in args.arm:
        name, path = part.split("=", 1)
        arm_stores[name] = Path(path)
    agg = compare.run(Path(args.baseline_store), arm_stores,
                      Path(args.manifest), Path(args.outdir))
    print(json.dumps(agg, ensure_ascii=False, indent=2))
    return 0


def cmd_select(args) -> int:
    from . import select as sel
    exclude = set()
    for p in args.exclude_manifest or []:
        exclude |= {m["recipe_id"] for m in json.loads(Path(p).read_text(encoding="utf-8"))}
    stats = sel.run(Path(args.db), Path(args.outdir), exclude, seed=args.seed)
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="scripts.i18n", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("inventory", help="bilingual gap statistics")
    p.add_argument("--db", required=True)
    p.add_argument("--out", required=True)
    p.set_defaults(fn=cmd_inventory)

    p = sub.add_parser("sample", help="stratified sample manifest")
    p.add_argument("--db", required=True)
    p.add_argument("--plan", default="foodcom=40,xiachufang=40,recipenlg=20")
    p.add_argument("--seed", type=int, default=20261231)
    p.add_argument("--out", required=True)
    p.set_defaults(fn=cmd_sample)

    p = sub.add_parser("run", help="batch translation")
    p.add_argument("--db", required=True)
    p.add_argument("--manifest", required=True)
    p.add_argument("--store", required=True)
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    p.add_argument("--min-interval", type=float, default=0.4)
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--reasoning-effort", default=None,
                   choices=["none", "low", "medium", "high"])
    p.set_defaults(fn=cmd_run)

    p = sub.add_parser("report", help="trial report + samples")
    p.add_argument("--manifest", required=True)
    p.add_argument("--store", required=True)
    p.add_argument("--outdir", required=True)
    p.add_argument("--samples", type=int, default=10)
    p.add_argument("--recipes-zh", type=int, default=19543,
                   help="full-scale count needing zh translation")
    p.add_argument("--recipes-en", type=int, default=3797,
                   help="full-scale count needing en translation")
    p.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    p.add_argument("--consumed-json", default=None,
                   help='total API consumption incl. retries, e.g. \'{"requests":140}\'')
    p.set_defaults(fn=cmd_report)

    p = sub.add_parser("batch", help="phase-1 unattended batch (tmux start)")
    p.add_argument("--db", required=True)
    p.add_argument("--manifest", required=True)
    p.add_argument("--store", required=True)
    p.add_argument("--outdir", required=True)
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--min-interval", type=float, default=0.4)
    p.add_argument("--reasoning-effort", default="none",
                   choices=["none", "low", "medium", "high"])
    p.add_argument("--max-think-retries", type=int, default=2)
    p.add_argument("--progress-every", type=int, default=100)
    p.add_argument("--limit", type=int, default=None)
    p.set_defaults(fn=cmd_batch)

    p = sub.add_parser("selftest", help="quality-check assertions")
    p.set_defaults(fn=cmd_selftest)

    p = sub.add_parser("charstats", help="local-only translatable character stats")
    p.add_argument("--db", required=True)
    p.add_argument("--out", required=True)
    p.set_defaults(fn=cmd_charstats)

    p = sub.add_parser("compare", help="line-by-line model arm comparison")
    p.add_argument("--baseline-store", required=True)
    p.add_argument("--arm", action="append", required=True,
                   help="name=store.sqlite3 (repeatable)")
    p.add_argument("--manifest", required=True)
    p.add_argument("--outdir", required=True)
    p.set_defaults(fn=cmd_compare)

    p = sub.add_parser("select", help="phase-1 stratified batch selection (local)")
    p.add_argument("--db", required=True)
    p.add_argument("--outdir", required=True)
    p.add_argument("--exclude-manifest", action="append",
                   help="manifest.json of already-translated ids to skip (repeatable)")
    p.add_argument("--seed", type=int, default=1500)
    p.set_defaults(fn=cmd_select)

    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
