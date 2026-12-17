"""Recurring, rootless Vision 300 batches driven by immutable stage receipts."""
from collections import Counter
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from scripts.stage_siglip_extended_holdout import ROOT, ROSTER, TARGETS
from scripts.vision_siglip_expansion import digest, write

BASE_HOLDOUTS = ("openimages-validation", "extended-holdout", "grocery-holdout",
                 "grocery-holdout-plus", "followup-holdout")


def load(path):
    return json.loads(path.read_text())


def paths(cycle, through=True):
    return [ROOT / key for key in BASE_HOLDOUTS] + [
        p.parent for p in sorted(ROOT.glob("cycle-*/holdout/assets.json"))
        if p.parents[1].name < cycle or (through and p.parents[1].name == cycle)]


def fits(cycle):
    return [p for p in sorted(ROOT.glob("*/results/fit.json"))
            if (p.parent / "bulk-heads.npz").is_file()
            and (not p.parents[1].name.startswith("cycle-") or p.parents[1].name < cycle)]


def teacher_sources(root, generation):
    from scripts.vision_supervisor_jobs import TEACHER_SOURCES

    archived = [root / name for name in (*TEACHER_SOURCES, "deficits-delivery-rescue") if (root / name / "assets.jsonl").exists()]
    current = [p for p in sorted(root.glob("deficits-cycle-*"))
               if int(p.name.rsplit("-", 1)[-1]) <= generation and (p / "assets.jsonl").exists()]
    return list(dict.fromkeys([*archived, *current]))


def plan_batch(cycle, work, report):
    from scripts.vision_siglip_cycle_package import verified_base
    from scripts.vision_supervisor_jobs import P

    if (work / "plan.json").exists():
        return load(work / "plan.json")
    attempts = Counter(p.stem for directory in sorted(P.glob("deficits-cycle-*"))
                       if directory.name.removeprefix("deficits-") < cycle
                       for p in (directory / "selections").glob("*.json"))
    completed = set().union(*(load(f)["classes"] for f in fits(cycle)))
    base = load(verified_base() / "acceptance/complex.json")
    available = set(base["expectedSupported"])
    positive = set()
    for folder in paths(cycle, through=False):
        for row in load(folder / "assets.json"):
            if row["status"] == "validation_only":
                positive.update(row["positive"])
    records = load(TARGETS)["targets"]
    outstanding = [r for r in records if r["ingredient_id"] not in completed | available]
    corroboration = [r["ingredient_id"] for r in outstanding
                     if r.get("evidence_requirement") == "ocr_or_gtin_corroboration_required"]
    train = [r for r in outstanding if r["ingredient_id"] not in corroboration]
    eligible_labels = {row["ingredient_id"] for row in train}
    prepared = next((p for p in sorted(ROOT.glob("cycle-*/source/manifest.json"), reverse=True)
                     if p.parents[1].name < cycle and not p.parent.is_symlink()), None)
    support = {key: set() for key in eligible_labels}
    if prepared:
        for record in load(prepared):
            if record["split"] == "train":
                for box in record.get("boxes", []):
                    if (key := box["ingredient_id"]) in support:
                        support[key].add(record["group"])
    train.sort(key=lambda r: (len(support[r["ingredient_id"]]) != 2, attempts[r["ingredient_id"]],
                              -r["active_recipe_uses"], r["ingredient_id"]))
    eval_targets = sorted(completed - available)
    result = dict(target=300, fitted_new=len(completed), production_reference=len(available),
                  train_targets=[r["ingredient_id"] for r in train],
                  needs_training=len(train), needs_ocr_or_gtin=sorted(corroboration), eval_targets=eval_targets,
                  missing_positive=sorted(set(eval_targets) - positive))
    write(work / "plan.json", result)
    report(phase="coverage_planned", **{k: result[k] for k in ("fitted_new", "needs_training")})
    return result


