#!/usr/bin/env python3
"""Evaluate OWL-ViT on CookWhat network benchmark.

Runs inference on benchmark images and computes metrics against verified annotations.
Ground truth is ONLY from annotations.json — never inferred from filenames.

Usage:
    python scripts/evaluate_benchmark.py [--split DEV] [--config PATH] [--output PATH]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.app.vision.postprocessing import ConfidencePolicy
from backend.app.vision.vocabulary import VisionVocabulary

BENCHMARK_DIR = Path("data/vision/network_benchmark")
ANNOTATIONS_PATH = BENCHMARK_DIR / "annotations.json"
MANIFEST_PATH = BENCHMARK_DIR / "manifest.json"
SPLITS_PATH = BENCHMARK_DIR / "splits.json"
VOCABULARY_PATH = Path("data/vision/vocabulary.json")
MAPPINGS_PATH = Path("data/vision/label_mappings.json")
RESULTS_DIR = BENCHMARK_DIR / "results"


@dataclass
class ImageResult:
    """Result for a single benchmark image."""
    image_id: str
    image_path: str
    split: str
    scene_type: str
    ground_truth_ids: list[str]
    detected_ids: list[str]  # all detections
    confident_ids: list[str]  # CONFIDENT only
    review_ids: list[str]  # REVIEW only
    ambiguous_ids: list[str]  # AMBIGUOUS only
    false_positive_ids: list[str]  # detected but not in ground truth
    false_negative_ids: list[str]  # in ground truth but not detected
    inference_ms: float
    detection_count: int


@dataclass
class BenchmarkMetrics:
    """Aggregate benchmark metrics."""
    # Presence metrics (CONFIDENT only)
    presence_tp: int = 0
    presence_fp: int = 0
    presence_fn: int = 0
    presence_precision: float = 0.0
    presence_recall: float = 0.0
    presence_f1: float = 0.0

    # Top-k accuracy
    top_1_correct: int = 0
    top_3_correct: int = 0
    top_1_accuracy: float = 0.0
    top_3_accuracy: float = 0.0

    # Negative metrics
    negative_images: int = 0
    negative_fp_images: int = 0  # images with any false positive detection
    negative_fp_rate: float = 0.0
    avg_false_detections: float = 0.0

    # Multi-food recall
    multi_images: int = 0
    multi_recall_sum: float = 0.0
    multi_recall: float = 0.0

    # Per-class metrics
    per_class: dict = field(default_factory=dict)

    # Timing
    total_images: int = 0
    total_inference_ms: float = 0.0
    avg_inference_ms: float = 0.0

    # Error taxonomy
    error_counts: dict = field(default_factory=dict)


def load_ground_truth() -> dict[str, dict]:
    """Load ground truth from annotations.json (the ONLY authoritative source)."""
    with open(ANNOTATIONS_PATH) as f:
        annotations = json.load(f)
    gt = {}
    for ann in annotations:
        if ann["verification_status"] != "VERIFIED":
            continue
        gt[ann["image"]] = ann
    return gt


def load_splits(split: str) -> set[str]:
    """Load image IDs for a given split."""
    with open(SPLITS_PATH) as f:
        splits = json.load(f)
    return set(splits.get(split, []))


def load_manifest() -> dict[str, dict]:
    """Load manifest entries by image filename."""
    with open(MANIFEST_PATH) as f:
        manifest = json.load(f)
    by_fname = {}
    for entry in manifest["images"]:
        if not entry.get("downloaded"):
            continue
        fname = entry["local_path"].split("/")[-1]
        by_fname[fname] = entry
    return by_fname


def classify_error(gt_ids: set[str], det_ids: set[str]) -> list[str]:
    """Classify errors for a single image."""
    errors = []
    fp = det_ids - gt_ids
    fn = gt_ids - det_ids

    if fp:
        if len(gt_ids) == 0:
            errors.append("BACKGROUND_FALSE_POSITIVE")
        else:
            errors.append("MODEL_CONFUSION")
    if fn:
        errors.append("MODEL_MISS")

    return errors


def compute_metrics(results: list[ImageResult]) -> BenchmarkMetrics:
    """Compute aggregate metrics from per-image results."""
    m = BenchmarkMetrics()
    m.total_images = len(results)

    class_tp = defaultdict(int)
    class_fp = defaultdict(int)
    class_fn = defaultdict(int)
    class_support = defaultdict(int)

    for r in results:
        m.total_inference_ms += r.inference_ms

        gt_set = set(r.ground_truth_ids)
        det_set = set(r.confident_ids)

        # Presence TP/FP/FN
        tp = gt_set & det_set
        fp = det_set - gt_set
        fn = gt_set - det_set

        m.presence_tp += len(tp)
        m.presence_fp += len(fp)
        m.presence_fn += len(fn)

        # Per-class
        for cid in gt_set:
            class_support[cid] += 1
        for cid in tp:
            class_tp[cid] += 1
        for cid in fp:
            class_fp[cid] += 1
        for cid in fn:
            class_fn[cid] += 1

        # Top-k (for single-ingredient images)
        if r.scene_type == "single" and r.ground_truth_ids:
            gt_id = r.ground_truth_ids[0]
            if gt_id in r.confident_ids[:1]:
                m.top_1_correct += 1
            if gt_id in r.confident_ids[:3]:
                m.top_3_correct += 1

        # Negative
        if r.scene_type == "negative":
            m.negative_images += 1
            if r.confident_ids:
                m.negative_fp_images += 1
            m.avg_false_detections += len(r.confident_ids)

        # Multi-food recall
        if r.scene_type == "multi" and r.ground_truth_ids:
            m.multi_images += 1
            if gt_set:
                recall = len(tp) / len(gt_set)
                m.multi_recall_sum += recall

        # Error taxonomy
        for err in classify_error(gt_set, det_set):
            m.error_counts[err] = m.error_counts.get(err, 0) + 1

    # Aggregate
    if m.presence_tp + m.presence_fp > 0:
        m.presence_precision = m.presence_tp / (m.presence_tp + m.presence_fp)
    if m.presence_tp + m.presence_fn > 0:
        m.presence_recall = m.presence_tp / (m.presence_tp + m.presence_fn)
    if m.presence_precision + m.presence_recall > 0:
        m.presence_f1 = 2 * m.presence_precision * m.presence_recall / (m.presence_precision + m.presence_recall)

    single_count = sum(1 for r in results if r.scene_type == "single" and r.ground_truth_ids)
    if single_count > 0:
        m.top_1_accuracy = m.top_1_correct / single_count
        m.top_3_accuracy = m.top_3_correct / single_count

    if m.negative_images > 0:
        m.negative_fp_rate = m.negative_fp_images / m.negative_images
        m.avg_false_detections = m.avg_false_detections / m.negative_images

    if m.multi_images > 0:
        m.multi_recall = m.multi_recall_sum / m.multi_images

    if m.total_images > 0:
        m.avg_inference_ms = m.total_inference_ms / m.total_images

    # Per-class
    all_classes = sorted(set(list(class_tp.keys()) + list(class_fp.keys()) + list(class_fn.keys()) + list(class_support.keys())))
    for cid in all_classes:
        tp = class_tp[cid]
        fp = class_fp[cid]
        fn = class_fn[cid]
        support = class_support[cid]
        prec = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        rec = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = 2 * prec * rec / (prec + rec) if (prec + rec) > 0 else 0.0
        m.per_class[cid] = {
            "support": support,
            "tp": tp, "fp": fp, "fn": fn,
            "precision": round(prec, 4),
            "recall": round(rec, 4),
            "f1": round(f1, 4),
        }

    return m


def run_benchmark(split: str, policy: ConfidencePolicy | None = None) -> tuple[list[ImageResult], BenchmarkMetrics]:
    """Run benchmark evaluation on a split."""
    from backend.app.vision.providers.owlvit import OwlViTRecognizer
    from backend.app.vision.service import VisionService

    if policy is None:
        policy = ConfidencePolicy()

    print(f"Loading vocabulary...")
    vocabulary = VisionVocabulary(VOCABULARY_PATH, MAPPINGS_PATH)
    print(f"  {vocabulary.count} vision-eligible ingredients")

    print(f"Loading OWL-ViT model...")
    recognizer = OwlViTRecognizer(vocabulary)
    service = VisionService(recognizer, vocabulary, policy)

    gt = load_ground_truth()
    split_ids = load_splits(split)
    manifest = load_manifest()

    # Filter to VERIFIED images in the requested split
    eval_images = []
    for fname, ann in gt.items():
        entry = manifest.get(fname)
        if not entry:
            continue
        if entry["id"] not in split_ids:
            continue
        eval_images.append((fname, ann, entry))

    print(f"Evaluating {len(eval_images)} VERIFIED {split} images...")
    print(f"  Policy: HIGH={policy.high_threshold}, LOW={policy.low_threshold}, GAP={policy.ambiguity_gap}")

    results = []
    for i, (fname, ann, entry) in enumerate(eval_images):
        img_path = BENCHMARK_DIR / entry["local_path"]
        gt_ids = [obj["ingredient_id"] for obj in ann.get("objects", []) if "ingredient_id" in obj]

        result = service.recognize(img_path)

        confident = result.confident_ids
        review = [d.top_candidate.ingredient_id for d in result.detections
                  if d.status.value == "REVIEW" and d.top_candidate]
        ambiguous = [d.top_candidate.ingredient_id for d in result.detections
                     if d.status.value == "AMBIGUOUS" and d.top_candidate]
        all_detected = list(dict.fromkeys(confident + review + ambiguous))

        gt_set = set(gt_ids)
        fp = [cid for cid in confident if cid not in gt_set]
        fn = [gid for gid in gt_ids if gid not in set(confident)]

        img_result = ImageResult(
            image_id=entry["id"],
            image_path=str(img_path),
            split=split,
            scene_type=ann.get("scene_type", "single"),
            ground_truth_ids=gt_ids,
            detected_ids=all_detected,
            confident_ids=confident,
            review_ids=review,
            ambiguous_ids=ambiguous,
            false_positive_ids=fp,
            false_negative_ids=fn,
            inference_ms=result.inference_ms,
            detection_count=len(result.detections),
        )
        results.append(img_result)

        status = "OK" if not fp and not fn else "ERR"
        if ann.get("scene_type") == "negative":
            status = "NEG_FP" if confident else "NEG_OK"
        print(f"  [{i+1}/{len(eval_images)}] {fname}: {status} "
              f"GT={gt_ids} CONF={confident} REV={review} ({result.inference_ms:.0f}ms)")

    metrics = compute_metrics(results)
    return results, metrics


def save_results(
    results: list[ImageResult],
    metrics: BenchmarkMetrics,
    split: str,
    policy: ConfidencePolicy,
    output_path: Path,
) -> None:
    """Save benchmark results to JSON."""
    output_path.parent.mkdir(parents=True, exist_ok=True)

    output = {
        "run_id": f"run-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "dataset_id": "cookwhat-network-benchmark-v1",
        "split": split,
        "model_id": "owlvit-base-patch32",
        "model_revision": "cbc355fb364588351c5d51c7f74465e8e7ec6f72",
        "vocabulary_version": "105-class",
        "thresholds": {
            "high": policy.high_threshold,
            "low": policy.low_threshold,
            "gap": policy.ambiguity_gap,
        },
        "image_count": metrics.total_images,
        "metrics": {
            "presence_precision": round(metrics.presence_precision, 4),
            "presence_recall": round(metrics.presence_recall, 4),
            "presence_f1": round(metrics.presence_f1, 4),
            "top_1_accuracy": round(metrics.top_1_accuracy, 4),
            "top_3_accuracy": round(metrics.top_3_accuracy, 4),
            "negative_fp_rate": round(metrics.negative_fp_rate, 4),
            "avg_false_detections": round(metrics.avg_false_detections, 4),
            "multi_recall": round(metrics.multi_recall, 4),
            "avg_inference_ms": round(metrics.avg_inference_ms, 1),
        },
        "per_class": metrics.per_class,
        "error_counts": metrics.error_counts,
        "per_image": [
            {
                "image_id": r.image_id,
                "scene_type": r.scene_type,
                "ground_truth": r.ground_truth_ids,
                "confident": r.confident_ids,
                "review": r.review_ids,
                "ambiguous": r.ambiguous_ids,
                "false_positive": r.false_positive_ids,
                "false_negative": r.false_negative_ids,
                "inference_ms": round(r.inference_ms, 1),
            }
            for r in results
        ],
    }

    with open(output_path, "w") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate OWL-ViT on network benchmark")
    parser.add_argument("--split", default="DEV", choices=["DEV", "NETWORK_HOLDOUT"])
    parser.add_argument("--high", type=float, default=0.70)
    parser.add_argument("--low", type=float, default=0.35)
    parser.add_argument("--gap", type=float, default=0.10)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()

    policy = ConfidencePolicy(
        high_threshold=args.high,
        low_threshold=args.low,
        ambiguity_gap=args.gap,
    )

    results, metrics = run_benchmark(args.split, policy)

    # Print summary
    print(f"\n{'='*60}")
    print(f"BENCHMARK RESULTS: {args.split}")
    print(f"{'='*60}")
    print(f"Images: {metrics.total_images}")
    print(f"Presence Precision: {metrics.presence_precision:.4f}")
    print(f"Presence Recall:    {metrics.presence_recall:.4f}")
    print(f"Presence F1:        {metrics.presence_f1:.4f}")
    print(f"Top-1 Accuracy:     {metrics.top_1_accuracy:.4f}")
    print(f"Top-3 Accuracy:     {metrics.top_3_accuracy:.4f}")
    print(f"Negative FP Rate:   {metrics.negative_fp_rate:.4f}")
    print(f"Avg False Det:      {metrics.avg_false_detections:.4f}")
    print(f"Multi-food Recall:  {metrics.multi_recall:.4f}")
    print(f"Avg Inference:      {metrics.avg_inference_ms:.1f}ms")
    print(f"\nError Counts: {metrics.error_counts}")
    print(f"\nPer-class:")
    for cid, cm in sorted(metrics.per_class.items()):
        if cm["support"] > 0:
            print(f"  {cid}: support={cm['support']} P={cm['precision']:.2f} R={cm['recall']:.2f} F1={cm['f1']:.2f}")

    # Save
    output_path = args.output or RESULTS_DIR / f"{args.split.lower()}_baseline.json"
    save_results(results, metrics, args.split, policy, output_path)
    print(f"\nResults saved to: {output_path}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
