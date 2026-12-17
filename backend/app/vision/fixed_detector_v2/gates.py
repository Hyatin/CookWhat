"""Quality gate engine for V2 dataset pipeline.

Implements H1-H14 hard gates and S1-S6 soft gates.
All evaluable gates actually execute — no SKIP for data that exists.

Frozen contract (M2.5F.2):
  H1  train_class_image_count        BLOCK
  H2  dev_class_image_count           BLOCK
  H3  dev_cookwhat_domain_groups      BLOCK
  H4  exact_train_dev_overlap         BLOCK
  H5  group_leakage                   BLOCK
  H6  perceptual_cross_split_leakage  BLOCK
  H7  coco_bbox_valid                 BLOCK
  H8  image_referential_integrity     BLOCK
  H9  canonical_class_contract        BLOCK
  H10 annotation_role_integrity       BLOCK
  H11 provenance_complete             BLOCK
  H12 license_policy_recorded         BLOCK
  H13 positive_dataset_coverage_integrity BLOCK
  H14 v1_baseline_untouched           BLOCK

  S1  class_balance                   WARNING
  S2  object_size_distribution        WARNING
  S3  cookwhat_domain_coverage        WARNING
  S4  hard_negative_coverage          WARNING
  S5  source_diversity                WARNING
  S6  within_split_near_duplicates    WARNING
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Optional

from .grouper import build_groups, get_group_members
from .hashing import hamming_distance


@dataclass
class GateResult:
    """Result of a single gate check."""
    id: str
    name: str
    status: str  # "PASS", "FAIL", "WARNING"
    severity: str  # "BLOCK" or "WARNING"
    failed_classes: Optional[list[str]] = None
    observed: Optional[str] = None
    required: Optional[str] = None
    details: Optional[str] = None


@dataclass
class QualityReport:
    """Complete quality report.

    Two gate levels:
      release_pass: H1–H14 ALL PASS (V2_DATASET_RELEASE_GATE)
      experimental_pass: H1, H2, H4–H14 PASS; H3 may FAIL (V2_EXPERIMENTAL_TRAIN_GATE)
      hard_pass: alias for release_pass (backward compat)
    """
    hard_pass: bool
    soft_warnings: list[str]
    gates: list[GateResult]
    per_class_stats: dict = field(default_factory=dict)
    experimental_pass: bool = False
    release_pass: bool = False
    real_domain_validation_pending: bool = True


def _get_per_class_targets(config: dict) -> dict[str, dict[str, int]]:
    """Extract per-class train/dev targets from config."""
    acq = config.get("acquisition_accounting", {}).get("per_class", {})
    classes = config.get("classes", [])
    targets = {}
    for cls in classes:
        cls_targets = acq.get(cls, {})
        targets[cls] = {
            "train": cls_targets.get("target_train", 40),
            "dev": cls_targets.get("target_dev", 12),
        }
    return targets


def run_all_gates(
    assets: list,
    split_train: list[str],
    split_dev: list[str],
    config: dict,
    v1_dir: Optional[Path] = None,
    group_map: Optional[dict[str, str]] = None,
) -> QualityReport:
    """Run all H1-H14 and S1-S6 gates.

    All evaluable gates actually execute. No SKIP for data that exists.
    """
    classes = config.get("classes", [])
    class_to_idx = {c: i for i, c in enumerate(classes)}
    targets = config.get("targets", {})
    phash_threshold = config.get("split_policy", {}).get("phash_distance_threshold", 6)
    per_class_targets = _get_per_class_targets(config)

    # Build asset index
    asset_by_id = {a.asset_id: a for a in assets}

    # Build group map if not provided
    if group_map is None:
        group_map = build_groups(assets, phash_threshold)

    # Compute per-class stats
    train_set = set(split_train)
    dev_set = set(split_dev)

    # Per-class unique images
    class_train_images: dict[int, set[str]] = {i: set() for i in range(len(classes))}
    class_dev_images: dict[int, set[str]] = {i: set() for i in range(len(classes))}

    for aid in split_train:
        asset = asset_by_id.get(aid)
        if asset:
            for cid in asset.class_ids:
                class_train_images[cid].add(aid)

    for aid in split_dev:
        asset = asset_by_id.get(aid)
        if asset:
            for cid in asset.class_ids:
                class_dev_images[cid].add(aid)

    # Per-class CookWhat-domain groups in dev (H3: only CookWhat-domain)
    class_dev_domain_groups: dict[int, set[str]] = {i: set() for i in range(len(classes))}
    for aid in split_dev:
        asset = asset_by_id.get(aid)
        if asset and asset.provenance:
            if asset.provenance.domain == "cookwhat":
                dgid = asset.provenance.domain_group_id
                if dgid:
                    for cid in asset.class_ids:
                        class_dev_domain_groups[cid].add(dgid)

    # Per-class provenance stats
    class_train_positive: dict[int, int] = {i: 0 for i in range(len(classes))}
    class_train_annotated: dict[int, int] = {i: 0 for i in range(len(classes))}
    class_dev_positive: dict[int, int] = {i: 0 for i in range(len(classes))}
    class_dev_annotated: dict[int, int] = {i: 0 for i in range(len(classes))}

    for aid in split_train:
        asset = asset_by_id.get(aid)
        if asset and asset.positive_or_negative == "positive":
            for cid in asset.class_ids:
                class_train_positive[cid] += 1
                if asset.annotation_count > 0:
                    class_train_annotated[cid] += 1

    for aid in split_dev:
        asset = asset_by_id.get(aid)
        if asset and asset.positive_or_negative == "positive":
            for cid in asset.class_ids:
                class_dev_positive[cid] += 1
                if asset.annotation_count > 0:
                    class_dev_annotated[cid] += 1

    gates = []

    # ---- H1: train_class_image_count ----
    h1_failed = []
    for i, cls in enumerate(classes):
        count = len(class_train_images[i])
        target = per_class_targets.get(cls, {}).get("train", 40)
        if count < target:
            h1_failed.append(cls)
    gates.append(GateResult(
        id="H1", name="train_class_image_count",
        status="PASS" if not h1_failed else "FAIL",
        severity="BLOCK",
        failed_classes=h1_failed if h1_failed else None,
        observed=str({classes[i]: len(class_train_images[i]) for i in range(len(classes))}),
        required=str({cls: per_class_targets.get(cls, {}).get("train", 40) for cls in classes}),
        details="; ".join(f"{cls}: {len(class_train_images[class_to_idx[cls]])}/{per_class_targets.get(cls, {}).get('train', 40)}"
                          for cls in h1_failed) if h1_failed else None,
    ))

    # ---- H2: dev_class_image_count ----
    h2_failed = []
    for i, cls in enumerate(classes):
        count = len(class_dev_images[i])
        target = per_class_targets.get(cls, {}).get("dev", 12)
        if count < target:
            h2_failed.append(cls)
    gates.append(GateResult(
        id="H2", name="dev_class_image_count",
        status="PASS" if not h2_failed else "FAIL",
        severity="BLOCK",
        failed_classes=h2_failed if h2_failed else None,
        observed=str({classes[i]: len(class_dev_images[i]) for i in range(len(classes))}),
        required=str({cls: per_class_targets.get(cls, {}).get("dev", 12) for cls in classes}),
        details="; ".join(f"{cls}: {len(class_dev_images[class_to_idx[cls]])}/{per_class_targets.get(cls, {}).get('dev', 12)}"
                          for cls in h2_failed) if h2_failed else None,
    ))

    # ---- H3: dev_cookwhat_domain_groups ----
    # FAIL when 0 CookWhat-domain groups — zero groups is the REASON for failure, not a pass condition.
    h3_failed = []
    h3_observed = {}
    for i, cls in enumerate(classes):
        count = len(class_dev_domain_groups[i])
        h3_observed[cls] = count
        if count < 3:
            h3_failed.append(cls)
    gates.append(GateResult(
        id="H3", name="dev_cookwhat_domain_groups",
        status="PASS" if not h3_failed else "FAIL",
        severity="BLOCK",
        failed_classes=h3_failed if h3_failed else None,
        observed=str(h3_observed),
        required=">= 3 CookWhat-domain groups per class",
        details="; ".join(f"{cls}: {h3_observed[cls]}/3" for cls in h3_failed) if h3_failed else None,
    ))

    # ---- H4: exact_train_dev_overlap ----
    overlap = train_set & dev_set
    gates.append(GateResult(
        id="H4", name="exact_train_dev_overlap",
        status="PASS" if len(overlap) == 0 else "FAIL",
        severity="BLOCK",
        observed=str(len(overlap)),
        required="0",
        details=str(list(overlap)[:5]) if overlap else None,
    ))

    # ---- H5: group_leakage ----
    train_groups = {group_map[aid] for aid in train_set if aid in group_map}
    dev_groups_set = {group_map[aid] for aid in dev_set if aid in group_map}
    group_overlap = train_groups & dev_groups_set
    gates.append(GateResult(
        id="H5", name="group_leakage",
        status="PASS" if len(group_overlap) == 0 else "FAIL",
        severity="BLOCK",
        observed=str(len(group_overlap)),
        required="0",
        details=str(list(group_overlap)[:5]) if group_overlap else None,
    ))

    # ---- H6: perceptual_cross_split_leakage ----
    phash_cross_leaks = 0
    train_phashes = []
    dev_phashes = []
    for aid in train_set:
        asset = asset_by_id.get(aid)
        if asset and asset.provenance and asset.provenance.perceptual_hash:
            train_phashes.append((aid, asset.provenance.perceptual_hash))
    for aid in dev_set:
        asset = asset_by_id.get(aid)
        if asset and asset.provenance and asset.provenance.perceptual_hash:
            dev_phashes.append((aid, asset.provenance.perceptual_hash))

    for t_aid, t_hash in train_phashes:
        for d_aid, d_hash in dev_phashes:
            if hamming_distance(t_hash, d_hash) <= phash_threshold:
                phash_cross_leaks += 1

    gates.append(GateResult(
        id="H6", name="perceptual_cross_split_leakage",
        status="PASS" if phash_cross_leaks == 0 else "FAIL",
        severity="BLOCK",
        observed=str(phash_cross_leaks),
        required="0",
        details=f"pHash threshold={phash_threshold}, train_phashes={len(train_phashes)}, dev_phashes={len(dev_phashes)}",
    ))

    # ---- H7: coco_bbox_valid ----
    invalid_bboxes = 0
    bbox_details = []
    for asset in assets:
        for ann in asset.annotations:
            x, y, w, h = ann.bbox
            if x < 0 or y < 0 or w <= 0 or h <= 0:
                invalid_bboxes += 1
                bbox_details.append(f"{asset.asset_id}: invalid {ann.bbox}")
            if asset.width > 0 and asset.height > 0:
                if x + w > asset.width + 1 or y + h > asset.height + 1:
                    invalid_bboxes += 1
                    bbox_details.append(f"{asset.asset_id}: exceeds bounds {ann.bbox} vs {asset.width}x{asset.height}")

    gates.append(GateResult(
        id="H7", name="coco_bbox_valid",
        status="PASS" if invalid_bboxes == 0 else "FAIL",
        severity="BLOCK",
        observed=str(invalid_bboxes),
        required="0",
        details="; ".join(bbox_details[:5]) if bbox_details else f"Validated {sum(a.annotation_count for a in assets)} bboxes",
    ))

    # ---- H8: image_referential_integrity ----
    missing_images = []
    for aid in train_set | dev_set:
        asset = asset_by_id.get(aid)
        if asset and asset.candidate_path:
            if not Path(asset.candidate_path).exists():
                missing_images.append(aid)
    gates.append(GateResult(
        id="H8", name="image_referential_integrity",
        status="PASS" if len(missing_images) == 0 else "FAIL",
        severity="BLOCK",
        observed=str(len(missing_images)),
        required="0",
        details=str(missing_images[:5]) if missing_images else None,
    ))

    # ---- H9: canonical_class_contract ----
    invalid_class_ids = 0
    class_id_details = []
    for asset in assets:
        for ann in asset.annotations:
            if ann.category_id < 0 or ann.category_id >= len(classes):
                invalid_class_ids += 1
                class_id_details.append(f"{asset.asset_id}: category_id={ann.category_id}")
    canonical_map = config.get("canonical_class_map", {})
    class_order_valid = True
    for k, v in canonical_map.items():
        expected_idx = int(k)
        if expected_idx < 0 or expected_idx >= len(classes):
            class_order_valid = False
        elif classes[expected_idx] != v:
            class_order_valid = False
    h9_pass = invalid_class_ids == 0 and class_order_valid
    gates.append(GateResult(
        id="H9", name="canonical_class_contract",
        status="PASS" if h9_pass else "FAIL",
        severity="BLOCK",
        observed=f"invalid_ids={invalid_class_ids}, order_valid={class_order_valid}",
        required=f"all in [0, {len(classes)-1}] and canonical order",
        details="; ".join(class_id_details[:5]) if class_id_details else f"Validated {sum(a.annotation_count for a in assets)} annotations",
    ))

    # ---- H10: annotation_role_integrity ----
    # Verify positive/negative role semantics.
    # calibration_only and evaluation_negative must NOT appear as detector positives.
    # train_negative must remain disabled until explicitly verified.
    role_violations = []
    for asset in assets:
        if asset.provenance and asset.provenance.negative_role:
            nr = asset.provenance.negative_role
            if nr in ("calibration_only", "evaluation_negative"):
                if asset.positive_or_negative == "positive":
                    role_violations.append(f"{asset.asset_id}: {nr} marked as positive")
            if nr == "train_negative":
                tn_config = config.get("hard_negatives", {}).get("roles", {}).get("train_negative", {})
                if tn_config.get("train_negative_enabled", False) is False:
                    if asset.positive_or_negative == "positive":
                        role_violations.append(f"{asset.asset_id}: train_negative marked positive while disabled")
    # Verify all positive assets have valid annotation structure
    annotation_issues = 0
    for asset in assets:
        if asset.positive_or_negative == "positive":
            for ann in asset.annotations:
                if ann.category_id < 0 or ann.category_id >= len(classes):
                    annotation_issues += 1
    h10_pass = len(role_violations) == 0 and annotation_issues == 0
    gates.append(GateResult(
        id="H10", name="annotation_role_integrity",
        status="PASS" if h10_pass else "FAIL",
        severity="BLOCK",
        observed=f"role_violations={len(role_violations)}, annotation_issues={annotation_issues}",
        required="0",
        details="; ".join(role_violations[:5]) if role_violations else None,
    ))

    # ---- H11: provenance_complete ----
    missing_provenance = 0
    missing_prov_fields = 0
    required_prov_fields = ["source_provider", "source_asset_id", "content_sha256", "perceptual_hash",
                             "domain", "source_group_id", "domain_group_id", "license_id", "license_status"]
    for asset in assets:
        if asset.provenance is None:
            missing_provenance += 1
        else:
            for field_name in required_prov_fields:
                if not getattr(asset.provenance, field_name, None):
                    missing_prov_fields += 1
    gates.append(GateResult(
        id="H11", name="provenance_complete",
        status="PASS" if missing_provenance == 0 and missing_prov_fields == 0 else "FAIL",
        severity="BLOCK",
        observed=f"missing_provenance={missing_provenance}, missing_fields={missing_prov_fields}",
        required="0",
        details=f"Required fields: {required_prov_fields}",
    ))

    # ---- H12: license_policy_recorded ----
    valid_license_statuses = ("verified", "unknown_legacy", "quarantined")
    missing_license = 0
    license_dist: dict[str, int] = {}
    for asset in assets:
        if asset.provenance:
            ls = asset.provenance.license_status
            license_dist[ls] = license_dist.get(ls, 0) + 1
            if ls not in valid_license_statuses:
                missing_license += 1
        else:
            missing_license += 1
    gates.append(GateResult(
        id="H12", name="license_policy_recorded",
        status="PASS" if missing_license == 0 else "FAIL",
        severity="BLOCK",
        observed=f"missing={missing_license}, distribution={license_dist}",
        required="all assets have explicit license state",
        details=f"Valid states: {valid_license_statuses}",
    ))

    # ---- H13: positive_dataset_coverage_integrity ----
    # Count UNIQUE positive assets (not per-class incidences).
    # Each positive asset counts exactly once in denominator regardless of how many classes it contains.
    # Negative-role assets excluded from positive denominator.
    train_positive_assets = set()
    train_annotated_assets = set()
    dev_positive_assets = set()
    dev_annotated_assets = set()

    for aid in split_train:
        asset = asset_by_id.get(aid)
        if asset and asset.positive_or_negative == "positive":
            # Exclude negative-role assets
            if asset.provenance and asset.provenance.negative_role:
                continue
            train_positive_assets.add(aid)
            if asset.annotation_count > 0:
                train_annotated_assets.add(aid)

    for aid in split_dev:
        asset = asset_by_id.get(aid)
        if asset and asset.positive_or_negative == "positive":
            if asset.provenance and asset.provenance.negative_role:
                continue
            dev_positive_assets.add(aid)
            if asset.annotation_count > 0:
                dev_annotated_assets.add(aid)

    train_total = len(train_positive_assets)
    train_ann = len(train_annotated_assets)
    dev_total = len(dev_positive_assets)
    dev_ann = len(dev_annotated_assets)

    h13_pass = True
    h13_details = []
    if train_total > 0 and train_ann / train_total < 0.8:
        h13_pass = False
        h13_details.append(f"train: {train_ann}/{train_total}")
    if dev_total > 0 and dev_ann / dev_total < 0.8:
        h13_pass = False
        h13_details.append(f"dev: {dev_ann}/{dev_total}")

    gates.append(GateResult(
        id="H13", name="positive_dataset_coverage_integrity",
        status="PASS" if h13_pass else "FAIL",
        severity="BLOCK",
        observed=f"train={train_ann}/{train_total}, dev={dev_ann}/{dev_total}",
        required=">= 80%",
        details="; ".join(h13_details) if h13_details else None,
    ))

    # ---- H14: v1_baseline_untouched ----
    v1_untouched = True
    v1_details = None
    if v1_dir:
        v1_ann = v1_dir / "annotations.json"
        v1_spl = v1_dir / "splits.json"
        if not v1_ann.exists() or not v1_spl.exists():
            v1_untouched = False
            v1_details = "V1 files missing"
        else:
            import hashlib
            def sha256_file(p):
                h = hashlib.sha256()
                with open(p, "rb") as f:
                    for chunk in iter(lambda: f.read(8192), b""):
                        h.update(chunk)
                return h.hexdigest()
            ann_hash = sha256_file(v1_ann)
            spl_hash = sha256_file(v1_spl)
            expected_ann = "cc16e9469a690f90f28621cf56637afcaf3683c41705969dd679d606654534f2"
            expected_spl = "bb7c37ab81eef25580f2bb2fe8b423f8254262082b20455494e439eefa59c628"
            if ann_hash != expected_ann or spl_hash != expected_spl:
                v1_untouched = False
                v1_details = f"Hash mismatch: ann={ann_hash[:16]}... spl={spl_hash[:16]}..."
    gates.append(GateResult(
        id="H14", name="v1_baseline_untouched",
        status="PASS" if v1_untouched else "FAIL",
        severity="BLOCK",
        details=v1_details,
    ))

    # ---- Soft gates ----

    # S1: class_balance
    train_counts = [len(class_train_images[i]) for i in range(len(classes))]
    if train_counts and min(train_counts) > 0:
        ratio = max(train_counts) / min(train_counts)
        s1_status = "PASS" if ratio < 3 else "WARNING"
    else:
        ratio = 0
        s1_status = "WARNING"
    gates.append(GateResult(
        id="S1", name="class_balance",
        status=s1_status,
        severity="WARNING",
        observed=f"max/min ratio = {ratio:.1f}",
        required="< 3",
    ))

    # S2: object_size_distribution
    small, medium, large = 0, 0, 0
    for asset in assets:
        for ann in asset.annotations:
            area = ann.bbox[2] * ann.bbox[3]
            img_area = asset.width * asset.height if asset.width > 0 else 1
            rel_area = area / img_area
            if rel_area < 0.01:
                small += 1
            elif rel_area < 0.1:
                medium += 1
            else:
                large += 1
    total_anns = small + medium + large
    if total_anns > 0:
        s2_status = "PASS" if large / total_anns >= 0.3 else "WARNING"
    else:
        s2_status = "WARNING"
    gates.append(GateResult(
        id="S2", name="object_size_distribution",
        status=s2_status,
        severity="WARNING",
        observed=f"small={small}, medium={medium}, large={large}",
        details=f"Total annotations: {total_anns}",
    ))

    # S3: cookwhat_domain_coverage
    cookwhat_count = sum(1 for a in assets if a.provenance and a.provenance.domain == "cookwhat")
    total_assets = len(assets)
    s3_ratio = cookwhat_count / total_assets if total_assets > 0 else 0
    gates.append(GateResult(
        id="S3", name="cookwhat_domain_coverage",
        status="PASS" if s3_ratio >= 0.3 else "WARNING",
        severity="WARNING",
        observed=f"{cookwhat_count}/{total_assets} = {s3_ratio:.0%}",
        required=">= 30%",
    ))

    # S4: hard_negative_coverage
    neg_count = sum(1 for a in assets if a.positive_or_negative == "negative")
    gates.append(GateResult(
        id="S4", name="hard_negative_coverage",
        status="PASS" if neg_count >= 50 else "WARNING",
        severity="WARNING",
        observed=str(neg_count),
        required=">= 50 role-tagged hard-negative images",
    ))

    # S5: source_diversity
    source_counts: dict[str, int] = {}
    for asset in assets:
        if asset.provenance:
            sp = asset.provenance.source_provider
            source_counts[sp] = source_counts.get(sp, 0) + 1
    max_source_ratio = max(source_counts.values()) / total_assets if total_assets > 0 and source_counts else 0
    gates.append(GateResult(
        id="S5", name="source_diversity",
        status="PASS" if max_source_ratio <= 0.6 else "WARNING",
        severity="WARNING",
        observed=f"max source ratio = {max_source_ratio:.0%}, distribution={source_counts}",
        required="<= 60%",
    ))

    # S6: within_split_near_duplicates
    within_dup_count = 0
    for split_ids in [split_train, split_dev]:
        phashes = []
        for aid in split_ids:
            asset = asset_by_id.get(aid)
            if asset and asset.provenance and asset.provenance.perceptual_hash:
                phashes.append((aid, asset.provenance.perceptual_hash))
        for i in range(len(phashes)):
            for j in range(i + 1, len(phashes)):
                if hamming_distance(phashes[i][1], phashes[j][1]) <= phash_threshold:
                    within_dup_count += 1
    gates.append(GateResult(
        id="S6", name="within_split_near_duplicates",
        status="PASS" if within_dup_count == 0 else "WARNING",
        severity="WARNING",
        observed=str(within_dup_count),
        details=f"pHash threshold={phash_threshold}",
    ))

    # Determine hard pass
    hard_gates = [g for g in gates if g.severity == "BLOCK"]
    release_pass = all(g.status == "PASS" for g in hard_gates)

    # Experimental gate: H1, H2, H4–H14 PASS; H3 may FAIL
    experimental_gate_ids = {"H1", "H2", "H4", "H5", "H6", "H7", "H8", "H9", "H10", "H11", "H12", "H13", "H14"}
    experimental_pass = all(
        g.status == "PASS" for g in hard_gates if g.id in experimental_gate_ids
    )
    h3_gate = next((g for g in gates if g.id == "H3"), None)
    h3_failed = h3_gate is not None and h3_gate.status == "FAIL"

    # real_domain_validation_pending is true when experimental passes but H3 still fails
    real_domain_validation_pending = experimental_pass and h3_failed

    soft_warnings = [g.id for g in gates if g.status == "WARNING"]

    # Per-class stats
    per_class = {}
    for i, cls in enumerate(classes):
        per_class[cls] = {
            "effective_train": len(class_train_images[i]),
            "effective_dev": len(class_dev_images[i]),
            "effective_domain_groups_dev": len(class_dev_domain_groups[i]),
            "target_train": per_class_targets.get(cls, {}).get("train", 40),
            "target_dev": per_class_targets.get(cls, {}).get("dev", 12),
            "target_domain_groups": 3,
        }

    return QualityReport(
        hard_pass=release_pass,
        soft_warnings=soft_warnings,
        gates=gates,
        per_class_stats=per_class,
        experimental_pass=experimental_pass,
        release_pass=release_pass,
        real_domain_validation_pending=real_domain_validation_pending,
    )


def run_experimental_train_gate(report: QualityReport) -> dict:
    """Evaluate V2_EXPERIMENTAL_TRAIN_GATE.

    Experimental training gate allows model development when:
    - H1 PASS (train coverage)
    - H2 PASS (dev coverage)
    - H4-H14 PASS (all integrity gates)
    - H3 may remain FAIL (no CookWhat-domain data yet)

    This does NOT replace V2_DATASET_RELEASE_GATE which requires all H1-H14.
    """
    h1_pass = False
    h2_pass = False
    h3_pass = False
    h4_h14_pass = True

    for g in report.gates:
        if g.severity != "BLOCK":
            continue
        if g.id == "H1":
            h1_pass = g.status == "PASS"
        elif g.id == "H2":
            h2_pass = g.status == "PASS"
        elif g.id == "H3":
            h3_pass = g.status == "PASS"
        elif g.id in ("H4", "H5", "H6", "H7", "H8", "H9", "H10",
                       "H11", "H12", "H13", "H14"):
            if g.status != "PASS":
                h4_h14_pass = False

    experimental_pass = h1_pass and h2_pass and h4_h14_pass
    release_pass = report.hard_pass  # All H1-H14 including H3

    return {
        "v2_experimental_train_gate": "PASS" if experimental_pass else "FAIL",
        "v2_dataset_release_gate": "PASS" if release_pass else "FAIL",
        "real_domain_validation_pending": not h3_pass,
        "h1_pass": h1_pass,
        "h2_pass": h2_pass,
        "h3_pass": h3_pass,
        "h4_h14_pass": h4_h14_pass,
        "note": "Experimental training permitted. Real-world CookWhat validation pending.",
    }


def save_quality_report(report: QualityReport, output_dir: Path) -> None:
    """Save quality report in machine-readable and human-readable formats."""
    output_dir.mkdir(parents=True, exist_ok=True)

    # Machine-readable
    report_dict = {
        "hard_pass": report.hard_pass,
        "experimental_pass": report.experimental_pass,
        "release_pass": report.release_pass,
        "real_domain_validation_pending": report.real_domain_validation_pending,
        "soft_warnings": report.soft_warnings,
        "gates": [asdict(g) for g in report.gates],
        "per_class_stats": report.per_class_stats,
    }
    with open(output_dir / "quality_report.json", "w") as f:
        json.dump(report_dict, f, indent=2)

    # Human-readable
    lines = ["=" * 60, "QUALITY REPORT", "=" * 60, ""]
    lines.append(f"Release Gate (V2_DATASET_RELEASE_GATE): {'PASS' if report.release_pass else 'FAIL'}")
    lines.append(f"Experimental Gate (V2_EXPERIMENTAL_TRAIN_GATE): {'PASS' if report.experimental_pass else 'FAIL'}")
    lines.append(f"Real Domain Validation Pending: {report.real_domain_validation_pending}")
    lines.append(f"Soft Warnings: {', '.join(report.soft_warnings) if report.soft_warnings else 'None'}")
    lines.append("")

    lines.append("HARD GATES:")
    lines.append("-" * 40)
    for g in report.gates:
        if g.severity == "BLOCK":
            status_icon = {"PASS": "✓", "FAIL": "✗"}.get(g.status, "?")
            lines.append(f"  {g.id} [{status_icon}] {g.name}: {g.status}")
            if g.failed_classes:
                lines.append(f"       Failed classes: {', '.join(g.failed_classes)}")
            if g.observed:
                lines.append(f"       Observed: {g.observed}")
            if g.required:
                lines.append(f"       Required: {g.required}")
            if g.details:
                lines.append(f"       Details: {g.details}")

    lines.append("")
    lines.append("SOFT GATES:")
    lines.append("-" * 40)
    for g in report.gates:
        if g.severity == "WARNING":
            status_icon = {"PASS": "✓", "WARNING": "⚠"}.get(g.status, "?")
            lines.append(f"  {g.id} [{status_icon}] {g.name}: {g.status}")
            if g.observed:
                lines.append(f"       Observed: {g.observed}")
            if g.details:
                lines.append(f"       Details: {g.details}")

    lines.append("")
    lines.append("PER-CLASS STATS:")
    lines.append("-" * 40)
    for cls, stats in report.per_class_stats.items():
        lines.append(f"  {cls}:")
        lines.append(f"    Train: {stats['effective_train']}/{stats['target_train']}")
        lines.append(f"    Dev: {stats['effective_dev']}/{stats['target_dev']}")
        lines.append(f"    Dev domain groups: {stats['effective_domain_groups_dev']}/{stats['target_domain_groups']}")

    with open(output_dir / "QUALITY_REPORT.txt", "w") as f:
        f.write("\n".join(lines))
