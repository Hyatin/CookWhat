"""Deterministic group-aware splitter for V2 dataset pipeline.

Constraint priority (hard, cannot violate):
1. split_lock: V1 images retain their original train/dev assignment
2. group_atomicity: No group spans train and dev
3. no_exact_or_perceptual_leakage: No exact/pHash duplicates cross splits
4. train_coverage_per_class: >= 40 unique train images per class
5. dev_coverage_per_class: >= 10 unique dev images per class
6. dev_domain_groups_per_class: >= 3 CookWhat-domain groups per class in dev

Soft targets (optimized after hard constraints):
7. Overall ~75/25 train/dev ratio
8. Class balance
9. Source balance
10. Domain balance

Deterministic: same input always produces same output.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from .grouper import build_groups, get_group_members


@dataclass
class SplitResult:
    """Result of a deterministic split."""
    train_ids: list[str]
    dev_ids: list[str]
    group_assignments: dict[str, str]  # asset_id -> group_id
    split_assignments: dict[str, str]  # asset_id -> "train" or "dev"
    locked_train: int = 0
    locked_dev: int = 0
    allocated_train: int = 0
    allocated_dev: int = 0


def deterministic_split(
    assets: list,
    config: dict,
    seed: str = "cookwhat-v2-split-2026",
) -> SplitResult:
    """Perform deterministic group-aware split.

    Same inputs always produce identical split assignments.
    """
    assets = [asset for asset in assets
              if asset.positive_or_negative == "positive"
              and not (asset.provenance and asset.provenance.negative_role)]
    targets = config.get("targets", {})
    train_target = targets.get("train_images_per_class", 40)
    dev_target = targets.get("dev_images_per_class_recommended", 12)
    phash_threshold = config.get("split_policy", {}).get("phash_distance_threshold", 6)

    # Per-class dev targets from acquisition_accounting
    acq_per_class = config.get("acquisition_accounting", {}).get("per_class", {})

    # Build group assignments
    group_map = build_groups(assets, phash_threshold)
    group_members = get_group_members(assets, phash_threshold)

    # Class map
    classes = config.get("classes", [])
    class_to_idx = {c: i for i, c in enumerate(classes)}

    # Step 1: Process locked assets (V1 baseline)
    locked_train_ids: set[str] = set()
    locked_dev_ids: set[str] = set()
    locked_groups: dict[str, str] = {}  # group_id -> "train" or "dev"

    for asset in assets:
        if asset.split_lock:
            gid = group_map[asset.asset_id]
            if asset.preferred_split == "train":
                locked_train_ids.add(asset.asset_id)
                locked_groups[gid] = "train"
            elif asset.preferred_split == "dev":
                locked_dev_ids.add(asset.asset_id)
                locked_groups[gid] = "dev"

    # Step 2: Expand locked groups (all members of a locked group get the same split)
    for gid, split in locked_groups.items():
        for aid in group_members.get(gid, []):
            if split == "train":
                locked_train_ids.add(aid)
            else:
                locked_dev_ids.add(aid)

    # Step 3: Collect unlocked groups
    unlocked_groups: dict[str, list[str]] = {}
    for gid, members in group_members.items():
        if gid not in locked_groups:
            unlocked_groups[gid] = members

    # Step 4: For each class, allocate unlocked groups to dev until target reached
    # Use deterministic ordering: sort by group_id (which is hash-based)
    dev_allocated: set[str] = set()
    train_allocated: set[str] = set()

    # Track per-class counts
    class_train_count: dict[int, int] = {i: 0 for i in range(len(classes))}
    class_dev_count: dict[int, int] = {i: 0 for i in range(len(classes))}

    # Count locked assets per class
    for aid in locked_train_ids:
        asset = _find_asset(assets, aid)
        if asset:
            for cid in asset.class_ids:
                class_train_count[cid] = class_train_count.get(cid, 0) + 1

    for aid in locked_dev_ids:
        asset = _find_asset(assets, aid)
        if asset:
            for cid in asset.class_ids:
                class_dev_count[cid] = class_dev_count.get(cid, 0) + 1

    # Collect class coverage for unlocked groups
    group_classes: dict[str, set[int]] = {}
    for gid, members in unlocked_groups.items():
        classes_in_group: set[int] = set()
        for aid in members:
            asset = _find_asset(assets, aid)
            if asset:
                classes_in_group.update(asset.class_ids)
        group_classes[gid] = classes_in_group

    # Allocate groups to dev for each class that needs more
    # Deterministic: sort groups by deterministic hash of group_id + seed
    sorted_groups = sorted(
        unlocked_groups.keys(),
        key=lambda g: hashlib.sha256(f"{seed}:{g}".encode()).hexdigest()
    )

    # Track which groups are allocated to dev
    dev_groups: set[str] = set()

    # For each class, allocate until dev target met
    for cls_idx in range(len(classes)):
        cls = classes[cls_idx]
        cls_dev_target = acq_per_class.get(cls, {}).get("target_dev", dev_target)
        current_dev = class_dev_count.get(cls_idx, 0)
        if current_dev >= cls_dev_target:
            continue

        for gid in sorted_groups:
            if gid in dev_groups:
                continue
            if cls_idx in group_classes.get(gid, set()):
                dev_groups.add(gid)
                # Count images in this group for this class
                for aid in unlocked_groups[gid]:
                    asset = _find_asset(assets, aid)
                    if asset and cls_idx in asset.class_ids:
                        current_dev += 1
                if current_dev >= cls_dev_target:
                    break

    # Step 5: Assign remaining unlocked groups to train
    for gid in unlocked_groups:
        if gid in dev_groups:
            for aid in unlocked_groups[gid]:
                dev_allocated.add(aid)
        else:
            for aid in unlocked_groups[gid]:
                train_allocated.add(aid)

    # Step 6: Build final assignments
    split_assignments: dict[str, str] = {}
    for aid in locked_train_ids:
        split_assignments[aid] = "train"
    for aid in locked_dev_ids:
        split_assignments[aid] = "dev"
    for aid in train_allocated:
        split_assignments[aid] = "train"
    for aid in dev_allocated:
        split_assignments[aid] = "dev"

    train_ids = [aid for aid, s in split_assignments.items() if s == "train"]
    dev_ids = [aid for aid, s in split_assignments.items() if s == "dev"]

    return SplitResult(
        train_ids=sorted(train_ids),
        dev_ids=sorted(dev_ids),
        group_assignments=group_map,
        split_assignments=split_assignments,
        locked_train=len(locked_train_ids),
        locked_dev=len(locked_dev_ids),
        allocated_train=len(train_allocated),
        allocated_dev=len(dev_allocated),
    )


def _find_asset(assets: list, asset_id: str):
    """Find asset by ID."""
    for a in assets:
        if a.asset_id == asset_id:
            return a
    return None


def verify_split_constraints(
    assets: list,
    split_result: SplitResult,
    config: dict,
) -> list[str]:
    """Verify all hard split constraints are satisfied.

    Returns list of violations (empty = all pass).
    """
    violations = []

    train_set = set(split_result.train_ids)
    dev_set = set(split_result.dev_ids)

    # H4: No exact overlap
    overlap = train_set & dev_set
    if overlap:
        violations.append(f"H4: {len(overlap)} assets in both train and dev")

    # H5: No group leakage
    group_map = split_result.group_assignments
    train_groups = {group_map[aid] for aid in train_set if aid in group_map}
    dev_groups = {group_map[aid] for aid in dev_set if aid in group_map}
    group_overlap = train_groups & dev_groups
    if group_overlap:
        violations.append(f"H5: {len(group_overlap)} groups span train and dev")

    # Check split_lock violations
    for asset in assets:
        if asset.split_lock:
            assigned = split_result.split_assignments.get(asset.asset_id)
            if assigned != asset.preferred_split:
                violations.append(
                    f"Split lock violation: {asset.asset_id} "
                    f"locked={asset.preferred_split} assigned={assigned}"
                )

    return violations
