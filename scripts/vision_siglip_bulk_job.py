"""Orchestrate the uncapped additive head campaign on the existing GPU queue."""
import hashlib
import json
import re
from pathlib import Path
import shlex
import subprocess
import sys

from scripts.vision_siglip_expansion_job import BASELINE, ROOT
from scripts.vision_supervisor_jobs import (
    WINDOWS, WSL, digest, pull, require_windows_storage, schedule, ssh, task_state, watch, wsl,
)

SOURCE = Path("data/staging/vision-100/supervisor/training-inputs/weak-3fb1d75795df65e3/manifest.json")
TARGETS = Path("data/vision/hybrid/vision300-targets-v1.json")
ROSTER = Path("data/staging/vision-reevaluation/roster.jsonl")
ORIGINALS = ["assortment-healthy-food-fridge(1).jpg", "arrangement-different-foods-organized-fridge.webp"]
WORK = ROOT / "bulk-01"
COHORT = WORK / "cohort.json"


def prepare(report, campaign="bulk-01", cycle_holdouts=(), exclude_fits=()):
    work = ROOT / campaign
    cohort_path = work / "cohort.json"
    source = SOURCE
    if campaign.startswith("cycle-"):
        from scripts.build_vision300_weak_fixture import build
        from scripts.vision_supervisor_jobs import P
        source = work / "source/manifest.json"
        if not source.exists():
            build(P, TARGETS, ROSTER, source.parent)
    elif campaign == "bulk-04":
        from scripts.build_vision300_weak_fixture import build
        from scripts.vision_supervisor_jobs import P
        source = ROOT / "delta-source-04/manifest.json"
        if not source.exists():
            report(phase="reconciling_new_teacher_evidence")
            build(P, TARGETS, ROSTER, source.parent)
    elif campaign == "bulk-03":
        source = ROOT / "delta-source-03/manifest.json"
    elif campaign != "bulk-01":
        from scripts.refresh_siglip_bulk_source import DEST, merge
        source = DEST / "manifest.json"
        if not source.exists():
            merge()
    if not cohort_path.exists():
        report(phase="building_unlimited_cohort")
        extra = []
        if campaign == "bulk-03":
            extra = ["--exclude-heads", str(ROOT / "bulk-02/results/fit.json"), "--split-salt", "delta-03:"]
            for name in ("extended-holdout", "grocery-holdout"):
                extra.extend(("--validation", str(ROOT / name / "assets.json")))
        if campaign == "bulk-04":
            extra = ["--split-salt", "delta-04:"]
            for batch in ("02", "03"):
                extra.extend(("--exclude-heads", str(ROOT / f"bulk-{batch}/results/fit.json")))
            for name in ("extended-holdout", "grocery-holdout", "grocery-holdout-plus", "followup-holdout"):
                extra.extend(("--validation", str(ROOT / name / "assets.json")))
        if campaign.startswith("cycle-"):
            extra = ["--split-salt", f"{campaign}:", "--balanced-groups"]
            for path in exclude_fits:
                extra.extend(("--exclude-heads", str(path)))
            for path in cycle_holdouts:
                extra.extend(("--validation", str(path)))
        command = [sys.executable, "-u", "-m", "scripts.vision_siglip_bulk", "prepare",
                        "--source", str(source), "--targets", str(TARGETS), "--baseline",
                        str(BASELINE / "model/beta-review-policy.json"), "--roster", str(ROSTER),
                        "--validation", str(ROOT / "openimages-validation/assets.json"), "--output",
                        str(work), "--fit-groups", "3" if campaign == "bulk-01" else "2",
                        *extra, "--exclude", *ORIGINALS]
        if campaign == "bulk-04" or campaign.startswith("cycle-"):
            result = subprocess.run(command, capture_output=True, text=True, timeout=3600)
            if result.returncode and "No class has disjoint fit and calibration evidence" in result.stderr:
                return 3, {"reason": "Teacher batch added no new classes with disjoint fit and calibration evidence"}
            result.check_returncode()
        else:
            subprocess.run(command, check=True, timeout=3600)
    data = json.loads(cohort_path.read_text())
    if campaign != "bulk-01":
        new_classes = set(data["classes"]) - set(json.loads(COHORT.read_text())["classes"])
        if not new_classes:
            return 3, {"reason": "Refreshed data has no additional eligible classes", "classes": len(data["classes"])}
    return 0, dict(classes=len(data["classes"]), crop_samples=len(data["rows"]),
                   cohort_sha256=digest(cohort_path))


