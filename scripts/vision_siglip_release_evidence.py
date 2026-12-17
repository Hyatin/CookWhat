"""Audit fitted classes against the independent Beta release evidence."""
from collections import Counter, defaultdict
import json
import re
from pathlib import Path
import unicodedata

INVENTORY = Path("data/staging/vision-reevaluation/capability-inventory.jsonl")


def delivery_focus():
    path = Path("data/staging/vision-300-agile/delivery-focus.json")
    return json.loads(path.read_text()) if path.exists() else {"priority": [], "parallel_evidence": []}


EVERYDAY_FAMILIES = {"vegetable", "fruit", "protein", "seafood", "dairy", "grain",
                     "staple", "fungi_legume_nut", "legume", "bean", "soy", "aromatic"}


def everyday_priority(target):
    return (target.get("family") not in EVERYDAY_FAMILIES,
            -target.get("active_recipe_uses", 0), target.get("ingredient_id", ""))


def identities():
    items = {row["ingredient_id"]: row for row in map(json.loads, INVENTORY.read_text().splitlines())}
    aliases = defaultdict(set)
    by_id = defaultdict(set)
    for key, row in items.items():
        for locale, names in row["names"].items():
            for value in names:
                name = unicodedata.normalize("NFKC", value["name"]).casefold().strip()
                aliases[locale, name].add(key)
                by_id[key].add((locale, name))
    return items, {key: sorted(set().union(*(aliases[name] for name in names)) - {key})
                   for key, names in by_id.items()}


def group_rate(groups):
    rates = [sum(rows) / len(rows) for rows in groups.values()]
    return {"rate": sum(rates) / len(rates) if rates else None, "groups": len(rates),
            "samples": sum(map(len, groups.values()))}


def beta_rate_blockers(metrics, *, experimental=False):
    """Use source-balanced per-class rates, with explicit support requirements."""
    recall = metrics["recall"]
    fpr = metrics["negative_rate"]
    precision = metrics["verified_precision"]
    hard = metrics["explicit_negative_rate"]
    minimum_positive, minimum_negative = (2, 8) if experimental else (3, 12)
    minimum_recall, maximum_fpr, minimum_precision = (.30, .26, .64) if experimental else (.40, .15, .80)
    reasons = []
    if recall["groups"] < minimum_positive:
        reasons.append("insufficient_independent_positive")
    elif recall["rate"] < minimum_recall:
        reasons.append("low_recall")
    if fpr["groups"] < minimum_negative:
        reasons.append("insufficient_verified_negative")
    elif fpr["rate"] > maximum_fpr:
        reasons.append("excess_false_accept")
    if precision["rate"] is not None and precision["rate"] < minimum_precision:
        reasons.append("low_verified_precision")
    if hard["groups"] >= 6 and hard["rate"] > (.40 if experimental else .28):
        reasons.append("excess_hard_negative_accept")
    return reasons


def release_evidence(label, outcome, scenes, item, aliases, *, corrections=None, assets=None):
    rows = outcome["rows"]
    corrections = corrections or {}
    adjusted = {}
    stats = Counter(outcome["by_method"]["corroborated"].get(label, {}))
    for key, row in rows.items():
        review = corrections.get(key, {}).get(label)
        if review and review["decision"] == "ingredient_absent" and label in row["positive"]:
            fired = label in row["corroborated"]
            stats.update(positive=-1, hit=-int(fired), verified_absent=1, false_accept=int(fired))
            row = dict(row, positive=[k for k in row["positive"] if k != label],
                       known_absent=[*row["known_absent"], label])
        adjusted[key] = row
    hits = [key for key, row in adjusted.items() if key in scenes
            and label in row["positive"] and label in row["corroborated"]
            and ("verified_labels" not in scenes[key] or label in scenes[key]["verified_labels"])]
    exact_groups = len({scenes[key]["group"] for key in hits})
    positive, hit, absent, false = (stats.get(k, 0) for k in ("positive", "hit", "verified_absent", "false_accept"))
    nonfood = stats.get("nonfood_false_accept", 0)
    confusers = Counter(other for row in adjusted.values()
                        if label in row["corroborated"] and label not in row["positive"]
                        and (row["complete"] or label in row["known_absent"])
                        for other in row["positive"])
    explicit_negatives = sum(label in row["known_absent"] for row in adjusted.values())
    metrics = {}
    if assets is not None:
        samples = {key: defaultdict(list) for key in
                   ("recall", "negative_rate", "explicit_negative_rate", "verified_precision")}
        for key, row in adjusted.items():
            asset = assets.get(key, {})
            group = asset.get("source_group_id") or asset.get("group") or key
            fired = label in row["corroborated"]
            is_positive = label in row["positive"]
            is_explicit_negative = label in row["known_absent"]
            if is_positive:
                samples["recall"][group].append(fired)
            elif row["complete"] or is_explicit_negative:
                samples["negative_rate"][group].append(fired)
                if is_explicit_negative:
                    samples["explicit_negative_rate"][group].append(fired)
            else:
                continue
            if fired:
                samples["verified_precision"][group].append(is_positive)
        metrics = {key: group_rate(grouped) for key, grouped in samples.items()}
    else:
        def aggregate(success, total):
            return {"rate": success / total if total else None, "groups": total, "samples": total}

        metrics = {"recall": aggregate(hit, positive), "negative_rate": aggregate(false, absent),
                   "verified_precision": aggregate(hit, hit + false),
                   "explicit_negative_rate": aggregate(0, 0)}
    blockers = beta_rate_blockers(metrics)
    if (positive < 3 or hit < 3 or exact_groups < 2) and "insufficient_independent_positive" not in blockers:
        blockers.append("insufficient_independent_positive")
    if nonfood:
        blockers.append("nonfood_false_accept")
    if aliases or not item or (item.get("visual_equivalence_group") and exact_groups == 0):
        blockers.append("identity_ambiguity")
    return dict(blockers=blockers, rates=metrics, legacy_absolute_false_accept_block=false > 5,
                legacy_absolute_only_rate_block=(false > 5 and absent >= 12 and hit >= 3 and
                                                 positive >= 3 and hit / positive >= .4 and
                                                 false / absent <= .15 and hit / (hit + false) >= .8),
                exact_scene_groups=exact_groups, independent_positive=positive,
                known_positive_hits=hit, verified_negative=absent, explicit_negative=explicit_negatives, known_false_accepts=false,
                nonfood_false_accepts=nonfood, unknown_returns=stats.get("unknown_return", 0),
                parent_id=item.get("parent_id"), alias_conflicts=aliases, confusion_group=item.get("confusion_group"),
                observed_confusers=dict(confusers.most_common(5))), hits


