"""Schedule and recover one sealed SigLIP expansion batch through the Pi supervisor."""
import json
import os
from pathlib import Path
import subprocess
import sys

from scripts.vision_supervisor_jobs import WINDOWS, WSL, digest, pull, schedule, ssh, task_state, watch, wsl

ROOT = Path("data/staging/vision-300-agile")
BASELINE = Path("/opt/cookwhat/releases/1.3.2-752085c-49e92acb167a")


def run(name, report):
    batch = name.removeprefix("siglip-expansion-")
    if batch != "01":
        prior = Path("data/staging/vision-100/supervisor") / f"siglip-expansion-{int(batch)-1:02}.result.json"
        if not prior.is_file() or json.loads(prior.read_text()).get("code") != 0:
            return 2, {"reason": "Awaiting the preceding batch's persisted full-photo evaluation"}
    folder = ROOT / f"batch-{batch}"
    cohort_path = folder / "cohort.json"
    cohort = json.loads(cohort_path.read_text())
    fingerprint = digest(cohort_path)
    remote = f"{WINDOWS}/{name}-{fingerprint[:12]}"
    task = f"CookWhat-Vision300-{name}-{fingerprint[:12]}"
    result = task_state(task)
    if result.get("State") not in {"Queued", "Running"}:
        report(phase="checking_remote_checkpoint", task=task, fitted_target_count=len(cohort["classes"]))
        status = wsl(f"cat {remote}/results/exit-code 2>/dev/null || true\n", capture_output=True).stdout.strip()
        if status != "0":
            setup = f"""set -euo pipefail
encoder="$HOME/CookWhatDomainPilot/models/visual-pilot/vision-fp32.onnx"
printf '%s  %s\\n' '{cohort["encoder_sha256"]}' "$encoder" | sha256sum --quiet -c -
mkdir -p {remote}/results
"""
            wsl(setup)
            runner = folder / "run.sh"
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
"$HOME/CookWhatDomainPilot/.venv/bin/python" -u -m scripts.vision_siglip_expansion train \\
  --cohort cohort.json --encoder "$HOME/CookWhatDomainPilot/models/visual-pilot/vision-fp32.onnx" \\
  --output results --cuda
""")
            report(phase="transferring_sealed_batch", task=task, samples=len(cohort["rows"]))
            files = sorted({row["path"] for row in cohort["rows"]})
            with subprocess.Popen(["tar", "-cf", "-", "-C", str(folder.resolve()), "run.sh", "cohort.json",
                                   *files, "-C", str(Path.cwd()), "scripts/vision_siglip_expansion.py",
                                   "backend/app/vision/providers/siglip2.py"], stdout=subprocess.PIPE) as archive:
                ssh(f"{WSL} -- tar -xf - -C {remote}", stdin=archive.stdout, timeout=1200)
                archive.stdout.close()
                if archive.wait() != 0:
                    raise RuntimeError("Cohort transfer failed")
            check = wsl(f"sha256sum {remote}/cohort.json\n", capture_output=True).stdout.split()[0]
            if check != fingerprint:
                raise RuntimeError("Remote cohort hash mismatch")
            wsl(f"cd {remote}\nif test -f results/exit-code; then mv results/exit-code results/exit-code.previous; fi\n")
            schedule(task, f"{remote}/run.sh")
    terminal = watch(task, remote, ["results/job.log", "results/fit.json"], report,
                     exit_file="results/exit-code", pattern="scripts.vision_siglip_expansion")
    files = ("fit.json", "prototypes.npz", "job.log")
    results = folder / "results"
    results.mkdir(exist_ok=True)
    receipts = {file: pull(f"{remote}/results/{file}", results / file) for file in files}
    fit = json.loads((results / "fit.json").read_text())
    if fit["cohort_sha256"] != fingerprint or fit["prototypes_sha256"] != receipts["prototypes.npz"]:
        raise RuntimeError("Fitted artifacts fail cohort or checksum validation")
    report(phase="private_whole_photo_evaluation", task=task, fitted_target_count=len(fit["classes"]))
    env = {**os.environ, "PYTHONPATH": f"{Path.cwd()}:{BASELINE}/runtime", "OPENBLAS_NUM_THREADS": "1",
           "COOKWHAT_VISION_MANIFEST": str(BASELINE / "model/beta-review-policy.json")}
    subprocess.run([sys.executable, "-u", "-m", "scripts.vision_siglip_expansion", "evaluate",
                    "--fit", str(results / "fit.json"), "--roster",
                    "data/staging/vision-reevaluation/roster.jsonl",
                    "--output", str(results / "independent.json"),
                    "--originals", "assortment-healthy-food-fridge(1).jpg",
                    "arrangement-different-foods-organized-fridge.webp"], check=True, env=env, timeout=2100)
    return 0, dict(task=task, terminal=terminal, receipts=receipts, evaluation=str(results / "independent.json"),
                   fitted_classes=len(fit["classes"]), production_changed=False)


def validate(batch, report):
    folder = ROOT / "openimages-validation"
    manifest = folder / "assets.json"
    frozen = ROOT / f"batch-{batch}/results"
    if not (manifest.exists() and (frozen / "fit.json").exists()):
        return 2, {"reason": "Awaiting fit and independent verification cohort"}
    fit = json.loads((frozen / "fit.json").read_text())
    fingerprint = digest(manifest)[:12]
    name = f"siglip-validation-{batch}-{fingerprint}"
    remote = f"{WINDOWS}/{name}"
    task = f"CookWhat-Vision300-{name}"
    paths = [r["path"] for r in json.loads(manifest.read_text()) if r["status"] == "validation_only"]
    input_dir = folder / f"batch-{batch}"
    input_dir.mkdir(exist_ok=True)
    label_rows = json.loads(Path("data/vision/hybrid/vision300-targets-v1.json").read_text())["targets"]
    (input_dir / "labels.json").write_text(json.dumps({row["ingredient_id"]: row["labels"]["en"] for row in label_rows}))
    (input_dir / "run.sh").write_text("""#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p results