def acquire(cycle, work, report):
    from scripts.vision_supervisor_jobs import P, S, rows

    output = P / f"deficits-{cycle}"
    output.mkdir(exist_ok=True)
    records = {r["ingredient_id"]: r for r in load(TARGETS)["targets"]}
    profiles = load(Path("data/vision/hybrid/vision300-source-profiles-v1.json"))
    from scripts.vision_siglip_release_evidence import identities
    from scripts.acquire_vision100_deficits import DELIVERY_CATEGORIES

    inventory, alias_conflicts = identities()
    strategy = (load(S / "delivery-watchdog.json").get("strategy", 0)
                if (S / "delivery-watchdog.json").exists() else 0)
    generation = int(cycle.split("-")[-1])
    recent = [S / f"siglip-cycle-{number:03d}-acquire.result.json"
              for number in range(max(1, generation - 3), generation)]
    if len(recent) == 3 and all(path.exists() and load(path)["details"].get("images") == 0 for path in recent):
        strategy += 1 + generation % 4
    roster = output / "deficit-roster.json"
    if not roster.exists():
        selection = []
        for key in load(work / "plan.json")["train_targets"]:
            name = records[key]["labels"]["en"]
            focused = profiles["commons_file_search_v2"].get(key, {}).get("queries", [])
            identity = inventory.get(key, {})
            synonyms = [item["name"] for item in identity.get("names", {}).get("en", [])
                        if item["name"].casefold() != name.casefold() and not alias_conflicts.get(key)]
            localized = records[key]["labels"].get("zh-CN")
            # Use new title routes after the original discovery routes are exhausted.
            title_queries = [f'intitle:"{term}"' for term in (name, *synonyms, localized)
                             if term and '"' not in term]
            queries = list(dict.fromkeys([*title_queries, *focused, f"{name} raw", name,
                                         f"{name} food ingredient", f"{name} grocery market",
                                         *[f"{alias} ingredient" for alias in synonyms],
                                         *([f"{localized} 食材"] if localized else [])]))
            if strategy:
                # Alternate focused raw-food contexts after output stalls.
                context = ("uncooked", "ingredients", "market", "food preparation")[(strategy - 1) % 4]
                queries = list(dict.fromkeys([f"{query} {context}" for query in title_queries] + queries))
            categories = profiles["commons"].get(key, [])
            if strategy:
                categories = list(dict.fromkeys([*DELIVERY_CATEGORIES.get(key, []), *categories, name, f"{name} as food", *synonyms]))
            selection.append(dict(id=key, gap=24, queries=queries, categories=categories if strategy else categories[:1]))
        write(roster, selection)
    exclusions = sorted(p for p in P.glob("*/assets.jsonl") if p.parent != output)
    from scripts.acquire_siglip_reserved_training import acquire as acquire_reserved_training

    reserved_images = acquire_reserved_training(output, set(load(work / "plan.json")["train_targets"]),
                                                exclusions, report)
    cmd = [sys.executable, "-u", "-m", "scripts.acquire_vision100_deficits",
           str(S / "coverage.now.json"), "data/vision/hybrid/vision300-source-profiles-v1.json",
           str(output), "--pages", "2", "--workers", "2", "--download-every", "8",
           "--route-cache", str(P / "commons-search-cursors")]
    for path in exclusions:
        cmd.extend(("--exclude", str(path)))
    report(phase="acquiring_training_assets", targets=len(load(roster)))
    env = dict(os.environ, CWV_COMMONS_PACING_FILE=str((P / "commons-pacing.state").resolve()))
    deadline = time.monotonic() + 900
    limited = False
    with subprocess.Popen(cmd, env=env) as process:
        while process.poll() is None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                # Committed images and manifest rows survive a slow provider.
                limited = True
                process.kill()
                process.wait()
                break
            progress = output / "assets.jsonl"
            report(phase="acquiring_training_assets", targets=len(load(roster)),
                   committed_bytes=progress.stat().st_size if progress.exists() else 0,
                   remaining_seconds=int(remaining))
            try:
                process.wait(timeout=min(15, remaining))
            except subprocess.TimeoutExpired:
                pass
        if not limited and process.returncode:
            raise subprocess.CalledProcessError(process.returncode, cmd)
    return dict(images=sum(1 for _ in rows(output / "assets.jsonl")) if (output / "assets.jsonl").exists() else 0,
                source=str(output), budget_exhausted=limited, reserved_images=reserved_images,
                strategy=strategy)


