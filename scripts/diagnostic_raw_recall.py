#!/usr/bin/env python3
"""M2.3 Diagnostic: Raw candidate recall and score distribution analysis.

Runs OWL-ViT with very low threshold to capture ALL candidates,
then analyzes where the failure occurs (raw detection vs score calibration).
"""

import json
import sys
from collections import defaultdict
from pathlib import Path

import torch
from PIL import Image

# Add project root to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.app.vision.providers.owlvit import OwlViTRecognizer
from backend.app.vision.vocabulary import VisionVocabulary

BENCHMARK_DIR = Path("data/vision/network_benchmark")
ANNOTATIONS_FILE = BENCHMARK_DIR / "annotations.json"
IMAGES_DIR = BENCHMARK_DIR / "images"
RESULTS_DIR = BENCHMARK_DIR / "results"
VOCABULARY_FILE = Path("data/vision/vocabulary.json")
MAPPINGS_FILE = Path("data/vision/label_mappings.json")
SPLITS_FILE = BENCHMARK_DIR / "splits.json"

# Use very low threshold to capture ALL raw candidates
RAW_BOX_THRESHOLD = 0.01
RAW_TEXT_THRESHOLD = 0.00


def load_ground_truth() -> dict[str, list[str]]:
    """Load VERIFIED ground truth from annotations.json."""
    with open(ANNOTATIONS_FILE) as f:
        annotations = json.load(f)

    gt = {}
    for entry in annotations:
        if entry.get("verification_status") == "VERIFIED":
            # Strip .jpg extension from filename to get image_id
            image_id = entry["image"].replace(".jpg", "").replace(".jpeg", "").replace(".png", "")
            gt[image_id] = [obj["ingredient_id"] for obj in entry.get("objects", [])]
    return gt


def load_split(split_name: str) -> list[str]:
    """Load image IDs for a split."""
    with open(SPLITS_FILE) as f:
        splits = json.load(f)
    return splits.get(split_name, [])


def get_image_path(image_id: str) -> Path | None:
    """Find image file for an ID."""
    manifest_path = BENCHMARK_DIR / "manifest.json"
    with open(manifest_path) as f:
        manifest = json.load(f)
    for entry in manifest["images"]:
        if entry["id"] == image_id:
            local_path = entry.get("local_path", "")
            if local_path:
                return BENCHMARK_DIR / local_path
            return IMAGES_DIR / f"{image_id}.jpg"
    return None