def licensed_caption_supports_ingredient(asset, item):
    """Treat explicit food-market captions as weak corroboration for the opt-in tier."""
    title = unicodedata.normalize("NFKC", asset.get("title") or "").casefold()
    phrases = {"raw", "fresh", "produce", "grocery", "market", "harvest", "butcher", "fishmonger"}
    exclusions = {"live", "ornamental", "aquarium", "halloween", "decoration", "recipe",
                  "restaurant", "cooked", "fried", "grilled", "illustration", "lunch", "dinner"}
    tokens = set(re.findall(r"\b\w+\b", title))
    if not tokens & phrases or tokens & exclusions:
        return False
    return any(re.search(rf"(?<!\w){re.escape(alias)}(?:s)?(?!\w)", title)
               for entry in item.get("names", {}).get("en", [])
               if len(alias := entry["name"].casefold().strip()) >= 3)


def experimental_blockers(label, audit, item, targets):
    """Admit only useful, bounded experimental identities with independent evidence."""
    reasons = []
    hits = audit["known_positive_hits"]
    absent = audit["verified_negative"]
    false = audit["known_false_accepts"]
    positive = audit["independent_positive"]
    if "rates" in audit:
        reasons.extend(beta_rate_blockers(audit["rates"], experimental=True))
        if hits < 2 or positive < 3 or audit.get("independent_hit_groups", 0) < 2:
            if "insufficient_independent_positive" not in reasons:
                reasons.append("insufficient_independent_positive")
    else:
        if hits < 2 or positive < 3 or hits / positive < .30 or audit.get("independent_hit_groups", 0) < 2:
            reasons.append("experimental_positive_support")
        if absent < 8 or false / absent > .26 or not hits or hits / (hits + false) < .64:
            reasons.append("experimental_false_accept")
    if audit["nonfood_false_accepts"]:
        reasons.append("experimental_nonfood_false_accept")
    target = targets.get(label, {})
    if (audit["alias_conflicts"] or not item
            or (item.get("visual_equivalence_group") and not audit["exact_scene_groups"])
            or target.get("evidence_requirement") == "ocr_or_gtin_corroboration_required"):
        reasons.append("experimental_identity")
    # Image-level names for live animals, cooked dishes or hidden ingredients are weak
    # product evidence. Require an audited food scene for ambiguous ontology entries.
    fungi = label == "mushroom" or item.get("parent_id") == "mushroom" or target.get("fungal_identity", False)
    needs_food_state = item.get("mode") != "direct_visual_candidate" or fungi
    if (not audit["exact_scene_groups"] and needs_food_state and
            (fungi or audit.get("independent_food_context_groups",
                                audit.get("independent_raw_corroboration_groups", 0)) < 2)):
        reasons.append("experimental_food_state")
    return reasons


def acquisition_priorities(matrix):
    positive, negative = {}, {}
    for label, banks in matrix.items():
        if not banks or all("identity_ambiguity" in row.get("blockers", []) for row in banks):
            continue
        evidence = min(banks, key=lambda row: (len(row.get("experimental_blockers", row["blockers"])),
                                                -row["known_positive_hits"]))
        if "assessment_pending" in evidence["blockers"]:
            continue
        blockers = set(evidence.get("experimental_blockers", evidence["blockers"]))
        if not blockers:
            continue
        if blockers & {"experimental_identity", "identity_ambiguity"}:
            continue
        weight = 3 if evidence["known_positive_hits"] >= 3 else 1
        if blockers & {"insufficient_independent_positive", "low_recall", "experimental_food_state",
                       "experimental_positive_support"} or (
                "low_verified_precision" in blockers and evidence.get("independent_positive", 0) < 12):
            positive[label] = weight
        if blockers & {"insufficient_verified_negative", "excess_false_accept", "low_verified_precision",
                       "excess_hard_negative_accept", "experimental_nonfood_false_accept",
                       "experimental_false_accept", "nonfood_false_accept"}:
            negative[label] = dict(priority=weight, confusers=list(evidence["observed_confusers"]))
    return positive, negative