def holdout(cycle, work, report):
    from concurrent.futures import ThreadPoolExecutor
    from functools import partial
    from scripts.stage_siglip_extended_holdout import download, perceptual, plan
    from scripts.vision_siglip_cycle_package import verified_base

    dest = work / "holdout"
    (dest / "images").mkdir(parents=True, exist_ok=True)
    from scripts.vision_supervisor_jobs import S
    completed = sorted(S.glob("siglip-cycle-*-holdout.result.json"), reverse=True)
    last = next((load(p) for p in completed if p.name.split("-")[2] < cycle.split("-")[1]
                 and load(p)["details"].get("outcome") != "awaiting_evidence_batch"), {})
    if not (dest / "selection.json").exists() and time.time() - last.get("time", 0) < 1800:
        write(dest / "assets.json", [])
        return dict(images=0, recovered=[], outcome="awaiting_evidence_batch")
    metadata = load(work / "plan.json")
    isolation_start = time.time()
    taken = [r for directory in paths(cycle, through=False) for r in load(directory / "assets.json")
             if r["status"] == "validation_only"]
    used_ids = {r["image_id"] for r in taken}
    used_groups = {r["source_group_id"] for r in taken}
    hashes = {r["sha256"] for r in taken}
    stills = {r["phash"] for r in taken}
    training_index = load(ROOT / "extended-holdout/training-phash.json")
    hashes.update(training_index)
    stills.update(training_index.values())
    for directory in ("bulk-01", "bulk-02", "bulk-03", "bulk-04", *[
            p.parents[1].name for p in fits(cycle) if p.parents[1].name.startswith("cycle-")]):
        tree = ROOT / directory
        rows = load(tree / "cohort.json")["rows"]
        if directory == "bulk-01":
            from scripts.vision_siglip_bulk_job import SOURCE
            source = SOURCE.parent
        elif directory == "bulk-02":
            source = ROOT / "refreshed-source"
        elif directory.startswith("cycle-"):
            source = tree / "source"
        else:
            source = ROOT / f"delta-source-{directory[-2:]}"
        for row in rows:
            used_groups.add(row["group"])
            if row["sha256"] not in hashes:
                hashes.add(row["sha256"])
                stills.add(perceptual(source / row["path"])[0])
    # Reserve training pixels/groups even while the preceding cohort is being prepared.
    from scripts.vision_supervisor_jobs import P, rows
    generation = int(cycle.split("-")[-1])
    completed_generations = [int(path.parents[1].name.rsplit("-", 1)[-1]) for path in fits(cycle)
                             if path.parents[1].name.startswith("cycle-")]
    last_fit = max(completed_generations, default=0)
    for pending in range(last_fit + 1, generation + 2):
        reference = P / f"teacher-wave-{1000 + pending}/reference.jsonl"
        if not reference.exists():
            continue
        for row in rows(reference):
            used_groups.add(row["source_group_id"])
            hashes.update((row["sha256"], row.get("original_sha256", row["sha256"])))
            stills.add(perceptual(reference.parent / row["path"])[0])
    sources = sorted(p for p in ROOT.glob("cycle-*/source/manifest.json") if p.parents[1].name < cycle)
    if sources:
        for row in load(sources[-1]):
            if row["split"] == "train":
                used_groups.add(row["group"])
                hashes.add(row["sha256"])
                if row.get("phash"):
                    fingerprint = row["phash"]
                    stills.add(int(fingerprint, 16) if isinstance(fingerprint, str) else fingerprint)
    for path in [ROSTER.parent / json.loads(line)["path"] for line in ROSTER.read_text().splitlines()] + [
            Path("assortment-healthy-food-fridge(1).jpg"), Path("arrangement-different-foods-organized-fridge.webp")]:
        hashes.add(digest(path))
        stills.add(perceptual(path)[0])
    latest = set().union(*(load(f)["classes"] for f in fits(cycle)))
    available = set(load(verified_base() / "acceptance/complex.json")["expectedSupported"])
    eval_targets = (set(metadata["eval_targets"]) | latest) - available
    training_catalog = ROOT / "reserved-openimages-training-catalog.json"
    if training_catalog.exists():
        used_groups.update(row["source_group_id"] for row in load(training_catalog))
    accepted = {k for row in taken for k in row["positive"]}
    missing = eval_targets - accepted
    from scripts.vision_siglip_release_evidence import acquisition_priorities, delivery_focus, everyday_priority

    audits = [path for path in ROOT.glob("cycle-*/**/release-class-evidence.json")
              if path.relative_to(ROOT).parts[0] < cycle]
    release_audit = max(audits, key=lambda path: path.stat().st_mtime, default=None)
    matrix = load(release_audit) if release_audit else {}
    focus = delivery_focus()
    target_records = {row["ingredient_id"]: row for row in load(TARGETS)["targets"]}
    priority = set(focus["priority"]) | {key for key in eval_targets
               if not everyday_priority(target_records.get(key, {}))[0]}
    parallel = set(focus["parallel_evidence"])
    positive_priority, negative_priority = acquisition_priorities({
        key: banks for key, banks in matrix.items() if key in eval_targets})
    for key in priority:
        if key in positive_priority:
            positive_priority[key] = max(4, positive_priority[key])
        if key in negative_priority:
            negative_priority[key]["priority"] = max(4, negative_priority[key]["priority"])
    for key in parallel & missing:
        if key not in matrix or any("identity_ambiguity" not in row.get("blockers", [])
                                    for row in matrix[key]):
            positive_priority.setdefault(key, 3 if key in priority else 1)
    for key in missing & latest:
        if key not in matrix or all("assessment_pending" in row.get("blockers", [])
                                    for row in matrix[key]):
            positive_priority[key] = max(positive_priority.get(key, 0), 2)
    now = time.time()
    for path in ROOT.glob("cycle-*/holdout/rejected.json"):
        if path.parents[1].name > cycle:
            continue
        for key, rejection in load(path).items():
            if rejection["reason"] != "download_error" or now - rejection["time"] < 6 * 3600:
                used_ids.add(key)
    write(dest / "release-targets.json", dict(positive=positive_priority, negative=negative_priority))
    if not (dest / "assets.partial.json").exists():
        plan(dest, sorted(eval_targets), missing, used_ids, used_groups,
             positive_priority=positive_priority, negative_priority=negative_priority,
             positive_quota=8, negative_quota=10, targeted_only=True)
    selected = load(dest / "selection.json")[:3200]
    report(phase="collecting_independent_evidence", selected=len(selected))
    partial_file = dest / "assets.partial.json"
    verified = load(partial_file) if partial_file.exists() else []
    rejected_file = dest / "rejected.json"
    rejected = load(rejected_file) if rejected_file.exists() else {}
    previously_committed = {r["image_id"] for r in verified} | set(rejected)
    hashes.update(r["sha256"] for r in verified)
    stills.update(r["phash"] for r in verified)
    pending = (row for row in selected if row["image_id"] not in previously_committed)
    with ThreadPoolExecutor(max_workers=12) as pool:
        for index, row in enumerate(pool.map(partial(download, output=dest), pending), start=1):
            if index % 50 == 0:
                write(partial_file, verified)
                write(rejected_file, rejected)
                report(phase="collecting_independent_evidence", selected=len(selected),
                       attempted=index + len(previously_committed), committed=len(verified))
            if row["status"] == "download_error" or row["sha256"] in hashes:
                rejected[row["image_id"]] = {"reason": row["status"] if row["status"] == "download_error"
                                             else "duplicate", "time": time.time()}
                continue
            fingerprint = perceptual(dest / row["path"])[0]
            if any((fingerprint ^ previous).bit_count() <= 6 for previous in stills):
                rejected[row["image_id"]] = {"reason": "near_duplicate", "time": time.time()}
                continue
            hashes.add(row["sha256"])
            stills.add(fingerprint)
            verified.append(dict(row, status="validation_only", phash=fingerprint))
    # Reconcile references frozen while this independent batch was downloading.
    # Only the commit and reference freeze share a lock.
    with (S / "cycle-source-isolation.lock").open("a") as isolation:
        fcntl.flock(isolation, fcntl.LOCK_EX)
        concurrent_refs = [p for p in P.glob("teacher-wave-1*/reference.jsonl")
                           if p.stat().st_mtime >= isolation_start]
        late_groups, late_hashes, late_phashes = set(), set(), set()
        for reference in concurrent_refs:
            for row in rows(reference):
                late_groups.add(row["source_group_id"])
                late_hashes.update((row["sha256"], row.get("original_sha256", row["sha256"])))
                late_phashes.add(perceptual(reference.parent / row["path"])[0])
        eligible = []
        for row in verified:
            if (row["source_group_id"] in late_groups or row["sha256"] in late_hashes
                    or any((row["phash"] ^ other).bit_count() <= 6 for other in late_phashes)):
                rejected[row["image_id"]] = {"reason": "concurrent_training_reservation", "time": time.time()}
            else:
                eligible.append(row)
        verified = eligible
        write(rejected_file, rejected)
        write(dest / "assets.json", verified)
        partial_file.unlink(missing_ok=True)
    return dict(images=len(verified), recovered=sorted(missing & {k for r in verified for k in r["positive"]}))


