"""Bounded D-FINE objective comparison on frozen whole-photo fixtures."""

from collections import Counter
import hashlib
import json
from pathlib import Path
from statistics import median

from scripts.report_vision100_coverage import rows
from scripts.score_vision100_detector_experiment import overlap
from scripts.vision_supervisor import save


CONTROL = "62be2e7fc2eba101"
MAX_EXPERIMENTS = 2
VERIFIED_INCLUSIONS = {
    "pork_chop": "pork", "pork_ribs": "pork", "mozzarella": "cheese", "paneer": "cheese",
    "ricotta": "cheese", "gorgonzola": "cheese", "cherry_tomato": "tomato",
    "red_cabbage": "cabbage", "red_bell_pepper": "bell_pepper",
}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def measure(truth, predictions, vocabulary):
    if predictions.keys() != truth.keys():
        raise ValueError("Whole-photo evaluation has missing or extra image IDs")
    counts = Counter()
    mistakes = Counter()
    for key, expected in truth.items():
        actual = predictions[key]
        hits, wrong, missed = actual & expected, actual - expected, expected - actual
        counts.update(tp=len(hits), fp=len(wrong), fn=len(missed),
                      multi=len(expected) > 1, multi_exact=len(expected) > 1 and actual == expected,
                      negatives=not expected, rejected_nonfood=not expected and not actual,
                      outside_vocabulary=bool(expected and expected.isdisjoint(vocabulary)),
                      rejected_outside_vocabulary=bool(expected and expected.isdisjoint(vocabulary) and not actual))
        mistakes.update(wrong)
    tp, fp, fn = (counts[key] for key in ("tp", "fp", "fn"))
    return {**counts, "precision": tp / max(1, tp + fp), "recall": tp / max(1, tp + fn),
            "f1": 2 * tp / max(1, 2 * tp + fp + fn), "common_false_ingredients": mistakes.most_common(10)}


def private_predictions(path):
    return {row["id"]: {hit["name"] for hit in row["detections"]}
            for row in json.loads(path.read_text())["per_image"]}


def confidence_report(path, truth):
    correct, incorrect = [], []
    for row in json.loads(path.read_text())["per_image"]:
        best = {}
        for hit in row["detections"]:
            label, confidence = hit["name"], hit["confidence"]
            best[label] = max(best.get(label, 0), confidence)
        for label, confidence in best.items():
            (correct if label in truth[row["id"]] else incorrect).append(confidence)
    return {"true_candidates": len(correct), "false_candidates": len(incorrect),
            "true_median": median(correct) if correct else None,
            "false_median": median(incorrect) if incorrect else None,
            "false_at_least_0_90": sum(confidence >= .90 for confidence in incorrect)}


def dev_geometry_report(path):
    counts = Counter()
    for row in json.loads(path.read_text()):
        predictions = list(zip(row["labels"], row["boxes_cxcywh"], strict=True))
        for label, box in zip(row["target_classes"], row["target_boxes_cxcywh"], strict=True):
            overlapping = {candidate for candidate, location in predictions if overlap(box, location) >= .5}
            counts.update(verified_targets=1, region_in_top_10=bool(overlapping),
                          region_and_identity_in_top_10=label in overlapping)
    return dict(counts)


def repair_hierarchical_absence(manifest, state, parents):
    """Keep provenance while withholding confirmed contradictory negatives."""
    data = json.loads(manifest.read_text())
    edits = []
    for row in data:
        if row["split"] != "train":
            continue
        explicit = set(row.get("verified_absent", ()))
        parents_present = {parents[b["ingredient_id"]] for b in row["boxes"]
                           if b["ingredient_id"] in parents}
        conflicting = explicit & parents_present
        if conflicting:
            row["verified_absent"] = sorted(explicit - conflicting)
            edits.append({"id": row["id"], "withheld": sorted(conflicting)})
    if not edits:
        return manifest, digest(manifest), 0
    source_hash = digest(manifest)
    map_hash = hashlib.sha256(json.dumps(parents, sort_keys=True).encode()).hexdigest()
    destination = manifest.parent / f"hierarchy-v1-{source_hash[:16]}-{map_hash[:16]}.json"
    if destination.exists():
        if json.loads(destination.read_text()) != data:
            raise ValueError(f"{destination}: corrected training manifest changed")
    else:
        save(destination, data)
    repaired_hash = digest(destination)
    summary = state / f"hierarchy-audit-{source_hash[:16]}-{map_hash[:16]}.json"
    save(summary, {"source_sha256": source_hash, "output_sha256": repaired_hash, "rows": edits})
    return destination, repaired_hash, len(edits)


