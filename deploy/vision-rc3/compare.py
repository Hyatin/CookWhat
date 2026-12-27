"""Summarize paired inference logs using the frozen manifest labels."""

import json
import math
import statistics
import sys
from pathlib import Path


def load(path):
    rows = [json.loads(line) for line in Path(path).read_text().splitlines()]
    result = {row[0]: row[1:] for row in rows}
    if not result or len(result) != len(rows):
        raise SystemExit("Empty or duplicate inputs")
    return result


def summarize(rows):
    tp = fp = fn = exact = negative = negative_fp = 0
    seconds, memory = [], []
    labels = set()
    for truth, output, duration, rss in rows:
        wanted = set(truth)
        labels.update(wanted)
        actual = {item["id"] for item in output["candidates"]}
        tp += len(wanted & actual)
        fp += len(actual - wanted)
        fn += len(wanted - actual)
        exact += wanted == actual
        negative += not wanted
        negative_fp += not wanted and bool(actual)
        seconds.append(duration)
        memory.append(rss)
    return dict(
        samples=len(seconds),
        labeled_classes=len(labels),
        exact=exact,
        tp=tp,
        fp=fp,
        fn=fn,
        precision=tp / max(tp + fp, 1),
        recall=tp / max(tp + fn, 1),
        negative=negative,
        negative_fp=negative_fp,
        p50_s=statistics.median(seconds),
        p95_s=sorted(seconds)[math.ceil(0.95 * len(seconds)) - 1],
        peak_rss_kib=max(memory),
    )


old, new = map(load, sys.argv[1:])
if old.keys() != new.keys() or any(old[key][0] != new[key][0] for key in old):
    raise SystemExit("Input or label mismatch")
print(
    json.dumps(
        dict(
            baseline=summarize(old.values()),
            candidate=summarize(new.values()),
            exact_candidate_output=sum(old[k][1] == new[k][1] for k in old),
        ),
        indent=2,
    )
)