def fit(report, campaign="bulk-01"):
    work = ROOT / campaign
    cohort_path = work / "cohort.json"
    source = work / "source/manifest.json" if campaign.startswith("cycle-") else {
              "bulk-01": SOURCE, "bulk-02": ROOT / "refreshed-source/manifest.json",
              "bulk-03": ROOT / "delta-source-03/manifest.json",
              "bulk-04": ROOT / "delta-source-04/manifest.json"}[campaign]
    cohort = json.loads(cohort_path.read_text())
    fingerprint = digest(cohort_path)
    remote = f"{WINDOWS}/siglip-bulk-{fingerprint[:12]}"
    task = f"CookWhat-Vision300-SigLIP-Bulk-{fingerprint[:12]}"
    if task_state(task).get("State") not in {"Queued", "Running"}:
        exit_code = wsl(f"cat {remote}/results/exit-code 2>/dev/null || true\n",
                        capture_output=True).stdout.strip()
        if exit_code != "0":
            report(phase="reconciling_historical_pixels", classes=len(cohort["classes"]), task=task)
            runner = work / "run.sh"
            runner.write_text("""#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p results
exec >>results/job.log 2>&1
if grep -qx 0 results/exit-code 2>/dev/null; then exit 0; fi
trap 'rc=$?; echo "$rc" >results/exit-code.tmp; mv results/exit-code.tmp results/exit-code' EXIT
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2 PYTHONPATH="$PWD"
"$HOME/CookWhatDomainPilot/.venv/bin/python" -u -m scripts.vision_siglip_bulk fit \\
  --cohort cohort.json --encoder "$HOME/CookWhatDomainPilot/models/visual-pilot/vision-fp32.onnx" \\
  --images ../siglip-image-cache --cache ../siglip-feature-cache --output results \\
  --gpu-lock ../../bench.lock --migrate ../siglip-expansion-0?-*
""")
            wsl(f"mkdir -p {remote}/results {WINDOWS}/siglip-image-cache/images\n")
            send(remote, work, "run.sh", "cohort.json", extra=(
                "scripts/vision_siglip_bulk.py", "scripts/vision_siglip_expansion.py",
                "backend/app/vision/providers/siglip2.py"))
            if wsl(f"sha256sum {remote}/cohort.json\n", capture_output=True).stdout.split()[0] != fingerprint:
                raise RuntimeError("Remote bulk cohort hash mismatch")
            missing = wsl(f"""set -euo pipefail
cd {WINDOWS}
for source in student-*/images siglip-expansion-*/images; do
    if test -d "$source"; then cp -aln "$source"/. siglip-image-cache/images/; fi
done
python3 - {remote}/cohort.json <<'PY2'
import json,sys
from pathlib import Path
for name in sorted({{row['path'] for row in json.load(open(sys.argv[1]))['rows']}}):
    if not (Path('siglip-image-cache')/name).exists():
        print(name)
PY2
""", capture_output=True, timeout=180).stdout.splitlines()
            report(phase="transferring_only_missing_pixels", task=task, missing_images=len(missing))
            if missing:
                send(f"{WINDOWS}/siglip-image-cache", source.parent, *missing)
            wsl(f"rm -f {remote}/results/exit-code\n")
            schedule(task, f"{remote}/run.sh")
    terminal = watch(task, remote, ["results/job.log", "results/fit.json"], report,
                     exit_file="results/exit-code", pattern="scripts.vision_siglip_bulk")
    results = work / "results"
    results.mkdir(exist_ok=True)
    receipts = {name: pull(f"{remote}/results/{name}", results / name)
                for name in ("fit.json", "bulk-heads.npz", "job.log")}
    fitted = json.loads((results / "fit.json").read_text())
    if fitted["cohort_sha256"] != fingerprint or fitted["model_sha256"] != receipts["bulk-heads.npz"]:
        raise RuntimeError("Bulk fit provenance diverged")
    return 0, dict(task=task, terminal=terminal, receipts=receipts, fitted_classes=len(fitted["classes"]),
                   cache_reuse=fitted["cache_reuse"], computed=fitted["computed"])