def run(state, reevaluation, report):
    destination = state / "loss-repair-comparison.json"
    frozen = state / "approved-training" / f"{CONTROL}.json"
    receipt = json.loads(frozen.read_text())
    manifest = Path(receipt["manifest"])
    if digest(manifest) != receipt["sha256"]:
        raise ValueError("Frozen experiment manifest changed")
    roster_path = reevaluation / "roster.jsonl"
    baseline_path = reevaluation / "pi-siglip.jsonl"
    roster = {row["id"]: row for row in rows(roster_path)}
    truth = {key: set(row["truth"]) for key, row in roster.items()}
    siglip = list(rows(baseline_path))
    if any(row["sha256"] != roster[row["id"]]["sha256"] for row in siglip):
        raise ValueError("SigLIP 2 baseline references different diagnostic photos")
    control = state / f"student-{CONTROL}"
    labels = set(json.loads((control / "experiment.json").read_text())["classes"])
    control_report = control / "private-e2e.json"
    baseline = measure(truth, {row["id"]: {p["id"] for p in row["predictions"]} for row in siglip}, labels)
    summary = {"budget": {"maximum_experiments": MAX_EXPERIMENTS, "epochs_each": 2},
               "roster_sha256": digest(roster_path), "siglip_sha256": digest(baseline_path),
               "control_sha256": digest(control_report), "siglip2_beta": baseline,
               "unfixed_dfine": measure(truth, private_predictions(control_report), labels),
               "unfixed_dfine_raw": confidence_report(control / "pi-diagnostic.json", truth),
               "unfixed_dfine_dev_geometry": dev_geometry_report(control / "dev.json"),
               "experiments": []}

    policy = "all-matches"
    for experiment in range(MAX_EXPERIMENTS):
        # Distinguish the objective in the job ID while preserving the original pixels,
        # warm start, seed and schedule used by the control.
        plan = {**receipt, "repair_loss": policy, "pixel_source": CONTROL}
        corrected_rows = 0
        if experiment:
            catalog = json.loads((reevaluation / "catalog-parents.json").read_text())
            if any(catalog.get(child) != parent for child, parent in VERIFIED_INCLUSIONS.items()):
                raise ValueError("Verified inclusion differs from the frozen catalog")
            corrected, sha, corrected_rows = repair_hierarchical_absence(
                manifest, state, VERIFIED_INCLUSIONS
            )
            plan.update(manifest=str(corrected), sha256=sha)
        key = hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()[:16]
        job = f"student-{key}"
        approval = state / "approved-training" / f"{key}.json"
        if approval.exists():
            if json.loads(approval.read_text()) != plan:
                raise ValueError(f"{job}: approval no longer matches the frozen experiment")
        else:
            save(approval, plan)
        result = state / f"{job}.result.json"
        status = json.loads(result.read_text()) if result.exists() else {}
        entry = {"job": job, "policy": policy, "manifest_sha256": plan["sha256"],
                 "contradictory_absence_rows_withheld": corrected_rows}
        summary["experiments"].append(entry)
        if status.get("code") != 0:
            runtime = json.loads((state / "state.json").read_text())["jobs"].get(job, {})
            if status.get("code") == 3 or runtime.get("status") == "blocked":
                entry["phase"] = "blocked"
                save(destination, summary)
                return 3, {"failed_job": job, "comparison": str(destination), "result": status}
            entry["phase"] = "waiting_for_gpu_and_private_evaluation"
            report(phase=entry["phase"], job=job)
            save(destination, summary)
            return 2, {"job": job, "comparison": str(destination)}

        artifacts = state / job
        weights = artifacts / "model" / "model.safetensors"
        evaluated = artifacts / "private-e2e.json"
        if digest(weights) != status["details"]["weights_sha256"]:
            raise ValueError("Completed model failed its recorded checksum")
        metrics = measure(truth, private_predictions(evaluated), labels)
        entry.update(phase="evaluated", metrics=metrics, weights_sha256=digest(weights),
                     evaluation_sha256=digest(evaluated), p95_seconds=json.loads(evaluated.read_text())["p95"],
                     raw_confidence=confidence_report(artifacts / "pi-diagnostic.json", truth),
                     dev_geometry=dev_geometry_report(artifacts / "dev.json"))
        if (metrics["precision"] >= baseline["precision"] and metrics["recall"] >= baseline["recall"]
                and metrics["rejected_nonfood"] >= baseline["rejected_nonfood"]
                and metrics["multi_exact"] >= baseline["multi_exact"]):
            summary["stop"] = "Matched SigLIP 2 diagnostic guardrails; independent release evaluation required"
            summary["accepted_training_policy"] = policy
            break
        if experiment == 0:
            raw = entry["raw_confidence"]
            score_inversion = (raw["false_median"] is not None and raw["true_median"] is not None
                               and raw["false_median"] >= raw["true_median"])
            geometry = entry["dev_geometry"]
            if metrics["fp"] > metrics["tp"] or score_inversion:
                policy = "trusted-matches"
            elif geometry["region_in_top_10"] * 2 < geometry["verified_targets"]:
                policy = "geometry-matches"
            else:
                summary["stop"] = "Misses dominate without evidence for either follow-up objective"
                break
    else:
        summary["stop"] = "Two distinct objectives exhausted the GPU budget"
    save(destination, summary)
    return 0, {"comparison": str(destination), "reason": summary["stop"]}
