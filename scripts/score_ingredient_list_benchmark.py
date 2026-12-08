"""Score exact canonical ingredient lists with explicit unresolved-label accounting."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
from statistics import median
import unicodedata


def norm(name):
    return " ".join(re.sub(r"[^\w]+", " ", unicodedata.normalize("NFKC", name).casefold()).split())


def score(roster, aliases, predictions, parents=None):
    lookup = defaultdict(set)
    for key, names in aliases.items():
        for name in [key, *names]:
            lookup[norm(name)].add(key)
    approved_equivalents = {"chicken eggs": "egg", "chicken egg": "egg", "eggs": "egg",
                            "raw beef": "beef", "spring onion": "scallion", "spring onions": "scallion",
                            "garlic cloves": "garlic", "bell peppers": "bell_pepper",
                            "sweet peppers": "bell_pepper", "green onions": "scallion", "cucumber": "黄瓜"}
    for name, key in approved_equivalents.items():
        if key in aliases:
            lookup[name] = {key}

    report = []
    counts = Counter()
    seen = set()
    for row in predictions:
        key = row["id"]
        expected = roster[key]
        if key in seen or expected["sha256"] != row["sha256"]:
            raise ValueError(f"{key}: repeated result or image hash mismatch")
        seen.add(key)
        prediction = set()
        unresolved, unknowns = set(), set()
        state = {}
        structured = row["predictions"]
        if not structured and row.get("raw"):
            try:
                raw = row["raw"]
                parsed = json.loads(raw[raw.index("["):raw.rindex("]")+1])
                if isinstance(parsed, list) and all(isinstance(item, str) for item in parsed):
                    structured = [{"name": item} for item in parsed]
                    counts["name_only_format_recovered"] += bool(parsed)
            except ValueError:
                counts["format_error"] += 1
        for item in structured:
            name = item.get("id") or item.get("name")
            if not isinstance(name, str) or not name.strip():
                continue
            if norm(name) in {"unknown", "uncertain", "unidentified"}:
                unknowns.add(name)
                continue
            if item.get("id") in aliases:
                result = item["id"]
            else:
                ids = lookup[norm(name)]
                if not ids and norm(name).endswith("s"):
                    ids = lookup[norm(name)[:-1]]
                if len(ids) != 1:
                    unresolved.add(norm(name))
                    continue
                result = next(iter(ids))
            prediction.add(result)
            if isinstance(item.get("state"), str):
                state.setdefault(result, set()).add(item["state"].casefold())
        truth = set(expected["truth"])
        if parents:
            for ingredient in sorted(prediction - truth):
                parent = ingredient
                seen_parents = {parent}
                while (parent := parents.get(parent)) and parent not in seen_parents:
                    if parent in truth:
                        prediction.remove(ingredient)
                        prediction.add(parent)
                        counts["generic_truth_specific_prediction"] += 1
                        break
                    seen_parents.add(parent)
        matches, extras, missing = truth & prediction, prediction - truth, truth - prediction
        fp = len(extras) + len(unresolved)
        full = not (fp or missing)
        if row.get("raw") and not structured:
            try:
                full = full and json.loads(row["raw"][row["raw"].index("["):row["raw"].rindex("]")+1]) == []
            except ValueError:
                full = False
        counts.update(tp=len(matches), fp=fp, fn=len(missing), exact=full,
                      multi=len(truth) > 1, multi_exact=len(truth) > 1 and full,
                      negatives=not truth, negatives_correct=not truth and full)
        if expected.get("state_scope"):
            for ingredient in matches:
                if ingredient in state:
                    counts.update(state_scored=1, state_correct=state[ingredient] == {expected["state_scope"]})
        report.append({"id": key, "truth": sorted(truth), "mapped": sorted(prediction), "missing": sorted(missing),
                       "extra": sorted(extras), "unresolved": sorted(unresolved), "unknown": sorted(unknowns),
                       "seconds": row["seconds"], "exact": full})
    if not report:
        raise ValueError("No predictions")
    ratio = lambda n, d: n / d if d else None
    latencies = sorted(item["seconds"] for item in report)
    classes = defaultdict(Counter)
    for row in report:
        expected = set(row["truth"])
        mapped = set(row["mapped"])
        for key in expected | mapped:
            classes[key].update(tp=key in expected & mapped, fp=key in mapped - expected,
                                fn=key in expected - mapped)

    return {
        "scored_images":len(report),"roster_size":len(roster),"counts":counts,
        "precision":ratio(counts["tp"], counts["tp"] + counts["fp"]),
        "recall":ratio(counts["tp"], counts["tp"] + counts["fn"]),
        "f1":ratio(2*counts["tp"], 2*counts["tp"]+counts["fp"]+counts["fn"]),
        "exact":ratio(counts["exact"],len(report)),
        "multi_exact":ratio(counts["multi_exact"],counts["multi"]),
        "negative_rejection":ratio(counts["negatives_correct"],counts["negatives"]),
        "state_accuracy_on_matched_and_scored":ratio(counts["state_correct"],counts["state_scored"]),
        "seconds_p50":median(latencies),"seconds_p95":latencies[(len(latencies)*95+99)//100-1],
        "max_rss_mib":max(row["peak_rss_mib"] for row in predictions),
        "max_cuda_reserved_mib":max((row["cuda_peak_reserved_mib"] or 0) for row in predictions),
        "classes_in_truth":len({k for row in report for k in row["truth"]}),
        "classes_hit":len({k for row in report for k in (set(row["truth"]) & set(row["mapped"]))}),
        "per_class":dict(sorted(classes.items())),
        "per_image":report,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("roster", "aliases", "predictions"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--parents", type=Path, help="Secondary score allowing catalog subtypes for broad truth")
    args = parser.parse_args()
    with args.roster.open() as stream:
        roster = {row["id"]:row for row in map(json.loads,stream)}
    with args.predictions.open() as stream:
        predictions = list(map(json.loads,stream))
    print(json.dumps(score(roster,json.loads(args.aliases.read_text()),predictions,
                           json.loads(args.parents.read_text()) if args.parents else None),ensure_ascii=False,indent=2))