def send(remote, folder, *names, extra=()):
    require_windows_storage()
    command = ["tar", "-cf", "-", "-C", str(folder.resolve()), *names]
    if extra:
        command.extend(["-C", str(Path.cwd()), *extra])
    with subprocess.Popen(command, stdout=subprocess.PIPE) as archive:
        ssh(f"{WSL} -- tar -xf - -C {shlex.quote(remote)}", stdin=archive.stdout, timeout=2400)
        archive.stdout.close()
        if archive.wait() != 0:
            raise RuntimeError(f"Bulk transfer failed: {remote}")


def reusable_rows(assessment, manifest, current_records, fit_sha):
    previous = json.loads(assessment.read_text())
    if previous["fit_sha256"] != fit_sha or previous["manifest_sha256"] != digest(manifest):
        return {}
    previous_records = {row["id"]: row for row in json.loads(manifest.read_text())}
    return {row["id"]: dict(previous["rows"][row["id"]], cache_hits=0, computed=0,
                            seconds=0, reused_assessment=True, encoder_seconds=0)
            for row in current_records if row == previous_records.get(row["id"])
            and row["id"] in previous["rows"]}


def evaluate(report, campaign="bulk-01", extended=False, supplemental=False, followup=False, cycle_holdouts=(), cycle_id=None, trial_labels=(), manifest_only=None):
    work = ROOT / campaign
    results = work / "results"
    if not (results / "fit.json").exists():
        return 2, {"reason": "Awaiting bulk CUDA fit"}
    fitted = json.loads((results / "fit.json").read_text())
    validation = ROOT / "openimages-validation"
    suffix = f"-{cycle_id}" if cycle_id else "-followup" if followup else "-extended-plus" if supplemental else "-extended" if extended else ""
    if trial_labels:
        suffix += "-calibration-" + hashlib.sha256(json.dumps(trial_labels).encode()).hexdigest()[:10]
    inputs = manifest_only or work / f"assessment-input{suffix}"
    inputs.mkdir(exist_ok=True)
    pixels = inputs / "images"
    pixels.mkdir(exist_ok=True)
    prior = {digest(Path(p)) for p in ORIGINALS}
    records = []
    directories = [validation]
    if extended:
        directories.extend(ROOT / name for name in ("extended-holdout", "grocery-holdout"))
    if supplemental:
        directories.append(ROOT / "grocery-holdout-plus")
    if followup:
        directories.append(ROOT / "followup-holdout")
    directories.extend(cycle_holdouts)
    included = set()
    for directory in directories:
        for row in json.loads((directory / "assets.json").read_text()):
            if row["status"] != "validation_only" or row["sha256"] in included:
                continue
            included.add(row["sha256"])
            records.append(dict(id=f"oi:{row['image_id']}", positive=row["positive"], known_absent=row["known_absent"],
                                complete=False, negative_scene=False, sha256=row["sha256"],
                                source=directory / row["path"], license=row["license_url"]))
    for row in map(json.loads, ROSTER.read_text().splitlines()):
        records.append(dict(id=f"scene:{row['id']}", positive=row["truth"], known_absent=[],
                            complete=True, negative_scene=not row["truth"], sha256=row["sha256"],
                            source=ROSTER.parent / row["path"], license=row["license"]))
    if trial_labels:
        labels = set(trial_labels)
        if not labels <= set(fitted["classes"]):
            raise ValueError("Calibration labels must belong to the fitted bank")
        records = [row for row in records if row["complete"] or labels.intersection(
                   row["positive"] + row["known_absent"])]
    for row in records:
        source = row.pop("source")
        if row["sha256"] in prior or digest(source) != row["sha256"] or not row["license"]:
            raise ValueError(f"Unlicensed, private or mismatched validation input: {source}")
        row["path"] = f"images/{row['sha256']}{source.suffix.lower()}"
        if not (inputs / row["path"]).exists():
            (inputs / row["path"]).hardlink_to(source)
    from scripts.vision_siglip_expansion import write
    evidence = inputs / "independent.json"
    write(evidence, records)
    fingerprint = digest(evidence)
    if manifest_only is not None:
        return records
    if trial_labels:
        trial_key = hashlib.sha256(json.dumps(trial_labels).encode()).hexdigest()[:8]
        fingerprint_key = f"{fingerprint[:8]}-{trial_key}"
    else:
        fingerprint_key = fingerprint[:8]
    run_id = f"siglip-bulk-eval-{fitted['model_sha256'][:8]}-{fingerprint_key}"
    remote = f"{WINDOWS}/{run_id}"
    task = f"CookWhat-Vision300-{run_id}"
    if task_state(task).get("State") not in {"Queued", "Running"}:
        exit_code = wsl(f"cat {remote}/results/exit-code 2>/dev/null || true\n",
                        capture_output=True).stdout.strip()
        if exit_code != "0":
            report(phase="transferring_independent_licensed_photos", task=task, images=len(records))
            wsl(f"mkdir -p {remote}/results\n")
            runner = inputs / "run.sh"
            runner.write_text("""#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p results
exec >>results/job.log 2>&1
if grep -qx 0 results/exit-code 2>/dev/null; then exit 0; fi
trap 'rc=$?; echo "$rc" >results/exit-code.tmp; mv results/exit-code.tmp results/exit-code' EXIT
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2 PYTHONPATH="$PWD"
exec 9>../../bench.lock
flock 9
"$HOME/CookWhatDomainPilot/.venv/bin/python" -u -m scripts.vision_siglip_bulk_eval \\
  --fit fit.json --encoder "$HOME/CookWhatDomainPilot/models/visual-pilot/vision-fp32.onnx" \\
  --manifest independent.json --cache ../siglip-feature-cache --output results/assessment.json
""")
            if trial_labels:
                flags = " --cached-only" + "".join(" --trial-label " + shlex.quote(k) for k in trial_labels)
                runner.write_text(runner.read_text().rstrip() + flags + "\n")
            send(remote, inputs, "independent.json", "run.sh", extra=(
                "scripts/vision_siglip_bulk.py", "scripts/vision_siglip_bulk_eval.py",
                "scripts/vision_siglip_expansion.py", "backend/app/vision/providers/presence_policy.py",
                "backend/app/vision/providers/siglip2.py", "backend/app/vision/jobs.py", "backend/app/vision/upload.py"))
            if extended:
                # Import only requested photos, once, into the shared content-addressed store.
                missing = wsl(f"""cd {WINDOWS}
python3 - {run_id} <<'PY2'
import json
import sys
from pathlib import Path

run = Path(sys.argv[1])
shared = Path("siglip-evaluation-pixels")
shared.mkdir(exist_ok=True)
(run / "images").mkdir(exist_ok=True)
needed = set(Path(row["path"]).name for row in json.loads((run / "independent.json").read_text()))
marker = shared / ".legacy-imported"
if not marker.exists():
    for directory in sorted(Path(".").glob("siglip-bulk-eval-*/images"), reverse=True):
        for source in directory.iterdir():
            if source.is_file():
                try:
                    (shared / source.name).hardlink_to(source)
                except FileExistsError:
                    pass
    marker.touch()
for name in sorted(needed):
    target = run / "images" / name
    if target.exists():
        continue
    source = shared / name
    if source.exists():
        target.hardlink_to(source)
    else:
        print(f"images/{{name}}")
PY2
""", capture_output=True, timeout=120).stdout.splitlines()
                if missing:
                    send(remote, inputs, *missing)
                    wsl(f"""cd {remote}
python3 - <<'PY2'
from pathlib import Path
for path in Path("images").iterdir():
    try:
        (Path("../siglip-evaluation-pixels") / path.name).hardlink_to(path)
    except FileExistsError:
        pass
PY2
""")
            else:
                send(remote, inputs, "images")
            if cycle_id and not trial_labels:
                previous = sorted(results.glob("assessment-cycle-*.json"), reverse=True)
                for earlier in previous:
                    previous_cycle = earlier.stem.removeprefix("assessment-")
                    if previous_cycle >= cycle_id:
                        continue
                    previous_manifest = work / f"assessment-input-{previous_cycle}" / "independent.json"
                    if previous_manifest.exists():
                        seed = reusable_rows(earlier, previous_manifest, records, digest(results / "fit.json"))
                        if seed:
                            write(inputs / "seed.json", dict(fit_sha256=digest(results / "fit.json"),
                                  manifest_sha256=fingerprint, rows=seed))
                            send(remote, inputs, "seed.json")
                            break
            send(remote, results, "fit.json", "bulk-heads.npz")
            wsl(f"rm -f {remote}/results/exit-code\n")
            schedule(task, f"{remote}/run.sh")
    terminal = watch(task, remote, ["results/job.log", "results/assessment.json"], report,
                     exit_file="results/exit-code", pattern="scripts.vision_siglip_bulk_eval")
    report(phase="collecting_independent_assessment", task=task)
    assessment = results / f"assessment{suffix}.json"
    receipt = pull(f"{remote}/results/assessment.json", assessment)
    measured = json.loads(assessment.read_text())
    if measured["fit_sha256"] != digest(results / "fit.json") or measured["manifest_sha256"] != fingerprint:
        raise RuntimeError("Independent assessment does not match frozen inputs")
    return 0, dict(task=task, terminal=terminal, images=len(measured["rows"]), sha256=receipt,
                   assessment=str(assessment), production_changed=False)


