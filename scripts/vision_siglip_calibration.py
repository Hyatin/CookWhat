"""Fit per-class score margins on cached views and check different source groups."""
from collections import Counter
import hashlib
import json
from pathlib import Path

from scripts.vision_siglip_expansion import digest, write

CALIBRATION_POLICY = "delivery100-tiered-v1"
MARGINS = (0, .01, .025, .04, .06, -.01, -.025, -.04, -.06)


def predicted(row, label, margin, views=2):
    margins = row.get("trial_view_margins", {}).get(label)
    if margins is not None:
        return len(margins) >= views and margins[views - 1] >= margin
    return views == 2 and row.get("trial_second_view_margin", {}).get(label, -float("inf")) >= margin


def counts(rows, label, margin, views=2):
    totals = Counter()
    for row in rows:
        hit = predicted(row, label, margin, views)
        if label in row["positive"]:
            totals["positive"] += 1
            totals["hit"] += hit
        elif row["complete"] or label in row["known_absent"]:
            totals["verified_absent"] += 1
            totals["false_accept"] += hit
            if row["negative_scene"]:
                totals["nonfood_false_accept"] += hit
    return dict(totals)


def rank_beta_option(option, *, standard=False):
    margin, views, stats = option
    hit = stats.get("hit", 0)
    false = stats.get("false_accept", 0)
    recall = hit / stats["positive"]
    false_rate = false / stats["verified_absent"]
    precision = hit / (hit + false)
    minimum_recall, maximum_fpr, minimum_precision = (.40, .15, .80) if standard else (.35, .25, .65)
    viable = (recall >= minimum_recall and false_rate <= maximum_fpr
              and precision >= minimum_precision and not stats.get("nonfood_false_accept", 0))
    if viable:
        return (0, -recall, false_rate, -precision, abs(margin), views)
    return (1, false_rate, -precision, -recall, abs(margin), views)


def measure_option(eligible, test, label, baseline, *, standard=False):
    margin, views, stats = min(eligible, key=lambda option: rank_beta_option(option, standard=standard))
    measured = counts(test.values(), label, margin, views)
    hits = measured.get("hit", 0)
    false = measured.get("false_accept", 0)
    improves_precision = (false < baseline.get("false_accept", 0)
                          and hits >= max(3, baseline.get("hit", 0) * .75))
    recall, maximum_fpr, precision = (.40, .15, .80) if standard else (.30, .26, .64)
    improves_recall = (hits > baseline.get("hit", 0) and hits >= (3 if standard else 2)
                       and hits / measured["positive"] >= recall
                       and false / measured["verified_absent"] <= maximum_fpr
                       and hits / (hits + false) >= precision)
    improved = ((margin != 0 or views > 2) and (improves_precision or improves_recall)
                and not measured.get("nonfood_false_accept", 0))
    return dict(outcome="heldout_improvement" if improved else "no_heldout_improvement",
                margin=margin, views=views, fit=stats, heldout=measured, baseline_heldout=baseline,
                heldout_hits=[key for key, row in test.items() if label in row["positive"]
                              and predicted(row, label, margin, views)])


def trial_calibration(assessment, groups, labels):
    path = Path(assessment)
    evidence = json.loads(path.read_text())
    # Partition by the recorded source group. Fully annotated scene fixtures stay held out.
    fit, test = {}, {}
    for key, row in evidence["rows"].items():
        group = groups.get(key)
        if group is None:
            continue
        target = test if key.startswith("scene:") or int(hashlib.sha256(group.encode()).hexdigest()[:8], 16) % 2 else fit
        target[key] = row
    report = {}
    for label in labels:
        baseline_fit = counts(fit.values(), label, 0)
        baseline_test = counts(test.values(), label, 0)
        if min(baseline_fit.get("positive", 0), baseline_test.get("positive", 0)) < 3:
            report[label] = dict(outcome="insufficient_disjoint_positive", fit=baseline_fit, heldout=baseline_test)
            continue
        if min(baseline_fit.get("verified_absent", 0), baseline_test.get("verified_absent", 0)) < 8:
            report[label] = dict(outcome="insufficient_disjoint_negative", fit=baseline_fit, heldout=baseline_test)
            continue
        options = ((margin, views, counts(fit.values(), label, margin, views))
                   for views in (2, 3, 4) for margin in MARGINS)
        eligible = [(margin, views, stats) for margin, views, stats in options
                    if stats.get("hit", 0) >= max(2, baseline_fit.get("hit", 0) * .75)]
        if not eligible:
            report[label] = dict(outcome="insufficient_calibration_recall", fit=baseline_fit, heldout=baseline_test)
            continue
        report[label] = measure_option(eligible, test, label, baseline_test)
        report[label]["standard"] = measure_option(eligible, test, label, baseline_test, standard=True)
    return dict(policy=CALIBRATION_POLICY, assessment=str(path), assessment_sha256=digest(path),
                fit_sha256=evidence["fit_sha256"], heldout_ids=sorted(test), classes=report)


