"""Freeze bounded, disjoint long-tail waves for the autonomous supervisor."""
from collections import Counter
import itertools
import json
from pathlib import Path
import sys

from scripts.stage_vision100_deficit_teachers import stage

wave, targets = map(Path, sys.argv[1:])
root = wave.parent
sources = [root/name for name in ("oi-presence-alias","oi-presence-tail","oi-presence-next","oi-presence","grocery-beta","deficits-supervised","deficits-beta-expanded","deficits-v1","commons-v2")
           if (root/name/"assets.jsonl").exists()]
excluded = [p for p in root.glob("teacher-wave-*/reference.jsonl") if p.parent != wave]
excluded += list(root.glob("teacher-wave-*/rejected-decode.jsonl"))
excluded += list(Path("data/staging/vision-reevaluation").glob("*roster.jsonl"))
excluded.append(Path("data/staging/vision-reevaluation/supplement.jsonl"))
candidates = list(itertools.islice(stage(sources, excluded, targets, wave, 12, 4, True), 450))
if not candidates:
    print("No further eligible source candidates", file=sys.stderr)
    raise SystemExit(4)
(wave/"dino-classes.json").write_text(json.dumps(sorted({name for row in candidates for name in row["localization_prompts"]})))
temp = wave/"reference.part"
temp.write_text("".join(json.dumps(row,ensure_ascii=False)+"\n" for row in candidates))
temp.replace(wave/"reference.jsonl")
print(json.dumps({"images":len(candidates),"classes":Counter(r["source_hint"] for r in candidates)}))