def acquire_tail(report, campaign):
    from scripts.vision_supervisor_jobs import P, S, rows

    coverage = json.loads((S / "coverage.json").read_text())
    known = set(json.loads(COHORT.read_text())["classes"])
    followup = campaign == "followup"
    if followup:
        coverage = json.loads((S / "coverage.now.json").read_text())
        known.update(*(json.loads((ROOT / f"bulk-{batch}/results/fit.json").read_text())["classes"]
                       for batch in ("02", "03")))
    scope = {row["ingredient_id"]: row for row in json.loads(TARGETS.read_text())["targets"]}
    pending = [row for row in coverage["per_target"] if row["ingredient_id"] not in known
               and row["source_candidate_images"] < 15
               and scope[row["ingredient_id"]].get("evidence_requirement") != "ocr_or_gtin_corroboration_required"]
    pending.sort(key=lambda row: (-row["active_recipe_uses"], row["source_candidate_images"], row["ingredient_id"]))
    output = P / ("deficits-bulk-tail03" if followup else "deficits-bulk-tail01")
    output.mkdir(exist_ok=True)
    roster = output / "deficit-roster.json"
    if not roster.exists():
        from scripts.vision_siglip_expansion import write
        profiles = json.loads(Path("data/vision/hybrid/vision300-source-profiles-v1.json").read_text())
        selection = []
        for row in pending[:18 if followup else 12]:
            key = row["ingredient_id"]
            english = row["labels"]["en"]
            queries = ([english, f"{english} raw"] if followup else
                       [f"{english} uncooked ingredient kitchen", f"{english} fresh unprepared food"])
            selection.append(dict(id=key, gap=16, queries=queries,
                                  categories=profiles["commons"].get(key, [])[:1] if followup else []))
        write(roster, selection)
    exclusions = sorted(p for p in P.glob("*/assets.jsonl") if p.parent != output)
    command = [sys.executable, "-u", "-m", "scripts.acquire_vision100_deficits", str(S / "coverage.json"),
               "data/vision/hybrid/vision300-source-profiles-v1.json", str(output),
               "--pages", "1", "--workers", "1"]
    for path in exclusions:
        command.extend(["--exclude", str(path)])
    import os
    env = {**os.environ, "CWV_COMMONS_PACING_FILE": str((P / "commons-pacing.state").resolve())}
    report(phase="acquiring_underrepresented_licensed_assets", classes=len(json.loads(roster.read_text())))
    subprocess.run(command, env=env, check=True, timeout=3600)
    return 0, dict(source=str(output), images=sum(1 for _ in rows(output / "assets.jsonl")))