def run_trials(cycle, work, assessments, matrix, report, *, packet_cycle=None):
    """Cover every unpublished fitted class, including explicit evidence gaps."""
    from scripts.stage_siglip_extended_holdout import ROSTER, TARGETS
    from scripts.vision_siglip_bulk_job import evaluate_batch
    from scripts.vision_siglip_cycle import BASE_HOLDOUTS, paths
    from scripts.vision_siglip_cycle_package import verified_base
    from scripts.vision_siglip_release_evidence import everyday_priority

    baseline = json.loads((verified_base() / "acceptance/complex.json").read_text())
    published = set(baseline["expectedSupported"]) | set(baseline.get("expectedExperimental", []))
    targets = {row["ingredient_id"]: row for row in json.loads(TARGETS.read_text())["targets"]}
    pending, coverage = {}, {}
    for bank, assessment in assessments.items():
        fit = json.loads((Path(assessment).parent / "fit.json").read_text())
        for label in sorted(set(fit["classes"]) - published, key=lambda key: everyday_priority(targets.get(key, {}))):
            target = targets.get(label, {})
            audit = next((row for row in matrix.get(label, []) if row["bank"] == bank), {})
            if target.get("evidence_requirement") == "ocr_or_gtin_corroboration_required":
                outcome = "needs_ocr_or_gtin"
            elif audit.get("alias_conflicts"):
                outcome = "needs_hierarchy_or_identity_evidence"
            elif audit.get("independent_positive", 0) < 6 or audit.get("verified_negative", 0) < 16:
                outcome = "needs_independent_positive_or_negative"
            else:
                outcome = "queued_for_group_calibration"
                pending.setdefault(bank, []).append(label)
            coverage.setdefault(label, {})[bank] = outcome
    write(work / "calibration-coverage.json", coverage)
    if not pending:
        return
    folders = paths(cycle)
    groups = {f"oi:{row['image_id']}": row["source_group_id"]
              for folder in folders for row in json.loads((folder / "assets.json").read_text())
              if row["status"] == "validation_only"}
    groups.update({f"scene:{row['id']}": row["id"]
                   for row in map(json.loads, ROSTER.read_text().splitlines())})
    calibration = work / "release-calibration"
    calibration.mkdir(exist_ok=True)
    pending = {bank: labels for bank, labels in pending.items() if not (calibration / f"{bank}.json").exists()}
    if pending:
        results = evaluate_batch(report, packet_cycle or cycle, list(pending),
                                 folders[len(BASE_HOLDOUTS):], trials=pending)
        for bank, result in results.items():
            write(calibration / f"{bank}.json", trial_calibration(result, groups, pending[bank]))
    for bank in assessments:
        receipt = calibration / f"{bank}.json"
        if receipt.exists():
            stored = json.loads(receipt.read_text())
            if stored.get("policy") != CALIBRATION_POLICY:
                assessment = Path(stored["assessment"])
                if digest(assessment) != stored["assessment_sha256"]:
                    raise ValueError(f"{bank} stored calibration scores changed")
                stored = trial_calibration(assessment, groups, list(stored["classes"]))
                write(receipt, stored)
            for label, item in stored["classes"].items():
                coverage[label][bank] = item["outcome"]
    write(work / "calibration-coverage.json", coverage)