def main():
    print("=== M2.3 OWL-ViT Raw Candidate Diagnostic ===\n")

    # Load vocabulary and create recognizer with LOW threshold
    vocab = VisionVocabulary(VOCABULARY_FILE, MAPPINGS_FILE)
    print(f"Vocabulary: {vocab.count} ingredients, {sum(len(v) for v in vocab.get_all_prompts().values())} prompts")

    print("Loading OWL-ViT model...")
    recognizer = OwlViTRecognizer(
        vocabulary=vocab,
        box_threshold=RAW_BOX_THRESHOLD,
        text_threshold=RAW_TEXT_THRESHOLD,
    )
    print("Model loaded.\n")

    # Load data
    ground_truth = load_ground_truth()
    dev_ids = load_split("DEV")
    print(f"DEV images: {len(dev_ids)}")

    # Metrics
    correct_in_raw = 0       # Ground truth appeared in ANY raw candidate
    correct_in_top1 = 0      # Ground truth was top-1 candidate
    correct_in_top3 = 0      # Ground truth was in top-3 candidates
    correct_in_top5 = 0      # Ground truth was in top-5 candidates
    correct_above_010 = 0    # Ground truth had score >= 0.10
    correct_above_020 = 0    # Ground truth had score >= 0.20
    correct_above_035 = 0    # Ground truth had score >= 0.35 (LOW threshold)
    correct_above_050 = 0    # Ground truth had score >= 0.50
    correct_above_070 = 0    # Ground truth had score >= 0.70 (HIGH threshold)
    total_gt = 0

    # Score tracking
    correct_scores = []      # Scores of correct candidates
    wrong_scores = []        # Scores of wrong candidates
    per_class_correct = defaultdict(list)
    per_class_wrong = defaultdict(list)

    # Per-image details
    per_image = []

    for idx, image_id in enumerate(dev_ids):
        gt_ids = set(ground_truth.get(image_id, []))
        if not gt_ids:
            continue

        image_path = get_image_path(image_id)
        if not image_path or not image_path.exists():
            print(f"  SKIP {image_id}: image not found")
            continue

        # Run inference with low threshold
        result = recognizer.recognize(image_path)

        # Collect ALL candidates with scores
        all_candidates = []
        for det in result.detections:
            for cand in det.candidates:
                all_candidates.append({
                    "ingredient_id": cand.ingredient_id,
                    "confidence": cand.confidence,
                    "source_label": cand.source_label,
                })

        # Sort by confidence descending
        all_candidates.sort(key=lambda x: x["confidence"], reverse=True)

        # Deduplicate by ingredient_id, keeping highest score
        seen_ids = {}
        for cand in all_candidates:
            iid = cand["ingredient_id"]
            if iid not in seen_ids or cand["confidence"] > seen_ids[iid]["confidence"]:
                seen_ids[iid] = cand
        unique_candidates = list(seen_ids.values())
        unique_candidates.sort(key=lambda x: x["confidence"], reverse=True)

        # Analyze per ground truth ingredient
        for gt_id in gt_ids:
            total_gt += 1

            # Check if ground truth appeared in ANY raw candidate
            found = False
            best_score = 0.0
            best_rank = None

            for rank, cand in enumerate(unique_candidates):
                if cand["ingredient_id"] == gt_id:
                    found = True
                    best_score = cand["confidence"]
                    best_rank = rank + 1  # 1-indexed
                    break

            if found:
                correct_in_raw += 1
                correct_scores.append(best_score)

                if best_rank <= 1:
                    correct_in_top1 += 1
                if best_rank <= 3:
                    correct_in_top3 += 1
                if best_rank <= 5:
                    correct_in_top5 += 1
                if best_score >= 0.10:
                    correct_above_010 += 1
                if best_score >= 0.20:
                    correct_above_020 += 1
                if best_score >= 0.35:
                    correct_above_035 += 1
                if best_score >= 0.50:
                    correct_above_050 += 1
                if best_score >= 0.70:
                    correct_above_070 += 1

                per_class_correct[gt_id].append(best_score)
            else:
                correct_scores.append(0.0)  # Not found at all
                per_class_correct[gt_id].append(0.0)

        # Track wrong candidate scores
        for cand in unique_candidates:
            if cand["ingredient_id"] not in gt_ids:
                wrong_scores.append(cand["confidence"])
                per_class_wrong[cand["ingredient_id"]].append(cand["confidence"])

        # Per-image summary
        top5_ids = [c["ingredient_id"] for c in unique_candidates[:5]]
        top5_scores = [round(c["confidence"], 4) for c in unique_candidates[:5]]

        per_image.append({
            "image_id": image_id,
            "ground_truth": list(gt_ids),
            "total_raw_candidates": len(unique_candidates),
            "top5_ids": top5_ids,
            "top5_scores": top5_scores,
            "gt_found_in_raw": [gt for gt in gt_ids if any(c["ingredient_id"] == gt for c in unique_candidates)],
            "gt_missing_from_raw": [gt for gt in gt_ids if not any(c["ingredient_id"] == gt for c in unique_candidates)],
        })

        if (idx + 1) % 10 == 0:
            print(f"  Processed {idx + 1}/{len(dev_ids)} images...")

    # === SUMMARY ===
    print("\n" + "=" * 60)
    print("RAW CANDIDATE DIAGNOSTIC SUMMARY")
    print("=" * 60)

    print(f"\nTotal ground truth ingredients: {total_gt}")
    print(f"\n--- Layer Analysis ---")
    print(f"A. Raw candidate recall (any score):    {correct_in_raw}/{total_gt} = {correct_in_raw/total_gt:.4f}")
    print(f"B. Score >= 0.10 recall:                {correct_above_010}/{total_gt} = {correct_above_010/total_gt:.4f}")
    print(f"C. Score >= 0.20 recall:                {correct_above_020}/{total_gt} = {correct_above_020/total_gt:.4f}")
    print(f"D. Score >= 0.35 recall (REVIEW):       {correct_above_035}/{total_gt} = {correct_above_035/total_gt:.4f}")
    print(f"E. Score >= 0.50 recall:                {correct_above_050}/{total_gt} = {correct_above_050/total_gt:.4f}")
    print(f"F. Score >= 0.70 recall (CONFIDENT):    {correct_above_070}/{total_gt} = {correct_above_070/total_gt:.4f}")
    print(f"\n--- Top-K Recall ---")
    print(f"Top-1: {correct_in_top1}/{total_gt} = {correct_in_top1/total_gt:.4f}")
    print(f"Top-3: {correct_in_top3}/{total_gt} = {correct_in_top3/total_gt:.4f}")
    print(f"Top-5: {correct_in_top5}/{total_gt} = {correct_in_top5/total_gt:.4f}")

    # Score distributions
    def stats(scores):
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

    print(f"\n--- Score Distribution: Correct Candidates ---")
    correct_nonzero = [s for s in correct_scores if s > 0]
    print(f"  Found ({len(correct_nonzero)}): {stats(correct_nonzero)}")
    print(f"  All ({len(correct_scores)}, including 0 for not-found): {stats(correct_scores)}")

    print(f"\n--- Score Distribution: Wrong Candidates ---")
    print(f"  {stats(wrong_scores)}")

    # Per-class breakdown
    print(f"\n--- Per-Class Raw Recall ---")
    priority_classes = ["egg", "mushroom", "tomato", "bell_pepper", "broccoli", "potato",
                        "carrot", "onion", "garlic", "scallion", "eggplant", "tofu",
                        "beef", "pork_belly", "chicken_breast"]

    for cls in priority_classes:
        correct = per_class_correct.get(cls, [])
        found_count = sum(1 for s in correct if s > 0)
        total = len(correct)
        if total == 0:
            continue
        scores_found = [s for s in correct if s > 0]
        wrong = per_class_wrong.get(cls, [])

        print(f"\n  {cls}:")
        print(f"    Raw recall: {found_count}/{total} = {found_count/total:.2f}")
        if scores_found:
            print(f"    Correct scores: {stats(scores_found)}")
        if wrong:
            print(f"    Wrong scores: {stats(wrong)}")

    # Save detailed results
    output = {
        "diagnostic": "raw_candidate_recall",
        "model": "owlvit-base-patch32",
        "split": "DEV",
        "image_count": len(dev_ids),
        "total_ground_truth": total_gt,
        "raw_box_threshold": RAW_BOX_THRESHOLD,
        "summary": {
            "raw_recall": round(correct_in_raw / total_gt, 4),
            "recall_at_010": round(correct_above_010 / total_gt, 4),
            "recall_at_020": round(correct_above_020 / total_gt, 4),
            "recall_at_035": round(correct_above_035 / total_gt, 4),
            "recall_at_050": round(correct_above_050 / total_gt, 4),
            "recall_at_070": round(correct_above_070 / total_gt, 4),
            "top1_recall": round(correct_in_top1 / total_gt, 4),
            "top3_recall": round(correct_in_top3 / total_gt, 4),
            "top5_recall": round(correct_in_top5 / total_gt, 4),
        },
        "score_distributions": {
            "correct_found": stats(correct_nonzero),
            "correct_all": stats(correct_scores),
            "wrong": stats(wrong_scores),
        },
        "per_class": {},
        "per_image": per_image,
    }

    for cls in priority_classes:
        correct = per_class_correct.get(cls, [])
        found_count = sum(1 for s in correct if s > 0)
        total = len(correct)
        if total == 0:
            continue
        scores_found = [s for s in correct if s > 0]
        wrong = per_class_wrong.get(cls, [])
        output["per_class"][cls] = {
            "support": total,
            "raw_recall": round(found_count / total, 4) if total else 0,
            "correct_scores": stats(scores_found),
            "wrong_scores": stats(wrong),
        }

    output_file = RESULTS_DIR / "dev_raw_diagnostic.json"
    with open(output_file, "w") as f:
        json.dump(output, f, indent=2)
    print(f"\nDetailed results saved to {output_file}")


if __name__ == "__main__":
    main()
