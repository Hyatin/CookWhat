"""One local teacher pass over licensed holdouts to corroborate food state for opt-in classes."""
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path

from scripts.stage_siglip_extended_holdout import ROOT
from scripts.vision_siglip_expansion import digest, write

POLICY = "internvl-food-state-v1"


def stage(cycle, work):
    from scripts.vision_siglip_cycle import load, paths

    done = set()
    for path in ROOT.glob("cycle-*/semantic-evidence/verified.json"):
        done.update(load(path)["images"])
    manifest = work / "reference.jsonl"
    if manifest.exists():
        return manifest
    rows = {}
    seen = set()
    pools = defaultdict(list)
    plan = load(ROOT / cycle / "plan.json")
    targets = set(plan["eval_targets"])
    audits = [p for p in ROOT.glob("cycle-*/**/release-class-evidence.json")
              if p.relative_to(ROOT).parts[0] <= cycle]
    highest = set()
    if audits:
        for label, banks in load(max(audits, key=lambda p: p.stat().st_mtime)).items():
            if any(row.get("experimental_blockers") == ["experimental_food_state"]
                   and row.get("known_positive_hits", 0) >= 2 for row in banks):
                highest.add(label)
        targets.intersection_update(highest)
    for folder in paths(cycle):
        for row in load(folder / "assets.json"):
            labels = targets.intersection(row["positive"])
            if (not labels or row["status"] != "validation_only" or (row["sha256"] in done or row["sha256"] in seen)
                    or not row["license_url"].replace("http://", "https://", 1).startswith(
                       "https://creativecommons.org/licenses/by/")):
                continue
            seen.add(row["sha256"])
            asset = dict(row, local=folder / row["path"])
            for key in labels:
                pools[key].append(asset)
    def ranking(row):
        title = (row.get("title") or "").casefold()
        cooking = ("ingredient", "fresh", "raw", "market", "grocery", "produce", "harvest", "butcher")
        ambiguous = ("aquarium", "wildlife", "halloween", "illustration", "recipe", "restaurant")
        return (any(word in title for word in ambiguous), not any(word in title for word in cooking),
                hashlib.sha256((POLICY + row["sha256"]).encode()).hexdigest())

    used_groups = defaultdict(set)
    per_label = Counter()
    (work / "images").mkdir(exist_ok=True)
    for quota in (2, 4, 8):
        for label in sorted(pools, key=lambda key: (key not in highest, len(pools[key]), key)):
            candidates = sorted(pools[label], key=ranking)
            for row in candidates:
                if per_label[label] >= quota or len(rows) >= 420:
                    break
                group = row["source_group_id"]
                sha = row["sha256"]
                if group in used_groups[label] or sha in rows:
                    continue
                path = row["local"]
                if digest(path) != sha:
                    raise ValueError(f"Semantic input changed: {path}")
                target = work / "images" / (sha + path.suffix)
                if not target.exists():
                    target.hardlink_to(path)
                labels = targets.intersection(row["positive"])
                rows[sha] = dict(id=row["image_id"], sha256=sha, path=str(target.relative_to(work)),
                                 positive=sorted(labels), source_group_id=group,
                                 license=row["license_url"], source_url=row["source_url"])
                for key in labels:
                    used_groups[key].add(group)
                    per_label[key] += 1
    temp = manifest.with_suffix(".tmp")
    temp.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows.values()))
    temp.replace(manifest)
    return manifest


def run(cycle, work, report):
    from scripts.report_vision100_coverage import rows
    from scripts.vision_siglip_bulk_job import send
    from scripts.vision_siglip_release_evidence import identities
    from scripts.vision_supervisor import lock
    from scripts.vision_supervisor_jobs import S, WINDOWS, pull, schedule, task_state, watch, wsl

    work.mkdir(exist_ok=True)
    guard = lock(S / "siglip-semantic-batch.lock")
    if guard is None:
        return 2, {"reason": "Another licensed food-state batch is active"}
    with guard:
        reference = stage(cycle, work)
        inputs = {record["id"]: record for record in rows(reference)}
        if not inputs:
            return 0, {"outcome": "no_novel_positive_images"}
        fingerprint = digest(reference)[:16]
        remote = f"{WINDOWS}/siglip-food-state-{fingerprint}"
        task = f"CookWhat-Vision300-SigLIP-Food-State-{fingerprint}"
        if task_state(task).get("State") not in {"Queued", "Running"}:
            marker = wsl(f"cat {remote}/results/exit-code 2>/dev/null || true\n", capture_output=True).stdout.strip()
            if marker != "0":
                report(phase="transferring_licensed_food_state_batch", images=len(inputs))
                wsl(f"mkdir -p {remote}/results\n")
                (work / "run.sh").write_text("""#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
exec >>results/job.log 2>&1
if grep -qx 0 results/exit-code 2>/dev/null; then exit 0; fi
trap 'rc=$?; echo "$rc" >results/exit-code.tmp; mv results/exit-code.tmp results/exit-code' EXIT
export TRANSFORMERS_OFFLINE=1 HF_HUB_OFFLINE=1
root="$PWD/../../.."
export PYTHONPATH="$root/repo:$root/deps:$root/reevaluation/quant-deps"
exec 9>../../bench.lock
flock 9
"$HOME/CookWhatDomainPilot/.venv/bin/python" -u scripts/benchmark_ingredient_lists.py \
  internvl "$root/reevaluation/internvl" reference.jsonl results/predictions.jsonl --device cuda --food-state
""")
                send(remote, work, "reference.jsonl", "images", "run.sh", extra=("scripts/benchmark_ingredient_lists.py",))
                wsl(f"rm -f {remote}/results/exit-code\n")
                schedule(task, f"{remote}/run.sh")
        watch(task, remote, ["results/job.log", "results/predictions.jsonl"], report,
              exit_file="results/exit-code", pattern="benchmark_ingredient_lists.py")
        output = work / "predictions.jsonl"
        result_hash = pull(f"{remote}/results/predictions.jsonl", output)
        inventory, _ = identities()
        proposals = {}
        for record in rows(output):
            source = inputs[record["id"]]
            if source["sha256"] != record["sha256"] or source["sha256"] in proposals:
                raise ValueError("Semantic evidence provenance mismatch")
            words = {p["name"].casefold().strip() for p in record["predictions"]
                     if isinstance(p.get("name"), str) and p.get("state") == "raw"}
            confirmed = [label for label in source["positive"] if words.intersection(
                x["name"].casefold() for x in inventory.get(label, {}).get("names", {}).get("en", []))]
            proposals[source["sha256"]] = dict(labels=confirmed, group=source["source_group_id"])
        if len(proposals) != len(inputs):
            raise ValueError("Semantic evaluation incomplete")
        write(work / "verified.json", dict(policy=POLICY, receipt_sha256=result_hash, images=proposals))
        return 0, dict(images=len(inputs), source_positive_corroborated=sum(bool(r["labels"]) for r in proposals.values()),
                       seconds=sum(row["seconds"] for row in rows(output)))
