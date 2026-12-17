#!/usr/bin/env python3
"""M2.4 GroundingDINO comparative benchmark evaluation.

Runs GroundingDINO on PILOT/DEV/NETWORK_EVAL_V1 split and computes
metrics comparable to OWL-ViT baseline.
"""

import json
import sys
import time
from collections import defaultdict
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.app.vision.providers.groundingdino import GroundingDinoRecognizer
from backend.app.vision.vocabulary import VisionVocabulary

BENCHMARK_DIR = Path("data/vision/network_benchmark")
ANNOTATIONS_FILE = BENCHMARK_DIR / "annotations.json"
IMAGES_DIR = BENCHMARK_DIR / "images"
RESULTS_DIR = BENCHMARK_DIR / "results"
VOCABULARY_FILE = Path("data/vision/vocabulary.json")
MAPPINGS_FILE = Path("data/vision/label_mappings.json")
SPLITS_FILE = BENCHMARK_DIR / "splits.json"
MANIFEST_FILE = BENCHMARK_DIR / "manifest.json"
MODEL_DIR = Path("models/groundingdino")

# Frozen config thresholds (same as OWL-ViT for comparison)
HIGH_THRESHOLD = 0.70
LOW_THRESHOLD = 0.35
AMBIGUITY_GAP = 0.10


def load_ground_truth() -> dict[str, list[str]]:
    """Load VERIFIED ground truth from annotations.json."""
    with open(ANNOTATIONS_FILE) as f:
        annotations = json.load(f)
    gt = {}
    for entry in annotations:
        if entry.get("verification_status") == "VERIFIED":
            image_id = entry["image"].replace(".jpg", "").replace(".jpeg", "").replace(".png", "")
            gt[image_id] = [obj["ingredient_id"] for obj in entry.get("objects", [])]
    return gt


def load_image_ids(split_name: str) -> list[str]:
    """Load image IDs for a split."""
    with open(SPLITS_FILE) as f:
        splits = json.load(f)
    if split_name == "PILOT":
        pilot_path = BENCHMARK_DIR / "pilot_split.json"
        with open(pilot_path) as f:
            return json.load(f)["pilot"]
    return splits.get(split_name, [])


def get_image_path(image_id: str) -> Path | None:
    """Find image file for an ID."""
    with open(MANIFEST_FILE) as f:
        manifest = json.load(f)
    for entry in manifest["images"]:
        if entry["id"] == image_id:
            local_path = entry.get("local_path", "")
            if local_path:
                return BENCHMARK_DIR / local_path
            return IMAGES_DIR / f"{image_id}.jpg"
    return None


def classify_detection(confidence: float, gap: float = 0.0) -> str:
    """Classify detection into status based on confidence and gap."""
    if confidence >= HIGH_THRESHOLD and gap >= AMBIGUITY_GAP:
        return "CONFIDENT"
    elif confidence >= LOW_THRESHOLD and gap < AMBIGUITY_GAP:
        return "AMBIGUOUS"
    elif confidence >= LOW_THRESHOLD:
        return "REVIEW"
    else:
        return "UNKNOWN"


