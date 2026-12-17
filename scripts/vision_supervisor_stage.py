"""Freeze bounded, disjoint long-tail waves for the autonomous supervisor."""
from collections import Counter
import itertools
import json
from pathlib import Path
import sys

from scripts.build_vision300_beta_fixture import perceptual
from scripts.stage_vision100_deficit_teachers import stage
from scripts.vision_supervisor_jobs import TEACHER_SOURCES
from scripts.vision_siglip_expansion import digest

wave, targets = map(Path, sys.argv[1:])
root = wave.parent
sources = [root/name for name in TEACHER_SOURCES
           if (root/name/"assets.jsonl").exists()]
number = int(wave.name.rsplit("-", 1)[-1])
if number >= 1000:
    from scripts.vision_siglip_cycle import teacher_sources
    sources = teacher_sources(root, number - 1000)
excluded = [p for p in root.glob("teacher-wave-*/reference.jsonl") if p.parent != wave]
excluded += list(root.glob("teacher-wave-*/rejected-decode.jsonl"))
excluded += list(Path("data/staging/vision-reevaluation").glob("*roster.jsonl"))
excluded.append(Path("data/staging/vision-reevaluation/supplement.jsonl"))
validation = []
root_agile = Path("data/staging/vision-300-agile")
for name in ("openimages-validation", "extended-holdout", "grocery-holdout",
             "grocery-holdout-plus", "followup-holdout", *sorted(root_agile.glob("cycle-*/holdout"))):
    assets = root_agile / name / "assets.json" if isinstance(name, str) else name / "assets.json"
    if assets.exists():
        validation.extend(r for r in json.loads(assets.read_text()) if r["status"] == "validation_only")
for name in ("assortment-healthy-food-fridge(1).jpg", "arrangement-different-foods-organized-fridge.webp"):
    original = Path(name)
    if original.is_file():
        validation.append(dict(sha256=digest(original), phash=perceptual(original)[0],
                               source_group_id=None))
eligible = None
known_boxed = set()
if number >= 1000:
    plan = root_agile / f"cycle-{number - 1000:03d}/plan.json"
    eligible = set(json.loads(plan.read_text())["train_targets"]) if plan.exists() else None
    archived = root_agile / "refreshed-source/manifest.json"
    if archived.exists():
        known_boxed = {row["sha256"] for row in json.loads(archived.read_text()) if row.get("boxes")}
per_class, total = (28, 2400) if number >= 1000 else (12, 450)
candidates = list(itertools.islice(stage(sources, excluded, targets, wave, per_class, 4, True,
                                         validation=validation, eligible_labels=eligible, known_boxed=known_boxed), total))
if not candidates:
    print("No further eligible source candidates", file=sys.stderr)
    raise SystemExit(4)
(wave/"dino-classes.json").write_text(json.dumps(sorted({name for row in candidates for name in row["localization_prompts"]})))
temp = wave/"reference.part"
temp.write_text("".join(json.dumps(row,ensure_ascii=False)+"\n" for row in candidates))
temp.replace(wave/"reference.jsonl")
print(json.dumps({"images":len(candidates),"classes":Counter(r["source_hint"] for r in candidates)}))
