"""Summarize complete matrix shards and export traceable gap triage."""
import argparse
from collections import Counter, defaultdict
from contextlib import ExitStack
import json
from pathlib import Path


def summarize(args):
    manifest = json.loads((args.directory / f"matrix-{args.parts}.json").read_text())
    signature = manifest["input_signature"][:12]
    shards = sorted(args.directory.glob(f"{signature}-*-of-{args.parts}.jsonl"))
    if len(shards) != args.parts:
        raise ValueError("Missing shards")
    counts = defaultdict(Counter)
    cases = set()
    dish_types = Counter()
    with ExitStack() as stack:
        bad = stack.enter_context((args.directory / "low-coverage.jsonl").open("w"))
        none = stack.enter_context((args.directory / "no-results.jsonl").open("w"))
        for shard in shards:
            with shard.open() as stream:
                for line in stream:
                    row = json.loads(line)
                    if row["case"] in cases:
                        raise ValueError(f"Duplicate case {row['case']}")
                    cases.add(row["case"])
                    kind, outcome = row["kind"], row["observation"]
                    counts[kind][outcome] += 1
                    if outcome != "multi_input_top10":
                        bad.write(line)
                    if outcome == "no_results":
                        none.write(line)
                    for group, cards in row["top10"].items():
                        dish_types[group] += len(cards)
    if {kind: sum(v.values()) for kind, v in counts.items()} != manifest["counts"]:
        raise ValueError("Matrix incomplete")
    report = {"input_signature": manifest["input_signature"], "cases": len(cases),
              "foods": sum(map(len, manifest["pantries"].values())),
              "by_kind": counts, "shown_cards": dish_types,
              "interpretation": "Literal stored recipe use is a triage signal, not proof of a genuine content gap."}
    (args.directory / "matrix-summary.json").write_text(json.dumps(report, indent=2) + "\n")
    print(report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--parts", type=int, default=4)
    summarize(parser.parse_args())