def evaluate_split(
    recognizer: GroundingDinoRecognizer,
    image_ids: list[str],
    ground_truth: dict[str, list[str]],
    split_name: str,
) -> dict:
    """Run evaluation on a split and return metrics."""
    # Metrics
    tp_confident = 0
    tp_review = 0
    fp_confident = 0
    fn = 0
    total_gt = 0
    total_gt_multi = 0
    multi_recall_hits = 0
    negative_fp = 0
    negative_count = 0

    # Raw/top-k tracking
    raw_recall_hits = 0
    top1_hits = 0
    top3_hits = 0
    top5_hits = 0

    # Score tracking
    correct_scores = []
    wrong_scores = []
    per_class_correct = defaultdict(list)
    per_class_wrong = defaultdict(list)

    # Per-image details
    per_image = []

    # Load manifest for scene_type
    with open(MANIFEST_FILE) as f:
        manifest = json.load(f)
    scene_types = {e["id"]: e.get("scene_type", "single") for e in manifest["images"]}

    for idx, image_id in enumerate(image_ids):
        gt_ids = set(ground_truth.get(image_id, []))
        scene_type = scene_types.get(image_id, "single")

        image_path = get_image_path(image_id)
        if not image_path or not image_path.exists():
            print(f"  SKIP {image_id}: image not found")
            continue

        # Run inference
        result = recognizer.recognize(image_path)

        # Collect all candidates with scores, deduplicated by ingredient_id
        seen_ids = {}
        for det in result.detections:
            for cand in det.candidates:
                iid = cand.ingredient_id
                if iid not in seen_ids or cand.confidence > seen_ids[iid]["confidence"]:
                    seen_ids[iid] = {
                        "ingredient_id": iid,
                        "confidence": cand.confidence,
                        "source_label": cand.source_label,
                    }
        all_candidates = list(seen_ids.values())
        all_candidates.sort(key=lambda x: x["confidence"], reverse=True)

        # Negative images
        if scene_type == "negative":
            negative_count += 1
            if any(c["confidence"] >= LOW_THRESHOLD for c in all_candidates):
                negative_fp += 1
            per_image.append({
                "image_id": image_id,
                "scene_type": scene_type,
                "ground_truth": [],
                "total_candidates": len(all_candidates),
                "inference_ms": result.inference_ms,
            })
            continue

        if not gt_ids:
            continue

        # Multi-food recall
        if scene_type == "multi":
            total_gt_multi += 1
            found_in_any = sum(1 for gt in gt_ids if any(c["ingredient_id"] == gt for c in all_candidates))
            if found_in_any > 0:
                multi_recall_hits += 1

        # Per ground truth ingredient
        for gt_id in gt_ids:
            total_gt += 1

            # Find best matching candidate
            found = False
            best_score = 0.0
            best_rank = None
            for rank, cand in enumerate(all_candidates):
                if cand["ingredient_id"] == gt_id:
                    found = True
                    best_score = cand["confidence"]
                    best_rank = rank + 1
                    break

            if found:
                raw_recall_hits += 1
                correct_scores.append(best_score)
                per_class_correct[gt_id].append(best_score)

                if best_rank <= 1:
                    top1_hits += 1
                if best_rank <= 3:
                    top3_hits += 1
                if best_rank <= 5:
                    top5_hits += 1

                # Classify by confidence level
                if best_score >= HIGH_THRESHOLD:
                    tp_confident += 1
                elif best_score >= LOW_THRESHOLD:
                    tp_review += 1
            else:
                correct_scores.append(0.0)
                per_class_correct[gt_id].append(0.0)
                fn += 1

        # Track wrong candidate scores
        for cand in all_candidates:
            if cand["ingredient_id"] not in gt_ids:
                wrong_scores.append(cand["confidence"])
                per_class_wrong[cand["ingredient_id"]].append(cand["confidence"])
                if cand["confidence"] >= HIGH_THRESHOLD:
                    fp_confident += 1

        # Per-image summary
        top5_ids = [c["ingredient_id"] for c in all_candidates[:5]]
        top5_conf = [round(c["confidence"], 4) for c in all_candidates[:5]]

        per_image.append({
            "image_id": image_id,
            "scene_type": scene_type,
            "ground_truth": list(gt_ids),
            "confident": [c["ingredient_id"] for c in all_candidates if c["confidence"] >= HIGH_THRESHOLD],
            "review": [c["ingredient_id"] for c in all_candidates if LOW_THRESHOLD <= c["confidence"] < HIGH_THRESHOLD],
            "total_candidates": len(all_candidates),
            "top5_ids": top5_ids,
            "top5_scores": top5_conf,
            "inference_ms": result.inference_ms,
            "raw_recall_hit": [gt for gt in gt_ids if any(c["ingredient_id"] == gt for c in all_candidates)],
            "raw_recall_miss": [gt for gt in gt_ids if not any(c["ingredient_id"] == gt for c in all_candidates)],
        })

        if (idx + 1) % 5 == 0:
            print(f"  Processed {idx + 1}/{len(image_ids)} images...")

    # Compute metrics
    precision = tp_confident / (tp_confident + fp_confident) if (tp_confident + fp_confident) > 0 else 0.0
    recall = tp_confident / total_gt if total_gt > 0 else 0.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0.0
    raw_recall = raw_recall_hits / total_gt if total_gt > 0 else 0.0
    review_recall = (tp_confident + tp_review) / total_gt if total_gt > 0 else 0.0
    top1 = top1_hits / total_gt if total_gt > 0 else 0.0
    top3 = top3_hits / total_gt if total_gt > 0 else 0.0
    top5 = top5_hits / total_gt if total_gt > 0 else 0.0
    multi_recall = multi_recall_hits / total_gt_multi if total_gt_multi > 0 else 0.0
    neg_fp_rate = negative_fp / negative_count if negative_count > 0 else 0.0

    # Per-class metrics
    per_class = {}
    for cls in set(list(per_class_correct.keys()) + list(per_class_wrong.keys())):
        correct = per_class_correct.get(cls, [])
        wrong = per_class_wrong.get(cls, [])
        found = sum(1 for s in correct if s > 0)
        support = len(correct)
        per_class[cls] = {
            "support": support,
            "raw_recall": round(found / support, 4) if support else 0,
            "correct_scores": _stats([s for s in correct if s > 0]),
            "wrong_scores": _stats(wrong),
        }

    return {
        "run_id": f"groundingdino-{split_name.lower()}-{int(time.time())}",
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "dataset_id": "cookwhat-network-benchmark-v1",
        "split": split_name,
        "model_id": "groundingdino-swint-ogc",
        "model_revision": "3b3ca2563c77c69f651d7bd133e97139c186df06231157a64c507099c52bc799",
        "vocabulary_version": "105-class",
        "thresholds": {
            "high": HIGH_THRESHOLD,
            "low": LOW_THRESHOLD,
            "gap": AMBIGUITY_GAP,
        },
        "image_count": len(image_ids),
        "metrics": {
            "presence_precision": round(precision, 4),
            "presence_recall": round(recall, 4),
            "presence_f1": round(f1, 4),
            "raw_recall": round(raw_recall, 4),
            "review_recall": round(review_recall, 4),
            "top1_recall": round(top1, 4),
            "top3_recall": round(top3, 4),
            "top5_recall": round(top5, 4),
            "multi_food_recall": round(multi_recall, 4),
            "negative_fp_rate": round(neg_fp_rate, 4),
            "avg_inference_ms": round(sum(p["inference_ms"] for p in per_image) / len(per_image), 1) if per_image else 0,
        },
        "score_distributions": {
            "correct": _stats([s for s in correct_scores if s > 0]),
            "correct_all": _stats(correct_scores),
            "wrong": _stats(wrong_scores),
        },
        "per_class": per_class,
        "per_image": per_image,
    }