def evaluate_cycle(cycle, work, report, recheck=False):
    from scripts.vision_siglip_bulk_job import evaluate_batch

    extra = paths(cycle)[len(BASE_HOLDOUTS):]
    holdout_receipt = work / "holdout/assets.json"
    fresh = load(holdout_receipt) if holdout_receipt.exists() else []
    banks = ([p.parents[1].name for p in fits(cycle) if p.parents[1].name != "bulk-01"]
             if recheck else [])
    if not recheck and (work / "results/fit.json").exists():
        banks.append(cycle)
    outputs = {}
    if recheck and not fresh:
        for bank in banks:
            receipts = (ROOT / bank / "results").glob("assessment-cycle-[0-9][0-9][0-9].json")
            latest = max((path for path in receipts if path.stem.removeprefix("assessment-") <= cycle),
                         default=None)
            if latest is not None:
                outputs[bank] = str(latest)
    elif banks:
        outputs = evaluate_batch(report, cycle, banks, extra,
                                 packet_name=None if recheck else "fit-assessment")
    if recheck:
        write(work / "recheck.json", outputs)
        if not fresh:
            return dict(banks=outputs, new_holdout=0)
        from scripts.vision_siglip_cycle_package import prepare_package

        early = work / "existing-head-promotion"
        early.mkdir(exist_ok=True)
        receipt = early / "receipt.json"
        if not receipt.exists():
            try:
                written = prepare_package(cycle, early, outputs, report, audit_only=True)
            except (ValueError, OSError, subprocess.SubprocessError) as error:
                written = dict(outcome="early_promotion_error", reason=str(error))
            write(receipt, written)
        matrix = early / "release-class-evidence.json"
        if fresh and matrix.exists():
            from scripts.vision_siglip_calibration import run_trials

            run_trials(cycle, early, outputs, load(matrix), report)
        from scripts.vision_supervisor_jobs import S

        name = f"siglip-{cycle}-semantic"
        with (S / f"{name}.log").open("a") as log:
            subprocess.Popen([sys.executable, "-u", "-m", "scripts.vision_supervisor", "--worker", name],
                             stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    else:
        prior = work / "recheck.json"
        write(work / "assessments.json", (load(prior) if prior.exists() else {}) | outputs)
    return dict(banks=outputs, new_holdout=len(fresh))


def package(cycle, work, report):
    from scripts.vision_siglip_cycle_package import prepare_package

    assessments = load(work / "recheck.json") | load(work / "assessments.json")
    if cycle not in assessments and not load(work / "holdout/assets.json"):
        from scripts.vision_supervisor_jobs import S

        for path in sorted(S.glob("siglip-cycle-*-package.result.json"), reverse=True):
            if path.name.split("-")[2] >= cycle.split("-")[1]:
                continue
            prior_result = load(path)
            if prior_result.get("code") == 0:
                prior_details = prior_result["details"]
                if prior_details.get("outcome") != "awaiting_new_release_evidence":
                    result = dict(outcome="awaiting_new_release_evidence", newly_release_ready=0,
                                  prior_receipt=str(path), production_changed=False)
                    write(work / "package-receipt.json", result)
                    return result
    early = work / "existing-head-promotion/receipt.json"
    prior = load(early) if early.exists() else {}
    calibration = early.parent / "release-calibration"
    if cycle not in assessments and not any(calibration.glob("*.json")) and prior.get("outcome") in {
            "candidate_bundle_ready", "no_independently_supported_increment", "accumulating_scope"}:
        result = prior
    else:
        result = prepare_package(cycle, work, assessments, report, calibration=calibration)
    write(work / "package-receipt.json", result)
    return result


def execute_cycle(name, report):
    from scripts.vision_siglip_bulk_job import fit, prepare
    from scripts.vision_supervisor_jobs import P, teacher

    _, _, number, phase = name.split("-", 3)
    cycle = f"cycle-{number}"
    work = ROOT / cycle
    work.mkdir(parents=True, exist_ok=True)
    if phase == "plan":
        return 0, plan_batch(cycle, work, report)
    if phase == "acquire":
        return 0, acquire(cycle, work, report)
    if phase == "holdout":
        return 0, holdout(cycle, work, report)
    if phase == "recheck":
        from scripts.vision_supervisor_jobs import S

        for newer in sorted(ROOT.glob("cycle-*/batch-assessment/independent.json"), reverse=True):
            successor = newer.parents[1].name
            if successor <= cycle:
                break
            job = f"siglip-{successor}-recheck"
            heartbeat = S / f"{job}.heartbeat.json"
            result = S / f"{job}.result.json"
            if heartbeat.exists() and time.time() - heartbeat.stat().st_mtime < 180:
                active = not result.exists() or heartbeat.stat().st_mtime > result.stat().st_mtime
                if active:
                    return 2, {"reason": "A later full assessment covers this cohort", "successor": successor}
        return 0, evaluate_cycle(cycle, work, report, recheck=True)
    if phase == "teacher":
        if not any((path / "assets.jsonl").stat().st_size for path in teacher_sources(P, int(number))):
            return 0, {"outcome": "no_novel_training_assets"}
        code, result = teacher(f"teacher-{1000 + int(number)}", report)
        return (0, {**result, "outcome": "no_eligible_teacher_inputs"}) if code == 2 and (
            result.get("reason", "").startswith("No decodable") or "new_source_candidates" in result) else (code, result)
    if phase == "prepare":
        from scripts.vision_supervisor_jobs import S

        previous_fit = S / f"siglip-cycle-{int(number) - 1:03d}-fit.result.json"
        if (previous_fit.exists() and load(previous_fit)["details"].get("outcome")
                not in {"retained_for_larger_fit"}
                and not (P / f"teacher-wave-{1000 + int(number)}/evidence.final.jsonl").exists()):
            return 0, {"outcome": "unchanged_training_evidence"}
        if not (P / f"teacher-wave-{1000 + int(number)}/evidence.final.jsonl").exists():
            previous = next((p for p in sorted(ROOT.glob("cycle-*/source/manifest.json"), reverse=True)
                             if p.parents[1].name < cycle and not p.parent.is_symlink()), None)
            if previous is None:
                return 0, {"outcome": "no_new_teacher_evidence"}
            source = work / "source"
            if not source.exists():
                source.symlink_to(Path("..") / previous.parents[1].name / "source",
                                  target_is_directory=True)
            report(phase="reconciling_frozen_training_source", source=str(previous))
        code, result = prepare(report, cycle, cycle_holdouts=[p / "assets.json" for p in paths("cycle-999999")],
                               exclude_fits=fits(cycle))
        return (0, {**result, "outcome": "insufficient_disjoint_evidence"}) if code == 3 else (code, result)
    if phase in {"fit", "fit-retained"}:
        if not (work / "cohort.json").exists():
            return 0, {"outcome": "no_new_fit_cohort"}
        cohort = load(work / "cohort.json")
        dispatched = (work / "run.sh").exists()
        fitted = set().union(*(load(path)["classes"] for path in fits(cycle)))
        overlap = fitted.intersection(cohort["classes"])
        if overlap and not dispatched:
            return 0, dict(outcome="retained_cohort_superseded", fitted_overlap=sorted(overlap))
        return fit(report, cycle)
    if phase == "evaluate":
        return 0, evaluate_cycle(cycle, work, report)
    if phase == "package":
        return 0, package(cycle, work, report)
    if phase == "semantic":
        from scripts.vision_siglip_semantic import run

        code, result = run(cycle, work / "semantic-evidence", report)
        if code == 0 and result.get("source_positive_corroborated", 0) and (work / "recheck.json").exists():
            from scripts.vision_siglip_cycle_package import prepare_package

            promotion = work / "semantic-promotion"
            promotion.mkdir(exist_ok=True)
            data = load(work / "recheck.json")
            assessment = work / "results" / f"assessment-{cycle}.json"
            if assessment.exists():
                data[cycle] = str(assessment)
            receipt = prepare_package(cycle, promotion, data, report,
                                      calibration=work / "existing-head-promotion/release-calibration")
            write(promotion / "receipt.json", receipt)
            result["scope_after_state_corroboration"] = receipt.get("total_recognition_classes")
        return code, result
    raise ValueError(f"Unknown cycle phase: {phase}")
