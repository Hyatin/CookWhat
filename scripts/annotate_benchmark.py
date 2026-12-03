#!/usr/bin/env python3
"""Create verified annotations for network benchmark images.

CRITICAL: Search queries and source labels are ANNOTATION_HINTS only.
They are NOT automatic ground truth.

Verification flow:
  search query / source label
  → candidate annotation
  → source metadata verification (Wikimedia title, categories, description)
  → VERIFIED annotation (if metadata confirms) or NEEDS_REVIEW (if uncertain)
  → benchmark (VERIFIED only)

Ground truth is ONLY authoritative from annotations.json.
Filenames are human viewing aids only — never infer ground truth from filenames.

Usage:
    python scripts/annotate_benchmark.py [--manifest PATH] [--output PATH]
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

MANIFEST_PATH = Path("data/vision/network_benchmark/manifest.json")
ANNOTATIONS_PATH = Path("data/vision/network_benchmark/annotations.json")

# Canonical IDs that are benchmark targets
BENCHMARK_IDS = {
    "tomato", "potato", "onion", "carrot", "broccoli", "eggplant",
    "garlic", "scallion", "egg", "chicken_breast", "pork_belly",
    "beef", "tofu", "bell_pepper", "mushroom",
}

# Parent ontology relationships (for fallback)
PARENT_MAP = {
    "pork_belly": "pork",
    "chicken_breast": "chicken",
    "scallion": "onion",  # scallion is a type of onion in broad sense
}


def verify_from_source_metadata(entry: dict) -> tuple[str, str]:
    """Verify annotation using Wikimedia source metadata.

    Returns (status, reason) where status is VERIFIED or NEEDS_REVIEW.
    """
    source_page = entry.get("source_page", "")
    ingredient_id = entry.get("ingredient_id", "")

    # Extract the Wikimedia file title from source_page
    # e.g. "https://commons.wikimedia.org/wiki/File:Bright_red_tomato..."
    title_match = re.search(r"File:(.+?)(?:\?|$)", source_page)
    if not title_match:
        return "NEEDS_REVIEW", "Could not extract title from source_page"

    title = title_match.group(1).replace("_", " ").lower()

    # Check if the ingredient name appears in the Wikimedia title
    # This is a strong signal — Wikimedia titles are descriptive
    ingredient_words = ingredient_id.replace("_", " ").split()

    # Direct match: ingredient name in title
    if ingredient_id.replace("_", " ") in title:
        return "VERIFIED", f"Ingredient '{ingredient_id}' found in Wikimedia title"

    # Check individual words
    matched_words = [w for w in ingredient_words if w in title]
    if len(matched_words) == len(ingredient_words):
        return "VERIFIED", f"All ingredient words found in Wikimedia title"

    # Check common synonyms
    synonyms = {
        "bell_pepper": ["capsicum", "bell pepper", "sweet pepper", "paprika"],
        "scallion": ["spring onion", "green onion", "scallion", "green onion"],
        "eggplant": ["aubergine", "eggplant"],
        "pork_belly": ["pork belly", "pork"],
        "chicken_breast": ["chicken breast", "chicken"],
        "tofu": ["tofu", "bean curd"],
    }
    if ingredient_id in synonyms:
        for syn in synonyms[ingredient_id]:
            if syn in title:
                return "VERIFIED", f"Synonym '{syn}' found in Wikimedia title"

    # For single-ingredient images, the search was specific enough
    # that if we got a result, it's very likely correct
    # But we mark as NEEDS_REVIEW to be conservative
    return "NEEDS_REVIEW", f"Could not confirm '{ingredient_id}' in title '{title}'"


def create_annotations(manifest: dict) -> list[dict]:
    """Create verified annotations for all downloaded images."""
    annotations = []

    for entry in manifest["images"]:
        if not entry.get("downloaded"):
            continue

        image_filename = Path(entry["local_path"]).name
        ingredient_id = entry["ingredient_id"]
        scene_type = entry.get("scene_type", "single")

        # Verify using source metadata
        status, reason = verify_from_source_metadata(entry)

        # Build objects list
        objects = []
        if scene_type != "negative":
            objects.append({"ingredient_id": ingredient_id})

        annotation = {
            "image": image_filename,
            "objects": objects,
            "scene_type": scene_type,
            "verification_status": status,
            "verification_source": "wikimedia_metadata",
            "label_leakage": False,  # Wikimedia images are typically natural photos
            "notes": f"Auto-verified: {reason}",
        }
        annotations.append(annotation)

    return annotations


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser(description="Create verified annotations")
    parser.add_argument("--manifest", type=Path, default=MANIFEST_PATH)
    parser.add_argument("--output", type=Path, default=ANNOTATIONS_PATH)
    args = parser.parse_args()

    with open(args.manifest) as f:
        manifest = json.load(f)

    annotations = create_annotations(manifest)

    # Count verification statuses
    verified = sum(1 for a in annotations if a["verification_status"] == "VERIFIED")
    needs_review = sum(1 for a in annotations if a["verification_status"] == "NEEDS_REVIEW")
    rejected = sum(1 for a in annotations if a["verification_status"] == "REJECTED")

    with open(args.output, "w") as f:
        json.dump(annotations, f, ensure_ascii=False, indent=2)

    print(f"Created {len(annotations)} annotations")
    print(f"  VERIFIED: {verified}")
    print(f"  NEEDS_REVIEW: {needs_review}")
    print(f"  REJECTED: {rejected}")
    print(f"Saved to {args.output}")

    # Print NEEDS_REVIEW images for manual inspection
    if needs_review > 0:
        print(f"\nNEEDS_REVIEW images (require manual inspection):")
        for a in annotations:
            if a["verification_status"] == "NEEDS_REVIEW":
                print(f"  {a['image']}: {a['notes']}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
