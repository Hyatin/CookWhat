"""Read existing editorial minutes without turning estimates into measured times."""
import re

ESTIMATE = re.compile(r"\bEstimated time (\d+)\s*[–-]\s*(\d+) minutes\b")


def total_time(variant, editorial_tip=None):
    if variant.prep_minutes is not None and variant.cook_minutes is not None:
        return variant.prep_minutes + variant.cook_minutes, None
    match = ESTIMATE.search(editorial_tip or "")
    if match:
        lo, hi = map(int, match.groups())
        if 0 < lo <= hi:
            return hi, (lo, hi)
    return None, None
