#!/usr/bin/env python3
"""Benchmark OWL-ViT inference performance on Raspberry Pi 5.

Measures with 105-class vision vocabulary + frozen config:
- Model load time
- Cold inference latency
- Warm median/p95/max latency
- End-to-end latency
- RSS memory
- Model size

Usage:
    python scripts/benchmark_pi_performance.py [--images DIR] [--count N]
"""

from __future__ import annotations

import argparse
import gc
import json
import os
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

VOCABULARY_PATH = Path("data/vision/vocabulary.json")
MAPPINGS_PATH = Path("data/vision/label_mappings.json")
BENCHMARK_DIR = Path("data/vision/network_benchmark")
RESULTS_DIR = BENCHMARK_DIR / "results"


def get_rss_mb() -> float:
    """Get current RSS in MB."""
    try:
        with open(f"/proc/{os.getpid()}/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) / 1024  # kB to MB
    except Exception:
        pass
    return 0.0


def get_model_size_mb() -> float:
    """Get OWL-ViT model size from cache."""
    cache_dir = Path.home() / ".cache" / "huggingface" / "hub"
    model_dir = cache_dir / "models--google--owlvit-base-patch32"
    if not model_dir.exists():
        return 0.0
    total = sum(f.stat().st_size for f in model_dir.rglob("*") if f.is_file())
    return total / (1024 * 1024)


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark Pi performance")
    parser.add_argument("--images", type=Path, default=BENCHMARK_DIR / "images")
    parser.add_argument("--count", type=int, default=20, help="Number of images for warm benchmark")
    parser.add_argument("--output", type=Path, default=RESULTS_DIR / "pi_performance.json")
    args = parser.parse_args()

    from backend.app.vision.providers.owlvit import OwlViTRecognizer
    from backend.app.vision.vocabulary import VisionVocabulary

    # Collect test images
    images = sorted(args.images.glob("*.jpg")) + sorted(args.images.glob("*.png"))
    if not images:
        print("No images found")
        return 1
    test_images = images[:args.count]

    print(f"OWL-ViT Raspberry Pi Performance Benchmark")
    print(f"Vocabulary: {VOCABULARY_PATH}")
    print(f"Test images: {len(test_images)}")
    print()

    # --- Model load ---
    gc.collect()
    rss_before = get_rss_mb()
    print("Loading vocabulary...")
    vocab = VisionVocabulary(VOCABULARY_PATH, MAPPINGS_PATH)
    print(f"  {vocab.count} vision-eligible ingredients, {sum(len(v) for v in vocab.get_all_prompts().values())} prompts")

    print("Loading OWL-ViT model...")
    load_start = time.perf_counter()
    recognizer = OwlViTRecognizer(vocab)
    load_ms = (time.perf_counter() - load_start) * 1000
    rss_after = get_rss_mb()
    model_rss = rss_after - rss_before
    print(f"  Load time: {load_ms:.0f}ms")
    print(f"  RSS increase: {model_rss:.1f}MB (total: {rss_after:.1f}MB)")

    # --- Cold inference (first image, model not warmed) ---
    print("\nCold inference...")
    gc.collect()
    cold_img = test_images[0]
    cold_start = time.perf_counter()
    cold_result = recognizer.recognize(cold_img)
    cold_ms = (time.perf_counter() - cold_start) * 1000
    cold_inf_ms = cold_result.inference_ms
    print(f"  {cold_img.name}: {cold_ms:.0f}ms total, {cold_inf_ms:.0f}ms inference")

    # --- Warm inference ---
    print(f"\nWarm inference ({len(test_images)} images)...")
    warm_times = []
    warm_inf_times = []
    for i, img in enumerate(test_images):
        start = time.perf_counter()
        result = recognizer.recognize(img)
        total_ms = (time.perf_counter() - start) * 1000
        warm_times.append(total_ms)
        warm_inf_times.append(result.inference_ms)
        if (i + 1) % 5 == 0:
            print(f"  [{i+1}/{len(test_images)}] {img.name}: {total_ms:.0f}ms")

    # --- Compute statistics ---
    warm_median = statistics.median(warm_times)
    warm_p95 = sorted(warm_times)[int(len(warm_times) * 0.95)]
    warm_max = max(warm_times)
    warm_mean = statistics.mean(warm_times)

    inf_median = statistics.median(warm_inf_times)
    inf_p95 = sorted(warm_inf_times)[int(len(warm_inf_times) * 0.95)]

    model_size = get_model_size_mb()

    # --- Print results ---
    print(f"\n{'='*60}")
    print(f"OWL-ViT Raspberry Pi 5 Performance Results")
    print(f"{'='*60}")
    print(f"Vocabulary: {vocab.count} classes, {sum(len(v) for v in vocab.get_all_prompts().values())} prompts")
    print(f"Model: google/owlvit-base-patch32")
    print(f"Revision: cbc355fb364588351c5d51c7f74465e8e7ec6f72")
    print(f"Test images: {len(test_images)}")
    print()
    print(f"Model load:        {load_ms:.0f}ms")
    print(f"Cold inference:    {cold_inf_ms:.0f}ms")
    print(f"Warm median:       {warm_median:.0f}ms")
    print(f"Warm p95:          {warm_p95:.0f}ms")
    print(f"Warm max:          {warm_max:.0f}ms")
    print(f"Warm mean:         {warm_mean:.0f}ms")
    print(f"Inference median:  {inf_median:.0f}ms")
    print(f"Inference p95:     {inf_p95:.0f}ms")
    print()
    print(f"RSS (model):       {model_rss:.1f}MB")
    print(f"RSS (total):       {get_rss_mb():.1f}MB")
    print(f"Model size:        {model_size:.1f}MB")

    # --- Save results ---
    args.output.parent.mkdir(parents=True, exist_ok=True)
    output = {
        "run_id": f"pi-perf-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "hardware": "Raspberry Pi 5",
        "model_id": "owlvit-base-patch32",
        "model_revision": "cbc355fb364588351c5d51c7f74465e8e7ec6f72",
        "vocabulary_classes": vocab.count,
        "vocabulary_prompts": sum(len(v) for v in vocab.get_all_prompts().values()),
        "test_image_count": len(test_images),
        "metrics": {
            "model_load_ms": round(load_ms, 1),
            "cold_inference_ms": round(cold_inf_ms, 1),
            "warm_median_ms": round(warm_median, 1),
            "warm_p95_ms": round(warm_p95, 1),
            "warm_max_ms": round(warm_max, 1),
            "warm_mean_ms": round(warm_mean, 1),
            "inference_median_ms": round(inf_median, 1),
            "inference_p95_ms": round(inf_p95, 1),
            "rss_model_mb": round(model_rss, 1),
            "rss_total_mb": round(get_rss_mb(), 1),
            "model_size_mb": round(model_size, 1),
        },
    }

    with open(args.output, "w") as f:
        json.dump(output, f, indent=2)
    print(f"\nResults saved to: {args.output}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