def _stats(scores: list[float]) -> dict:
    """Compute summary statistics for a list of scores."""
    if not scores:
        return {"count": 0}
    scores_sorted = sorted(scores)
    n = len(scores_sorted)
    return {
        "count": n,
        "min": round(scores_sorted[0], 4),
        "p25": round(scores_sorted[n // 4], 4),
        "median": round(scores_sorted[n // 2], 4),
        "p75": round(scores_sorted[3 * n // 4], 4),
        "max": round(scores_sorted[-1], 4),
        "mean": round(sum(scores) / n, 4),
    }


def main():
    import argparse
    parser = argparse.ArgumentParser(description="GroundingDINO benchmark evaluation")
    parser.add_argument("--split", default="PILOT", choices=["PILOT", "DEV", "NETWORK_EVAL_V1"],
                        help="Which split to evaluate")
    parser.add_argument("--box-threshold", type=float, default=0.25)
    parser.add_argument("--text-threshold", type=float, default=0.25)
    args = parser.parse_args()

    print(f"=== M2.4 GroundingDINO Benchmark — {args.split} ===\n")

    # Load vocabulary
    vocab = VisionVocabulary(VOCABULARY_FILE, MAPPINGS_FILE)
    print(f"Vocabulary: {vocab.count} ingredients, {sum(len(v) for v in vocab.get_all_prompts().values())} prompts")

    # Create recognizer
    print("Loading GroundingDINO model...")
    recognizer = GroundingDinoRecognizer(
        vocabulary=vocab,
        model_dir=MODEL_DIR,
        box_threshold=args.box_threshold,
        text_threshold=args.text_threshold,
    )
    print("Model loaded.\n")

    # Load data
    ground_truth = load_ground_truth()
    image_ids = load_image_ids(args.split)
    print(f"{args.split} images: {len(image_ids)}\n")

    # Run evaluation
    results = evaluate_split(recognizer, image_ids, ground_truth, args.split)

    # Print summary
    m = results["metrics"]
    print(f"\n{'=' * 60}")
    print(f"GROUNDINGDINO {args.split} RESULTS")
    print(f"{'=' * 60}")
    print(f"Presence Precision:  {m['presence_precision']:.4f}")
    print(f"Presence Recall:     {m['presence_recall']:.4f}")
    print(f"Presence F1:         {m['presence_f1']:.4f}")
    print(f"Raw Recall:          {m['raw_recall']:.4f}")
    print(f"REVIEW Recall:       {m['review_recall']:.4f}")
    print(f"Top-1:               {m['top1_recall']:.4f}")
    print(f"Top-3:               {m['top3_recall']:.4f}")
    print(f"Top-5:               {m['top5_recall']:.4f}")
    print(f"Multi-food Recall:   {m['multi_food_recall']:.4f}")
    print(f"Negative FP Rate:    {m['negative_fp_rate']:.4f}")
    print(f"Avg Inference:       {m['avg_inference_ms']:.0f}ms")

    print(f"\n--- Score Distributions ---")
    print(f"Correct (found): {results['score_distributions']['correct']}")
    print(f"Wrong:           {results['score_distributions']['wrong']}")

    print(f"\n--- Per-Class Raw Recall ---")
    priority = ["egg", "mushroom", "tomato", "bell_pepper", "broccoli", "potato",
                "carrot", "onion", "garlic", "scallion", "eggplant", "tofu",
                "beef", "pork_belly", "chicken_breast"]
    for cls in priority:
        if cls in results["per_class"]:
            pc = results["per_class"][cls]
            cor_med = pc["correct_scores"].get("median", 0)
            wr_max = pc["wrong_scores"].get("max", 0)
            sep = "GOOD" if cor_med > wr_max else ("PARTIAL" if cor_med > 0.5 * wr_max else "SEVERE")
            print(f"  {cls:<18} raw={pc['raw_recall']:.2f}  cor_med={cor_med:.4f}  wr_max={wr_max:.4f}  {sep}")

    # Save results
    output_file = RESULTS_DIR / f"groundingdino_{args.split.lower()}.json"
    with open(output_file, "w") as f:
        json.dump(results, f, indent=2)
    print(f"\nResults saved to {output_file}")


if __name__ == "__main__":
    main()
