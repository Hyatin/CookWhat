"""Summarize durable Vision output, dependency delays and per-ingredient training gaps."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from statistics import median

from scripts.report_vision100_coverage import rows
from scripts.vision_siglip_cycle import ROOT, TARGETS, fits, load
from scripts.vision_siglip_expansion import write

STATE = Path("data/staging/vision-100/supervisor")
JOB = re.compile(r"siglip-cycle-([0-9]+)-(.+)")


def audit(since, until):
    state = load(STATE / "state.json")["jobs"]
    receipts = {p.name.removesuffix(".result.json"): load(p) for p in STATE.glob("siglip-cycle-*.result.json")}
    runs = defaultdict(list)
    totals = Counter()
    training = set()
    independent = set()
    teacher_seconds = 0
    semantic_seconds = 0
    for name, result in receipts.items():
        match = JOB.fullmatch(name)
        if not match or not since <= result["time"] <= until or result["code"]:
            continue
        cycle, phase = match.groups()
        entry = state.get(name, {})
        dispatched = entry.get("dispatched")
        captured = entry.get("dependencies")
        if captured is None and phase in {"acquire", "holdout"}:
            captured = [f"siglip-cycle-{cycle}-plan"]
        dates = [receipts[d]["time"] for d in captured or () if d in receipts]
        ready = entry.get("dependencies_ready", max(dates, default=None))
        runs[phase].append((result["time"] - dispatched if dispatched else None,
                            max(0, dispatched - ready) if dispatched and ready else None))
        detail = result["details"]
        totals[detail.get("outcome", f"{phase}_success")] += 1
        if phase == "acquire":
            training.update(r["sha256"] for r in rows(Path(detail["source"]) / "assets.jsonl"))
        elif phase == "holdout":
            independent.update(r["sha256"] for r in load(ROOT / f"cycle-{cycle}/holdout/assets.json"))
        elif phase == "semantic":
            semantic_seconds += detail.get("seconds", 0)
        elif phase == "teacher" and detail.get("frozen"):
            evidence = STATE.parent / f"teacher-wave-{1000 + int(cycle)}/evidence.final.jsonl"
            teacher_seconds += sum(r.get(model, {}).get("seconds", 0)
                                   for r in rows(evidence) for model in ("dino", "internvl"))
    fitted = set()
    newly_fitted = set()
    previously_fitted = set()
    encoder_seconds = 0
    for path in fits("cycle-999999"):
        doc = load(path)
        keys = set(doc["classes"])
        fitted.update(keys)
        fitted_at = path.stat().st_mtime
        if fitted_at < since:
            previously_fitted.update(keys)
        if since <= fitted_at <= until:
            newly_fitted.update(keys)
            encoder_seconds += doc.get("encoder_wall_seconds", 0)
    evaluation_encoder = 0.0
    evaluation_views = 0
    seen = set()
    for path in ROOT.glob("cycle-*/batch-*/[0-9a-f]*/*/assessment.json"):
        info = path.stat()
        if not since <= info.st_mtime <= until or info.st_ino in seen:
            continue
        seen.add(info.st_ino)
        with path.open("rb") as stream:
            stream.seek(max(0, info.st_size - 2400))
            tail = stream.read()
        for key, raw in re.findall(rb'"(encoder_wall_seconds|evaluation_computed)": ([0-9.]+)', tail):
            if key == b"encoder_wall_seconds":
                evaluation_encoder += float(raw)
            else:
                evaluation_views += int(raw)
    from scripts.vision_siglip_cycle_package import verified_base

    baseline = load(verified_base() / "acceptance/complex.json")
    covered = fitted | set(baseline["expectedSupported"]) | set(baseline["expectedExperimental"])
    old_gaps = load(ROOT / "cycle-230/plan.json")
    original = set(old_gaps["train_targets"]) | set(old_gaps["needs_ocr_or_gtin"])
    recent_freeze = max(ROOT.glob("cycle-*/source/manifest.json"), key=lambda p: p.parent.resolve().stat().st_mtime)
    assets = defaultdict(set)
    teacher = defaultdict(set)
    boxes = defaultdict(set)
    for path in STATE.parent.glob("*/assets.jsonl"):
        for record in rows(path):
            label = record.get("ingredient_hint")
            if label in original and record.get("sha256"):
                assets[label].add(record["sha256"])
    for path in STATE.parent.glob("teacher-wave-*/evidence.final.jsonl"):
        for record in rows(path):
            if record["source_hint"] in original:
                teacher[record["source_hint"]].add(record["sha256"])
    for record in load(recent_freeze):
        if record["split"] == "train":
            for box in record.get("boxes", []):
                if box["ingredient_id"] in original:
                    boxes[box["ingredient_id"]].add(record["group"])
    gap = {}
    for target in load(TARGETS)["targets"]:
        label = target["ingredient_id"]
        if label not in original:
            continue
        if label in covered:
            reason = "fitted"
        elif target.get("evidence_requirement") == "ocr_or_gtin_corroboration_required":
            reason = "ocr_or_gtin_corroboration_required"
        elif not assets[label] and not boxes[label]:
            reason = "no_licensed_training_candidates"
        elif not teacher[label] and not boxes[label]:
            reason = "candidate_without_eligible_teacher_evidence"
        elif not boxes[label]:
            reason = "teacher_evidence_without_eligible_training_boxes"
        elif len(boxes[label]) < 3:
            reason = "fewer_than_three_disjoint_source_groups"
        else:
            reason = "check_cohort_filters_and_group_allocation"
        gap[label] = dict(labels=target["labels"], reason=reason, candidate_images=len(assets[label]),
                          teacher_images=len(teacher[label]), usable_source_groups=len(boxes[label]))
    def stats(values):
        present = [v for v in values if v is not None]
        return dict(n=len(present), p50=round(median(present), 2), max=round(max(present), 2)) if present else {"n": 0}

    return dict(since_utc=datetime.fromtimestamp(since, timezone.utc).isoformat(),
                until_utc=datetime.fromtimestamp(until, timezone.utc).isoformat(),
                new_fitted=sorted(newly_fitted - previously_fitted), fitted_scope=len(covered), outcomes=totals,
                training_candidates=len(training), independent_images=len(independent),
                gpu_model_wall_seconds=dict(teacher=teacher_seconds, semantic=semantic_seconds,
                                            fit_encoder=encoder_seconds, evaluation_encoder=evaluation_encoder),
                evaluation_encoded_views=evaluation_views,
                phases={k: dict(completed=len(v), run_seconds=stats(t[0] for t in v),
                                eligible_to_dispatch_seconds=stats(t[1] for t in v)) for k, v in runs.items()},
                original_72=gap)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("until", type=float)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    write(args.output, audit(args.until - 43200, args.until))
