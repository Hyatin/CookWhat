#!/usr/bin/env python3
"""Build CookWhat Vision Network Benchmark v1 from Wikimedia Commons.

Downloads food images with full provenance tracking, license verification,
and SHA-256 integrity checks.

Usage:
    python scripts/build_network_benchmark.py [--manifest PATH] [--download] [--verify]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

WIKIMEDIA_API = "https://commons.wikimedia.org/w/api.php"
USER_AGENT = "CookWhat/1.0 (https://github.com/hyatin/CookWhat; benchmark collection)"
BENCHMARK_DIR = Path("data/vision/network_benchmark")
IMAGES_DIR = BENCHMARK_DIR / "images"
MANIFEST_PATH = BENCHMARK_DIR / "manifest.json"

# 15 priority ingredient IDs for benchmark
PRIORITY_INGREDIENTS = [
    "tomato", "potato", "onion", "carrot", "broccoli", "eggplant",
    "garlic", "scallion", "egg", "chicken_breast", "pork_belly",
    "beef", "tofu", "bell_pepper", "mushroom",
]

# Search queries per ingredient (for Wikimedia Commons)
SEARCH_QUERIES = {
    "tomato": ["tomato fruit", "fresh tomato", "raw tomato", "tomatoes"],
    "potato": ["potato raw", "fresh potato", "raw potatoes", "potatoes"],
    "onion": ["onion bulb", "fresh onion", "raw onion", "yellow onion"],
    "carrot": ["carrot raw", "fresh carrot", "carrots"],
    "broccoli": ["broccoli fresh", "raw broccoli", "broccoli head"],
    "eggplant": ["eggplant raw", "aubergine", "fresh eggplant"],
    "garlic": ["garlic bulb", "garlic head", "fresh garlic"],
    "scallion": ["scallion", "green onion", "spring onion"],
    "egg": ["chicken egg", "raw egg", "eggs white background"],
    "chicken_breast": ["chicken breast raw", "raw chicken breast"],
    "pork_belly": ["pork belly raw", "raw pork belly"],
    "beef": ["beef raw", "raw beef", "beef steak raw"],
    "tofu": ["tofu block", "bean curd", "fresh tofu"],
    "bell_pepper": ["bell pepper", "capsicum", "red bell pepper"],
    "mushroom": ["mushroom fresh", "button mushroom", "white mushroom"],
}


def search_wikimedia(query: str, limit: int = 10) -> list[dict]:
    """Search Wikimedia Commons for images matching a query."""
    params = {
        "action": "query",
        "generator": "search",
        "gsrsearch": query,
        "gsrnamespace": "6",  # File namespace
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
        # Skip SVG, GIF
        if mime in ("image/svg+xml", "image/gif"):
            continue
        results.append({
            "title": page.get("title", ""),
            "url": imageinfo.get("url", ""),
            "thumburl": imageinfo.get("thumburl", ""),
            "width": imageinfo.get("width", 0),
            "height": imageinfo.get("height", 0),
            "size": imageinfo.get("size", 0),
            "mime": mime,
            "extmetadata": imageinfo.get("extmetadata", {}),
        })
    return results


def extract_provenance(result: dict) -> dict:
    """Extract provenance metadata from Wikimedia imageinfo."""
    meta = result.get("extmetadata", {})

    # License
    license_name = meta.get("LicenseShortName", {}).get("value", "Unknown")
    license_url = meta.get("LicenseUrl", {}).get("value", "")

    # Author
    author = meta.get("Artist", {}).get("value", "")
    # Strip HTML tags from author
    import re
    author = re.sub(r"<[^>]+>", "", author).strip()
    if len(author) > 200:
        author = author[:200] + "..."

    # Attribution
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
    # Also accept if it mentions CC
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


def build_manifest(limit_per_ingredient: int = 6) -> dict:
    """Search Wikimedia Commons and build manifest with provenance."""
    print("Searching Wikimedia Commons for food images...")
    manifest = {
        "version": "1.0",
        "dataset_id": "cookwhat-network-benchmark-v1",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source": "wikimedia_commons",
        "images": [],
        "rejected": [],
    }

    seen_titles = set()

    for ingredient_id in PRIORITY_INGREDIENTS:
        queries = SEARCH_QUERIES.get(ingredient_id, [ingredient_id])
        found = 0

        for query in queries:
            if found >= limit_per_ingredient:
                break

            results = search_wikimedia(query, limit=8)
            time.sleep(0.5)  # Rate limiting

            for result in results:
                if found >= limit_per_ingredient:
                    break

                title = result["title"]
                if title in seen_titles:
                    continue
                seen_titles.add(title)

                provenance = extract_provenance(result)

                # License check
                if not is_acceptable_license(provenance["license"]):
                    manifest["rejected"].append({
                        "title": title,
                        "reason": f"license: {provenance['license']}",
                    })
                    continue

                # Size check
                if result["width"] < 100 or result["height"] < 100:
                    manifest["rejected"].append({
                        "title": title,
                        "reason": f"too small: {result['width']}x{result['height']}",
                    })
                    continue

                image_entry = {
                    "id": f"{ingredient_id}_{found:02d}",
                    "ingredient_id": ingredient_id,
                    "source": "wikimedia_commons",
                    "source_page": f"https://commons.wikimedia.org/wiki/{title}",
                    "download_url": result["url"],
                    "author": provenance["author"],
                    "license": provenance["license"],
                    "license_url": provenance["license_url"],
                    "attribution": provenance["attribution"],
                    "width": result["width"],
                    "height": result["height"],
                    "sha256": None,
                    "scene_type": "single",
                    "split": None,
                    "downloaded": False,
                    "local_path": None,
                }
                manifest["images"].append(image_entry)
                found += 1

    print(f"Found {len(manifest['images'])} candidate images")
    print(f"Rejected {len(manifest['rejected'])} images")
    return manifest


def download_all(manifest: dict, force: bool = False) -> dict:
    """Download all images in manifest, verify checksums."""
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)

    downloaded = 0
    skipped = 0
    failed = 0

    for entry in manifest["images"]:
        # Determine filename
        ext = ".jpg"
        url = entry["download_url"]
        if ".png" in url.lower():
            ext = ".png"
        elif ".webp" in url.lower():
            ext = ".webp"

        filename = f"{entry['id']}{ext}"
        dest = IMAGES_DIR / filename
        entry["local_path"] = f"images/{filename}"

        # Check if already downloaded with correct hash
        if dest.exists() and entry.get("sha256") and not force:
            actual_hash = hashlib.sha256(dest.read_bytes()).hexdigest()
            if actual_hash == entry["sha256"]:
                entry["downloaded"] = True
                skipped += 1
                continue
            else:
                print(f"  Hash mismatch for {filename}, re-downloading")
                dest.unlink()

        # Download
        print(f"  Downloading {entry['id']}...", end=" ")
        ok, result = download_image(url, dest)
        if ok:
            entry["sha256"] = result
            entry["downloaded"] = True
            downloaded += 1
            print(f"OK ({dest.stat().st_size / 1024:.0f}KB)")
        else:
            entry["downloaded"] = False
            failed += 1
            print(f"FAILED: {result}")

        time.sleep(1.0)  # Rate limiting - respectful of Wikimedia servers

    print(f"\nDownloaded: {downloaded}, Skipped: {skipped}, Failed: {failed}")
    return manifest


def assign_splits(manifest: dict, holdout_ratio: float = 0.3) -> dict:
    """Assign DEV/HOLDOUT splits, keeping same-ingredient images together."""
    import random
    random.seed(42)  # Reproducible

    # Group by ingredient
    by_ingredient: dict[str, list[int]] = {}
    for i, entry in enumerate(manifest["images"]):
        if not entry.get("downloaded"):
            continue
        ing = entry["ingredient_id"]
        by_ingredient.setdefault(ing, []).append(i)

    # For each ingredient, split 70/30
    dev_indices = []
    holdout_indices = []

    for ing, indices in by_ingredient.items():
        random.shuffle(indices)
        n_holdout = max(1, int(len(indices) * holdout_ratio))
        holdout_indices.extend(indices[:n_holdout])
        dev_indices.extend(indices[n_holdout:])

    for i in dev_indices:
        manifest["images"][i]["split"] = "DEV"
    for i in holdout_indices:
        manifest["images"][i]["split"] = "NETWORK_HOLDOUT"

    dev_count = sum(1 for e in manifest["images"] if e.get("split") == "DEV")
    holdout_count = sum(1 for e in manifest["images"] if e.get("split") == "NETWORK_HOLDOUT")
    print(f"Split: DEV={dev_count}, NETWORK_HOLDOUT={holdout_count}")

    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="Build network benchmark")
    parser.add_argument("--manifest", type=Path, default=MANIFEST_PATH)
    parser.add_argument("--download", action="store_true", help="Download images")
    parser.add_argument("--verify", action="store_true", help="Verify existing downloads")
    parser.add_argument("--limit", type=int, default=6, help="Images per ingredient")
    parser.add_argument("--force", action="store_true", help="Force re-download")
    args = parser.parse_args()

    # Build or load manifest
    if args.manifest.exists() and not args.force:
        print(f"Loading existing manifest: {args.manifest}")
        with open(args.manifest) as f:
            manifest = json.load(f)
    else:
        manifest = build_manifest(limit_per_ingredient=args.limit)
        # Save manifest
        args.manifest.parent.mkdir(parents=True, exist_ok=True)
        with open(args.manifest, "w") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=2)
        print(f"Manifest saved: {args.manifest}")

    # Download
    if args.download:
        manifest = download_all(manifest, force=args.force)
        manifest = assign_splits(manifest)

        # Save updated manifest
        with open(args.manifest, "w") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=2)
        print(f"Manifest updated: {args.manifest}")

    # Verify
    if args.verify:
        ok = 0
        bad = 0
        for entry in manifest["images"]:
            if not entry.get("downloaded") or not entry.get("local_path"):
                continue
            path = IMAGES_DIR / Path(entry["local_path"]).name
            if not path.exists():
                print(f"  MISSING: {entry['id']}")
                bad += 1
                continue
            actual = hashlib.sha256(path.read_bytes()).hexdigest()
            if actual != entry.get("sha256"):
                print(f"  HASH MISMATCH: {entry['id']}")
                bad += 1
            else:
                ok += 1
        print(f"Verified: {ok} OK, {bad} bad")

    # Print summary
    downloaded = sum(1 for e in manifest["images"] if e.get("downloaded"))
    print(f"\nSummary: {downloaded}/{len(manifest['images'])} images ready")
    return 0


if __name__ == "__main__":
    sys.exit(main())