def summarize_followup():
    from scripts.vision_siglip_expansion import write

    evidence = ROOT / "next-coverage-queue.json"
    prior = json.loads(evidence.read_text())
    paths = [ROOT / f"bulk-{batch}/results/assessment-followup.json" for batch in ("02", "03")]
    reports = [json.loads(path.read_text()) for path in paths]
    if reports[0]["manifest_sha256"] != reports[1]["manifest_sha256"]:
        raise ValueError("Follow-up assessments used different evidence")
    measured = {key: value for report in reports
                for key, value in report["by_method"]["corroborated"].items()}
    reviewed = []
    for row in prior["independent_evidence_needed"] + prior["trained_with_heldout_positive"]:
        stats = measured.get(row["ingredient_id"], {})
        reviewed.append(dict(row, independent=stats))
    reviewed.sort(key=lambda row: (
        not bool(row["independent"].get("hit")), -row["active_recipe_uses"], row["ingredient_id"]))
    data = dict(images=len(reports[0]["rows"]), assessments={str(path): digest(path) for path in paths},
                cache=[dict(reused=r["evaluation_cache_hits"], computed=r["evaluation_computed"])
                       for r in reports],
                recovered_positives=sum(not row["independent_positive"]
                                        and bool(row["independent"].get("positive")) for row in reviewed),
                remaining_without_positives=sum(not row["independent"].get("positive") for row in reviewed),
                fitted_unreleased=reviewed, training_or_disambiguation_needed=prior["training_or_disambiguation_needed"])
    output = ROOT / "followup-coverage.json"
    write(output, data)
    return 0, {key: data[key] for key in ("images", "cache", "recovered_positives",
                                          "remaining_without_positives")} | {"report": str(output)}