exec >>results/job.log 2>&1
if grep -qx 0 results/exit-code 2>/dev/null; then exit 0; fi
trap 'rc=$?; echo "$rc" >results/exit-code.tmp; mv results/exit-code.tmp results/exit-code' EXIT
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2 PYTHONPATH="$PWD"
exec 9>../../bench.lock
flock 9
assets="$HOME/CookWhatDomainPilot/models/visual-pilot"
"$HOME/CookWhatDomainPilot/.venv/bin/python" -u -m scripts.vision_siglip_expansion validate-presence \\
  --fit fit.json --validation assets.json --encoder "$assets/vision-fp32.onnx" \\
  --text "$assets/text.onnx" --tokenizer "$assets/tokenizer.json" --baseline model \\
  --labels labels.json --output results/verified-labels.json
""")
    if task_state(task).get("State") not in {"Queued", "Running"}:
        status = wsl(f"cat {remote}/results/exit-code 2>/dev/null || true\n", capture_output=True).stdout.strip()
        if status != "0":
            report(phase="transferring_independent_licensed_photos", task=task, images=len(paths))
            wsl(f"mkdir -p {remote}\n")
            with subprocess.Popen(["tar", "-cf", "-", "-C", str(folder.resolve()), "assets.json", *paths,
                                   "-C", str(input_dir.resolve()), "run.sh", "labels.json",
                                   "-C", str(frozen.resolve()), "fit.json", "prototypes.npz",
                                   "-C", str(BASELINE), "model/beta-review-policy.json", "model/zero-shot.npy",
                                   "model/policy-negatives.npy", "backend/app/vision/providers/presence_policy.py",
                                   "backend/app/vision/providers/siglip2.py", "backend/app/vision/jobs.py",
                                   "backend/app/vision/upload.py", "-C", str(Path.cwd()),
                                   "scripts/vision_siglip_expansion.py"], stdout=subprocess.PIPE) as archive:
                ssh(f"{WSL} -- tar -xf - -C {remote}", stdin=archive.stdout, timeout=1200)
                archive.stdout.close()
                if archive.wait() != 0:
                    raise RuntimeError("Independent batch transfer failed")
            check = wsl(f"sha256sum {remote}/assets.json\n", capture_output=True).stdout.split()[0]
            if check != digest(manifest):
                raise RuntimeError("Validation manifest hash mismatch")
            wsl(f"rm -f {remote}/results/exit-code\n")
            schedule(task, f"{remote}/run.sh")
    terminal = watch(task, remote, ["results/job.log", "results/verified-labels.json"], report,
                     exit_file="results/exit-code", pattern="scripts.vision_siglip_expansion")
    files = ("verified-labels.json", "text-prototypes.npy", "job.log")
    receipts = {file: pull(f"{remote}/results/{file}", input_dir / file) for file in files}
    data = json.loads((input_dir / "verified-labels.json").read_text())
    if data["validation_manifest_sha256"] != digest(manifest) or data["prototypes_sha256"] != fit["prototypes_sha256"]:
        raise RuntimeError("Validation output does not match frozen inputs")
    return 0, dict(task=task, terminal=terminal, receipts=receipts, images=len(data["rows"]),
                   evaluation=str(input_dir / "verified-labels.json"))


def refresh(report):
    """Reuse the weak-fixture builder after the bounded new teacher waves."""
    from scripts.build_vision300_weak_fixture import build
    from scripts.vision_supervisor_jobs import P, REEVAL, TARGETS

    baseline = BASELINE / "model/beta-review-policy.json"
    refreshed = ROOT / "refreshed-weak"
    report(phase="reconciling_historical_and_new_teacher_evidence")
    stats = build(P, TARGETS, REEVAL / "roster.jsonl", refreshed)
    originals = ["assortment-healthy-food-fridge(1).jpg", "arrangement-different-foods-organized-fridge.webp"]
    command = [sys.executable, "-u", "-m", "scripts.vision_siglip_expansion", "prepare",
               "--source", str(refreshed / "manifest.json"), "--targets", str(TARGETS),
               "--baseline", str(baseline), "--roster", str(REEVAL / "roster.jsonl"),
               "--output", str(ROOT / "batch-03"), "--classes", "20", "--fit", "12", "--dev", "4"]
    for batch in ("01", "02"):
        command.extend(["--exclude-cohort", str(ROOT / f"batch-{batch}/cohort.json")])
    command.extend(["--exclude", *originals])
    subprocess.run(command, check=True, timeout=1800)
    cohort = json.loads((ROOT / "batch-03/cohort.json").read_text())
    return 0, dict(weak_fixture=stats, eligible_new_targets=len(cohort["classes"]), samples=len(cohort["rows"]))
