#!/usr/bin/env python3
"""Extend network benchmark with multi-food and negative images from Wikimedia Commons.

Multi-food: images with 2-6 benchmark ingredients visible.
Negative: images with kitchen items but no food ingredients.

Usage:
    python scripts/extend_benchmark.py [--manifest PATH] [--download]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

WIKIMEDIA_API = "https://commons.wikimedia.org/w/api.php"
USER_AGENT = "CookWhat/1.0 (https://github.com/hyatin/CookWhat; benchmark collection)"
BENCHMARK_DIR = Path("data/vision/network_benchmark")
IMAGES_DIR = BENCHMARK_DIR / "images"
MANIFEST_PATH = BENCHMARK_DIR / "manifest.json"

# Multi-food search queries — scenes with multiple ingredients
MULTI_FOOD_QUERIES = [
    "vegetables cutting board",
    "raw vegetables preparation",
    "vegetables kitchen counter",
    "fresh vegetables plate",
    "ingredients cooking preparation",
    "vegetables market stall",
    "salad ingredients raw",
    "vegetables wooden board",
    "cooking ingredients laid out",
    "fresh produce vegetables",
]

# Negative search queries — kitchen items, no food ingredients
NEGATIVE_QUERIES = [
    "kitchen plate white",
    "cooking pot stainless",
    "frying pan empty",
    "cutting board empty",
    "kitchen utensils",
    "plastic bag empty",
    "glass bottle kitchen",
    "paper towel roll",
    "empty table kitchen",
    "wooden spoon spatula",
    "kitchen knife stainless",
    "mixing bowl empty",
    "measuring cup kitchen",
    "oven mitt kitchen",
    "dish towel kitchen",
]


def search_wikimedia(query: str, limit: int = 10) -> list[dict]:
    """Search Wikimedia Commons for images matching a query."""
    params = {
        "action": "query",
        "generator": "search",
        "gsrsearch": query,
        "gsrnamespace": "6",
        "gsrlimit": str(limit),
        "prop": "imageinfo",
        "iiprop": "url|size|mime|extmetadata",
        "format": "json",
    }
    try:
        resp = requests.get(WIKIMEDIA_API, params=params, timeout=30, headers={"User-Agent": USER_AGENT})
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        print(f"  Warning: search failed for '{query}': {e}")
        return []

    results = []
    pages = data.get("query", {}).get("pages", {})
    for page in pages.values():
        imageinfo = page.get("imageinfo", [{}])[0]
        if not imageinfo:
            continue
        mime = imageinfo.get("mime", "")
        if not mime.startswith("image/"):
            continue
        if mime in ("image/svg+xml", "image/gif"):
            continue
        results.append({
            "title": page.get("title", ""),
            "url": imageinfo.get("url", ""),
            "width": imageinfo.get("width", 0),
            "height": imageinfo.get("height", 0),
            "extmetadata": imageinfo.get("extmetadata", {}),
        })
    return results


def extract_provenance(result: dict) -> dict:
    """Extract provenance metadata from Wikimedia imageinfo."""
    meta = result.get("extmetadata", {})
    license_name = meta.get("LicenseShortName", {}).get("value", "Unknown")
    license_url = meta.get("LicenseUrl", {}).get("value", "")
    author = meta.get("Artist", {}).get("value", "")
    author = re.sub(r"<[^>]+>", "", author).strip()
    if len(author) > 200:
        author = author[:200] + "..."
    attribution = meta.get("AttributionRequired", {}).get("value", "")
    return {
        "license": license_name,
        "license_url": license_url,
        "author": author,
        "attribution": attribution[:200] if attribution else None,
    }


def is_acceptable_license(license_name: str) -> bool:
    """Check if the license allows reuse for benchmark purposes."""
    acceptable = [
        "CC BY", "CC BY-SA", "CC0", "Public domain",
        "Creative Commons", "CC-BY", "CC-BY-SA",
        "GFDL", "GNU Free",
        "Self-published work", "Own work",
    ]
    license_lower = license_name.lower()
    for acc in acceptable:
        if acc.lower() in license_lower:
            return True
    if "cc " in license_lower or "creative commons" in license_lower:
        return True
    if "public domain" in license_lower:
        return True
    return False


def download_image(url: str, dest: Path) -> tuple[bool, str]:
    """Download image and compute SHA-256."""
    try:
        resp = requests.get(url, timeout=60, stream=True, headers={"User-Agent": USER_AGENT})
        resp.raise_for_status()
        sha256 = hashlib.sha256()
        with open(dest, "wb") as f:
            for chunk in resp.iter_content(chunk_size=8192):
                f.write(chunk)
                sha256.update(chunk)
        return True, sha256.hexdigest()
    except Exception as e:
        return False, str(e)


def find_and_download(
    queries: list[str],
    scene_type: str,
    target_count: int,
    manifest: dict,
    existing_titles: set[str],
) -> list[dict]:
    """Search and download images for a given scene type."""
    new_entries = []
    found = 0
    # Count existing entries of this scene_type for ID generation
    existing_count = len([e for e in manifest["images"] if e.get("scene_type") == scene_type])

    for query in queries:
        if found >= target_count:
            break

        results = search_wikimedia(query, limit=8)
        time.sleep(0.5)

        for result in results:
            if found >= target_count:
                break

            title = result["title"]
            if title in existing_titles:
                continue
            existing_titles.add(title)

            provenance = extract_provenance(result)
            if not is_acceptable_license(provenance["license"]):
                continue
            if result["width"] < 200 or result["height"] < 200:
                continue

            # Generate ID with incrementing counter
            entry_id = f"{scene_type}_{existing_count + found:02d}"

            ext = ".jpg"
            url = result["url"]
            if ".png" in url.lower():
                ext = ".png"

            filename = f"{entry_id}{ext}"
            dest = IMAGES_DIR / filename

            print(f"  Downloading {entry_id}...", end=" ")
            ok, sha = download_image(url, dest)
            if not ok:
                print("FAILED")
                continue
            print(f"OK ({dest.stat().st_size / 1024:.0f}KB)")

            entry = {
                "id": entry_id,
                "ingredient_id": None,  # multi-food/negative: annotated separately
                "source": "wikimedia_commons",
                "source_page": f"https://commons.wikimedia.org/wiki/{title}",
                "download_url": url,
                "author": provenance["author"],
                "license": provenance["license"],
                "license_url": provenance["license_url"],
                "attribution": provenance["attribution"],
                "width": result["width"],
                "height": result["height"],
                "sha256": sha,
                "scene_type": scene_type,
                "split": None,
                "downloaded": True,
                "local_path": f"images/{filename}",
            }
            new_entries.append(entry)
            found += 1
            time.sleep(1.0)

    return new_entries


def main() -> int:
    parser = argparse.ArgumentParser(description="Extend benchmark with multi-food/negative")
    parser.add_argument("--manifest", type=Path, default=MANIFEST_PATH)
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--multi-target", type=int, default=18)
    parser.add_argument("--negative-target", type=int, default=18)
    args = parser.parse_args()

    with open(args.manifest) as f:
        manifest = json.load(f)

    existing_titles = set()
    for entry in manifest["images"]:
        page = entry.get("source_page", "")
        m = re.search(r"File:(.+?)(?:\?|$)", page)
        if m:
            existing_titles.add(m.group(1))

    if args.download:
        IMAGES_DIR.mkdir(parents=True, exist_ok=True)

        print("Searching for multi-food images...")
        multi_entries = find_and_download(
            MULTI_FOOD_QUERIES, "multi", args.multi_target, manifest, existing_titles
        )
        manifest["images"].extend(multi_entries)
        print(f"Added {len(multi_entries)} multi-food images")

        print("\nSearching for negative images...")
        neg_entries = find_and_download(
            NEGATIVE_QUERIES, "negative", args.negative_target, manifest, existing_titles
        )
        manifest["images"].extend(neg_entries)
        print(f"Added {len(neg_entries)} negative images")

        # Assign splits for new images
        import random
        random.seed(42)
        for entry in manifest["images"]:
            if entry.get("split"):
                continue
            if not entry.get("downloaded"):
                continue
            entry["split"] = "DEV" if random.random() < 0.7 else "NETWORK_HOLDOUT"

        with open(args.manifest, "w") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=2)
        print(f"\nManifest updated: {args.manifest}")

    # Summary
    by_type = {}
    for entry in manifest["images"]:
        if not entry.get("downloaded"):
            continue
        st = entry.get("scene_type", "unknown")
        by_type.setdefault(st, []).append(entry)

    for st, entries in sorted(by_type.items()):
        dev = sum(1 for e in entries if e.get("split") == "DEV")
        hold = sum(1 for e in entries if e.get("split") == "NETWORK_HOLDOUT")
        print(f"  {st}: {len(entries)} total (DEV={dev}, HOLDOUT={hold})")

    return 0


if __name__ == "__main__":
    sys.exit(main())