def evaluate_batch(report, cycle, campaigns, holdouts, *, trials=None, packet_name=None):
    """Send one licensed photo manifest and score all pending banks in one RTX job."""
    import shutil
    from scripts.vision_siglip_expansion import write

    trials = trials or {}
    mode = "-batch-calibration" if trials else ""
    outputs = {bank: ROOT / bank / "results" / f"assessment-{cycle}{mode}.json" for bank in campaigns}
    missing = [bank for bank, output in outputs.items() if not output.exists()]
    if not missing:
        return {key: str(path) for key, path in outputs.items()}
    packet = ROOT / cycle / (packet_name or ("batch-calibration" if trials else "batch-assessment"))
    records = evaluate(report, missing[0], extended=True, supplemental=True, followup=True,
                       cycle_holdouts=holdouts, cycle_id=cycle, manifest_only=packet,
                       trial_labels=())
    if trials:
        labels = {key for bank in missing for key in trials[bank]}
        records = [row for row in records if row["complete"] or labels.intersection(
                   row["positive"] + row["known_absent"])]
        write(packet / "independent.json", records)
    manifest = packet / "independent.json"
    manifest_hash = digest(manifest)
    ledger = []
    for bank in missing:
        results = ROOT / bank / "results"
        folder = packet / bank
        folder.mkdir(exist_ok=True)
        for name in ("fit.json", "bulk-heads.npz"):
            target = folder / name
            if not target.exists():
                target.hardlink_to(results / name)
        fit_hash = digest(folder / "fit.json")
        ledger.append((bank, fit_hash))
        labels_for_bank = set(trials.get(bank, []))
        bank_records = [row for row in records if not labels_for_bank or row["complete"] or
                        labels_for_bank.intersection(row["positive"] + row["known_absent"])]
        for earlier in sorted(results.glob(f"assessment-cycle-*{mode}.json"), reverse=True):
            previous_cycle = earlier.stem.removeprefix("assessment-").removesuffix(mode) if mode else earlier.stem.removeprefix("assessment-")
            if re.fullmatch(r"cycle-[0-9]+", previous_cycle) is None:
                continue
            if trials:
                prior_packet = ROOT / previous_cycle / "batch-calibration"
                prior_banks = prior_packet / "banks.json"
                if not prior_banks.exists():
                    continue
                bank_map = json.loads(prior_banks.read_text())
                if not isinstance(bank_map, dict) or not labels_for_bank.issubset(bank_map.get(bank, [])):
                    continue
                candidates = (prior_packet / "independent.json",)
            else:
                candidates = (ROOT / previous_cycle / "batch-assessment/independent.json",
                              ROOT / previous_cycle / "fit-assessment/independent.json",
                              ROOT / bank / f"assessment-input-{previous_cycle}/independent.json")
            for previous_manifest in candidates:
                if not previous_manifest.exists():
                    continue
                seed = reusable_rows(earlier, previous_manifest, bank_records, fit_hash)
                if trials:
                    seed = {key: row for key, row in seed.items() if "trial_view_margins" in row}
                if seed:
                    write(folder / "seed.json", dict(fit_sha256=fit_hash, manifest_sha256=manifest_hash, rows=seed))
                    break
            else:
                continue
            break
        seed_file = folder / "seed.json"
        if seed_file.exists():
            seed = json.loads(seed_file.read_text())
            if (seed["fit_sha256"] == fit_hash and seed["manifest_sha256"] == manifest_hash
                    and set(seed["rows"]) == {row["id"] for row in bank_records}):
                from scripts.vision_siglip_bulk_eval import summarize

                summarize(seed, json.loads((folder / "fit.json").read_text())["classes"])
                write(outputs[bank], seed)
    missing = [bank for bank in missing if not outputs[bank].exists()]
    if not missing:
        return {key: str(path) for key, path in outputs.items()}
    ledger = [(bank, fit) for bank, fit in ledger if bank in missing]
    write(packet / "banks.json", {bank: trials.get(bank, []) for bank in missing})
    fingerprint = hashlib.sha256(json.dumps([manifest_hash, ledger, trials]).encode()).hexdigest()[:16]
    run_id = f"siglip-batch-eval-{fingerprint}"
    remote = f"{WINDOWS}/{run_id}"
    task = f"CookWhat-Vision300-{run_id}"
    if task_state(task).get("State") not in {"Queued", "Running"}:
        state = wsl(f"cat {remote}/results/exit-code 2>/dev/null || true\n", capture_output=True).stdout.strip()
        if state != "0":
            report(phase="transferring_assessment_batch", task=task, banks=len(missing), images=len(records))
            wsl(f"mkdir -p {remote}/results {WINDOWS}/siglip-evaluation-pixels\n")
            (packet / "run.sh").write_text("""#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
exec >>results/job.log 2>&1
if grep -qx 0 results/exit-code 2>/dev/null; then exit 0; fi
trap 'rc=$?; echo "$rc" >results/exit-code.tmp; mv results/exit-code.tmp results/exit-code' EXIT
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2 PYTHONPATH="$PWD"
exec 9>../../bench.lock
flock 9
"$HOME/CookWhatDomainPilot/.venv/bin/python" -u -m scripts.vision_siglip_bulk_eval \
  --batch banks.json --manifest independent.json \
  --encoder "$HOME/CookWhatDomainPilot/models/visual-pilot/vision-fp32.onnx" --cache ../siglip-feature-cache
""")
            if trials:
                runner = packet / "run.sh"
                runner.write_text(runner.read_text().rstrip() + " --cached-only\n")
            send(remote, packet, "run.sh", "independent.json", "banks.json", *missing, extra=(
                "scripts/vision_siglip_bulk.py", "scripts/vision_siglip_bulk_eval.py",
                "scripts/vision_siglip_expansion.py", "backend/app/vision/providers/presence_policy.py",
                "backend/app/vision/providers/siglip2.py", "backend/app/vision/jobs.py", "backend/app/vision/upload.py"))
            # One archive of newly required pixels. Prior evaluation pixels are already content-addressed.
            absent = wsl(f"""cd {remote}
python3 - <<'PY2'
import hashlib
import json
from pathlib import Path
from time import time_ns

shared = Path("../siglip-evaluation-pixels")
Path("images").mkdir(exist_ok=True)
marker = shared / ".legacy-imported"
if not marker.exists():
    for directory in sorted(Path("..").glob("siglip-bulk-eval-*/images"), reverse=True):
        for source in directory.iterdir():
            if source.is_file():
                try:
                    (shared / source.name).hardlink_to(source)
                except FileExistsError:
                    pass
    marker.touch()
def verified(path, sha):
    if not path.exists():
        return False
    if {state != "0" and bool(state)}:
        with path.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        if actual != sha:
            path.replace(path.with_name(path.name + ".corrupt-" + str(time_ns())))
            return False
    return True

for record in json.loads(Path("independent.json").read_text()):
    target = Path(record["path"])
    source = shared / target.name
    if verified(target, record["sha256"]):
        continue
    if verified(source, record["sha256"]):
        target.hardlink_to(source)
    else:
        print(target)
PY2
""", capture_output=True, timeout=220).stdout.splitlines()
            for offset in range(0, len(absent), 256):
                chunk = absent[offset:offset + 256]
                report(phase="transferring_new_batch_pixels", task=task, completed=offset,
                       missing_images=len(absent), images=len(records))
                incoming = f"{remote}/incoming"
                wsl(f"mkdir -p {incoming}\n")
                send(incoming, packet, *chunk)
                wsl(f"""cd {remote}
python3 - <<'PY2'
import hashlib
from pathlib import Path
from time import time_ns
for path in Path("incoming/images").iterdir():
    if ".corrupt-" in path.name or not path.is_file():
        continue
    with path.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    if actual != path.stem:
        path.replace(path.with_name(path.name + ".corrupt-" + str(time_ns())))
        continue
    target = Path("images") / path.name
    path.replace(target)
    try:
        (Path("../siglip-evaluation-pixels") / target.name).hardlink_to(target)
    except FileExistsError:
        pass
PY2
""")
            wsl(f"rm -f {remote}/results/exit-code\n")
            schedule(task, f"{remote}/run.sh")
    watch(task, remote, ["results/job.log"], report, exit_file="results/exit-code",
          pattern="scripts.vision_siglip_bulk_eval")
    report(phase="collecting_batch_assessments", task=task, banks=len(missing))
    # One archive round trip for all receipts, using a local staging directory.
    collected = packet / fingerprint
    collected.mkdir(exist_ok=True)
    names = " ".join(shlex.quote(f"{bank}/assessment.json") for bank in missing)
    with subprocess.Popen(["tar", "-xf", "-", "-C", str(collected)], stdin=subprocess.PIPE) as archive:
        ssh(f"{WSL} -- tar -cf - -C {shlex.quote(remote)} {names}", stdout=archive.stdin, timeout=900)
        archive.stdin.close()
        if archive.wait() != 0:
            raise RuntimeError("Could not extract assessment batch")
    for bank, fit_hash in ledger:
        path = collected / bank / "assessment.json"
        measured = json.loads(path.read_text())
        if measured["fit_sha256"] != fit_hash or measured["manifest_sha256"] != manifest_hash:
            raise ValueError(f"{bank} batch assessment does not match frozen inputs")
        temporary = outputs[bank].with_suffix(".incoming")
        shutil.copyfile(path, temporary)
        temporary.replace(outputs[bank])
    return {key: str(path) for key, path in outputs.items()}
