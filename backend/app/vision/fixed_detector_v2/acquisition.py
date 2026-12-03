"""Bounded public acquisition adapter for V2 dataset.

Downloads candidate images from Open Images within hard budget constraints.
All downloads go to candidates/positive/ for audit before split.
"""

from __future__ import annotations

import csv
import hashlib
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional
from urllib.request import urlopen, Request

from PIL import Image

from .hashing import compute_sha256, compute_phash
from .models import CanonicalAssetRecord, Provenance, Annotation, compute_asset_id

# Open Images class MIDs for our 8 target classes
OI_CLASS_MIDS = {
    "/m/0jg57": "bell_pepper",
    "/m/0hkxq": "broccoli",
    "/m/0fj52s": "carrot",
    "/m/09b5t": "chicken",
    "/m/033cnk": "egg",
    "/m/052sf": "mushroom",
    "/m/05vtc": "potato",
    "/m/07j87": "tomato",
}

# Per-class acquisition goals (M2.5G.3 — fill remaining H1/H2 gaps)
# Goals include buffer for group-aware split allocation.
PER_CLASS_GOALS = {
    "potato": 40,
    "chicken": 25,
    "broccoli": 20,
    "egg": 12,
    "carrot": 8,
    "mushroom": 8,
    "bell_pepper": 0,
    "tomato": 0,
}

# Hard budget (M2.5G.3)
MAX_IMAGES = 150
MAX_ATTEMPTS = 300
MAX_BYTES = 2_000_000_000  # 2GB

OI_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)


@dataclass
class AcquisitionBudget:
    """Tracks hard download budget."""
    max_images: int = MAX_IMAGES
    max_attempts: int = MAX_ATTEMPTS
    max_bytes: int = MAX_BYTES

    images_downloaded: int = 0
    attempts: int = 0
    bytes_downloaded: int = 0

    @property
    def exhausted(self) -> bool:
        return (
            self.images_downloaded >= self.max_images
            or self.attempts >= self.max_attempts
            or self.bytes_downloaded >= self.max_bytes
        )

    def record_attempt(self, success: bool, size_bytes: int = 0) -> None:
        self.attempts += 1
        if success:
            self.images_downloaded += 1
            self.bytes_downloaded += size_bytes

    def to_dict(self) -> dict:
        return {
            "max_images": self.max_images,
            "max_attempts": self.max_attempts,
            "max_bytes": self.max_bytes,
            "images_downloaded": self.images_downloaded,
            "attempts": self.attempts,
            "bytes_downloaded": self.bytes_downloaded,
            "exhausted": self.exhausted,
        }


@dataclass
class AcquisitionResult:
    """Result of a single download attempt."""
    image_id: str
    success: bool
    error: Optional[str] = None
    size_bytes: int = 0
    class_label: Optional[str] = None


@dataclass
class AcquisitionReport:
    """Full acquisition run report."""
    budget: AcquisitionBudget
    per_class_counts: dict[str, int] = field(default_factory=dict)
    results: list[AcquisitionResult] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "budget": self.budget.to_dict(),
            "per_class_counts": self.per_class_counts,
            "total_success": sum(1 for r in self.results if r.success),
            "total_failed": sum(1 for r in self.results if not r.success),
            "errors": self.errors,
        }


def load_oi_image_index(
    cache_dir: Path,
    split: str = "train",
) -> dict[str, str]:
    """Load Open Images image ID → URL index from cached CSVs.

    Checks FiftyOne cache first, then local cache.

    Args:
        cache_dir: Directory containing OI cache CSVs.
        split: 'train' or 'validation'.

    Returns:
        Dict mapping image_id to OriginalURL.
    """
    # Try FiftyOne cache first
    fiftyone_paths = [
        Path.home() / "fiftyone" / "open-images-v7" / split / "metadata" / "image_ids.csv",
        cache_dir / f"{split}-image_ids.csv",
    ]

    for csv_path in fiftyone_paths:
        if csv_path.exists():
            index = {}
            with open(csv_path) as f:
                reader = csv.DictReader(f)
                for row in reader:
                    img_id = row.get("ImageID", "")
                    url = row.get("OriginalURL", "")
                    if img_id and url:
                        index[img_id] = url
            return index
    return {}


def load_oi_flickr_index(
    cache_dir: Path,
    split: str = "train",
) -> dict[str, dict[str, str]]:
    """Load Open Images image ID → Flickr URLs from cached CSVs.

    Returns both OriginalURL and Thumbnail300KURL for fallback.

    Args:
        cache_dir: Directory containing OI cache CSVs.
        split: 'train' or 'validation'.

    Returns:
        Dict mapping image_id to {"original": url, "thumb": url, "license": str}.
    """
    fiftyone_paths = [
        Path.home() / "fiftyone" / "open-images-v7" / split / "metadata" / "image_ids.csv",
        cache_dir / f"{split}-image_ids.csv",
    ]

    for csv_path in fiftyone_paths:
        if csv_path.exists():
            index: dict[str, dict[str, str]] = {}
            with open(csv_path) as f:
                reader = csv.DictReader(f)
                for row in reader:
                    img_id = row.get("ImageID", "")
                    original = row.get("OriginalURL", "")
                    thumb = row.get("Thumbnail300KURL", "")
                    license_str = row.get("License", "")
                    if img_id and original:
                        index[img_id] = {
                            "original": original,
                            "thumb": thumb or "",
                            "license": license_str or "",
                        }
            return index
    return {}


def load_oi_bbox_index(
    cache_dir: Path,
    target_mids: dict[str, str],
    split: str = "train",
) -> dict[str, list[dict]]:
    """Load Open Images bbox annotations for target classes.

    Args:
        cache_dir: Directory containing OI cache CSVs.
        target_mids: {mid: class_name} for target classes.
        split: 'train' or 'validation'.

    Returns:
        Dict mapping image_id to list of {class, mid, confidence, bbox}.
    """
    csv_name = f"{split}-annotations-bbox.csv"
    csv_path = cache_dir / csv_name
    if not csv_path.exists():
        return {}

    index: dict[str, list[dict]] = {}
    with open(csv_path) as f:
        reader = csv.DictReader(f)
        for row in reader:
            mid = row.get("LabelName", "")
            if mid not in target_mids:
                continue
            img_id = row.get("ImageID", "")
            conf = int(row.get("Confidence", "0"))
            if conf != 1:
                continue
            if img_id not in index:
                index[img_id] = []
            index[img_id].append({
                "class": target_mids[mid],
                "mid": mid,
                "confidence": conf,
                "bbox_normalized": [
                    float(row["XMin"]),
                    float(row["YMin"]),
                    float(row["XMax"]),
                    float(row["YMax"]),
                ],
            })
    return index


def _load_targeted_flickr_index(
    cache_dir: Path,
    needed_ids: set[str],
) -> dict[str, dict[str, str]]:
    """Load Flickr URLs only for needed image IDs.

    Much faster than loading the full 1.7M row CSV.

    Args:
        cache_dir: Directory containing OI cache CSVs.
        needed_ids: Set of image IDs to look up.

    Returns:
        Dict mapping image_id to {"original": url, "thumb": url}.
    """
    result: dict[str, dict[str, str]] = {}
    remaining = set(needed_ids)

    for split in ("train", "validation"):
        if not remaining:
            break
        csv_path = Path.home() / f"fiftyone/open-images-v7/{split}/metadata/image_ids.csv"
        if not csv_path.exists():
            csv_path = cache_dir / f"{split}-image_ids.csv"
        if not csv_path.exists():
            continue

        with open(csv_path) as f:
            reader = csv.DictReader(f)
            for row in reader:
                img_id = row.get("ImageID", "")
                if img_id in remaining:
                    original = row.get("OriginalURL", "")
                    thumb = row.get("Thumbnail300KURL", "")
                    if original:
                        result[img_id] = {"original": original, "thumb": thumb or ""}
                        remaining.discard(img_id)
                    if not remaining:
                        break

    return result


def download_image(
    url: str,
    dest: Path,
    timeout: int = 15,
    max_retries: int = 3,
    backoff_base: float = 10.0,
    backoff_cap: float = 60.0,
) -> tuple[bool, int, Optional[str]]:
    """Download a single image from URL with exponential backoff on 429.

    Returns (success, size_bytes, error).
    """
    for attempt in range(max_retries):
        try:
            req = Request(url, headers={
                "User-Agent": OI_USER_AGENT,
                "Accept": "image/webp,image/apng,image/*,*/*;q=0.8",
            })
            with urlopen(req, timeout=timeout) as response:
                data = response.read()
                if len(data) < 1000:
                    return False, 0, "too small"
                dest.write_bytes(data)
                return True, len(data), None
        except Exception as e:
            error_str = str(e)
            is_rate_limit = "429" in error_str
            if is_rate_limit and attempt < max_retries - 1:
                wait = min(backoff_base * (2 ** attempt), backoff_cap)
                time.sleep(wait)
                continue
            if is_rate_limit:
                return False, 0, "rate_limited"
            return False, 0, error_str[:100]
    return False, 0, "exhausted_retries"


def download_image_with_fallback(
    img_id: str,
    flickr_urls: Optional[dict[str, str]],
    dest: Path,
    timeout: int = 15,
) -> tuple[bool, int, Optional[str]]:
    """Download image trying Flickr original → Flickr thumb → GCS.

    Args:
        img_id: Open Images image ID.
        flickr_urls: {"original": url, "thumb": url} from FiftyOne cache, or None.
        dest: Destination path.
        timeout: Request timeout.

    Returns:
        (success, size_bytes, error).
    """
    # Strategy 1: Flickr original URL
    if flickr_urls and flickr_urls.get("original"):
        success, size, error = download_image(flickr_urls["original"], dest, timeout)
        if success:
            return True, size, None

    # Strategy 2: Flickr thumbnail URL
    if flickr_urls and flickr_urls.get("thumb"):
        success, size, error = download_image(flickr_urls["thumb"], dest, timeout)
        if success:
            return True, size, None

    # Strategy 3: GCS direct URL (may 403/404)
    gcs_url = f"https://storage.googleapis.com/openimages/v7/{img_id}.jpg"
    success, size, error = download_image(gcs_url, dest, timeout)
    if success:
        return True, size, None

    return False, 0, f"All sources failed for {img_id}"


def acquire_from_open_images(
    v2_dir: Path,
    v1_dir: Path,
    existing_image_ids: set[str],
    budget: Optional[AcquisitionBudget] = None,
    dry_run: bool = False,
    target_classes: Optional[set[str]] = None,
) -> AcquisitionReport:
    """Download candidate images from Open Images within budget.

    Args:
        v2_dir: V2 dataset directory.
        v1_dir: V1 dataset directory (for cache).
        existing_image_ids: Image IDs already in V1/V2 (skip these).
        budget: Download budget. Uses defaults if None.
        dry_run: If True, report what would be downloaded.

    Returns:
        AcquisitionReport with results.
    """
    if budget is None:
        budget = AcquisitionBudget()

    cache_dir = v1_dir / "cache"
    candidates_dir = v2_dir / "candidates" / "positive"
    candidates_dir.mkdir(parents=True, exist_ok=True)

    report = AcquisitionReport(budget=budget)

    # Load OI data
    print("Loading Open Images indices...")
    train_bboxes = load_oi_bbox_index(cache_dir, OI_CLASS_MIDS, "train")
    val_bboxes = load_oi_bbox_index(cache_dir, OI_CLASS_MIDS, "validation")

    # Merge: all image IDs with target class annotations
    all_candidates: dict[str, list[dict]] = {}
    for img_id, anns in train_bboxes.items():
        if img_id not in existing_image_ids:
            all_candidates[img_id] = anns
    for img_id, anns in val_bboxes.items():
        if img_id not in existing_image_ids and img_id not in all_candidates:
            all_candidates[img_id] = anns

    # Count per-class candidates
    class_candidates: dict[str, list[str]] = {}
    for img_id, anns in all_candidates.items():
        for ann in anns:
            cls = ann["class"]
            if cls not in class_candidates:
                class_candidates[cls] = []
            class_candidates[cls].append(img_id)

    for cls, goal in PER_CLASS_GOALS.items():
        avail = len(class_candidates.get(cls, []))
        print(f"  {cls}: {avail} candidates, goal={goal}")

    # Priority order for acquisition (M2.5G.3 — largest gaps first)
    priority_order = ["potato", "chicken", "broccoli", "egg", "carrot", "mushroom"]
    if target_classes:
        priority_order = [cls for cls in priority_order if cls in target_classes]
    per_class_counts: dict[str, int] = {cls: 0 for cls in priority_order}
    per_class_goals = {cls: PER_CLASS_GOALS[cls] for cls in priority_order}

    # Build download queue: prioritize classes with largest gaps
    download_queue: list[tuple[str, str]] = []  # (image_id, class)
    seen_ids: set[str] = set()

    for cls in priority_order:
        goal = per_class_goals[cls]
        candidates = class_candidates.get(cls, [])
        count = 0
        for img_id in candidates:
            if img_id not in seen_ids and count < goal:
                download_queue.append((img_id, cls))
                seen_ids.add(img_id)
                count += 1

    print(f"\nDownload queue: {len(download_queue)} images")
    if dry_run:
        print("DRY RUN - not downloading")
        for img_id, cls in download_queue[:10]:
            print(f"  Would download: {img_id} ({cls})")
        if len(download_queue) > 10:
            print(f"  ... and {len(download_queue) - 10} more")
        return report

    # Load targeted URL index (only for image IDs in download queue)
    needed_ids = {img_id for img_id, _ in download_queue}
    print(f"Loading URLs for {len(needed_ids)} needed images...")
    all_flickr = _load_targeted_flickr_index(cache_dir, needed_ids)
    print(f"  Flickr URLs found: {len(all_flickr)}")

    # Download
    print(f"\nDownloading (budget: {budget.max_images} images, {budget.max_attempts} attempts)...")
    for img_id, cls in download_queue:
        if budget.exhausted:
            print(f"Budget exhausted after {budget.attempts} attempts")
            break

        flickr = all_flickr.get(img_id)
        if not flickr:
            report.errors.append(f"No URL for {img_id}")
            budget.record_attempt(False)
            continue

        dest = candidates_dir / f"{img_id}.jpg"
        success, size, error = download_image_with_fallback(img_id, flickr, dest)
        budget.record_attempt(success, size)

        result = AcquisitionResult(
            image_id=img_id,
            success=success,
            error=error,
            size_bytes=size,
            class_label=cls,
        )
        report.results.append(result)

        if success:
            per_class_counts[cls] = per_class_counts.get(cls, 0) + 1
            print(f"  ✓ {img_id} ({cls}) - {size:,} bytes")
        else:
            report.errors.append(f"Download failed {img_id}: {error}")
            # Clean up failed file
            if dest.exists():
                dest.unlink()

        # Rate limiting (2s to avoid Flickr/GCS throttling)
        time.sleep(2.0)

    report.per_class_counts = per_class_counts

    # Save report
    report_path = v2_dir / "acquisition_report.json"
    with open(report_path, "w") as f:
        json.dump(report.to_dict(), f, indent=2)

    print(f"\nAcquisition complete:")
    print(f"  Downloaded: {budget.images_downloaded}")
    print(f"  Attempts: {budget.attempts}")
    print(f"  Bytes: {budget.bytes_downloaded:,}")
    print(f"  Per class: {per_class_counts}")

    return report


def register_candidate(
    v2_dir: Path,
    image_path: Path,
    class_id: int,
    source: str = "self",
    bbox: Optional[list[float]] = None,
    capture_session_id: Optional[str] = None,
) -> Optional[CanonicalAssetRecord]:
    """Register a single candidate image into the V2 pipeline.

    Creates asset record and annotation in candidates/positive/.

    Args:
        v2_dir: V2 dataset directory.
        image_path: Path to the image file.
        class_id: Canonical class ID (0-7).
        source: Source provider name.
        bbox: Normalized bounding box [x, y, w, h]. If None, uses full image.
        capture_session_id: Session ID for self-captured images.

    Returns:
        CanonicalAssetRecord if successful, None if validation fails.
    """
    if not image_path.exists():
        return None

    if class_id < 0 or class_id > 7:
        return None

    # Read and validate image
    try:
        img = Image.open(image_path)
        img.verify()
        img = Image.open(image_path)  # Re-open after verify
        width, height = img.size
    except Exception:
        return None

    if width < 32 or height < 32:
        return None

    # Compute hashes
    content_bytes = image_path.read_bytes()
    content_sha256 = hashlib.sha256(content_bytes).hexdigest()
    perceptual_hash = compute_phash(image_path)

    # Generate asset ID
    asset_id = compute_asset_id(source, image_path.stem, content_sha256)

    # Default bbox: full image
    if bbox is None:
        bbox = [0.0, 0.0, 1.0, 1.0]

    # Convert normalized bbox to COCO pixel-space
    x, y, w, h = bbox
    coco_bbox = [
        round(x * width),
        round(y * height),
        round(w * width),
        round(h * height),
    ]

    # Create annotation (COCO format)
    annotation = Annotation(
        category_id=class_id,
        bbox=coco_bbox,
        area=coco_bbox[2] * coco_bbox[3],
    )

    # Create provenance
    provenance = Provenance(
        image_id=asset_id,
        source_provider=source,
        source_asset_id=image_path.stem,
        source_url="",
        acquired_at=time.strftime("%Y-%m-%dT%H:%M:%SZ"),
        license_id="CC-BY-2.0" if source == "open_images_v7" else "unknown",
        license_name="Creative Commons Attribution 2.0" if source == "open_images_v7" else "Unknown",
        license_url="https://creativecommons.org/licenses/by/2.0/" if source == "open_images_v7" else "",
        license_recorded_at=time.strftime("%Y-%m-%dT%H:%M:%SZ"),
        redistribution_allowed=True if source == "open_images_v7" else False,
        derivative_allowed=True if source == "open_images_v7" else False,
        commercial_use_allowed=True if source == "open_images_v7" else False,
        usable_for_local_training=True if source == "open_images_v7" else False,
        redistributable_with_dataset=True if source == "open_images_v7" else False,
        domain="public",
        source_group_id=f"{source}:{image_path.stem}",
        domain_group_id=f"{source}:{image_path.stem}",
        content_sha256=content_sha256,
        perceptual_hash=perceptual_hash,
        capture_session_id=capture_session_id,
        negative_role=None,
        source_dataset_reported_license_id="CC-BY-2.0" if source == "open_images_v7" else None,
        asset_license_id=None,
    )

    # Create asset record
    asset = CanonicalAssetRecord(
        asset_id=asset_id,
        origin_dataset="open_images_v7" if source == "open_images_v7" else "self_captured",
        original_file_name=image_path.name,
        width=width,
        height=height,
        positive_or_negative="positive",
        class_ids=[class_id],
        annotation_count=1,
        annotations=[annotation],
        provenance=provenance,
        preferred_split=None,
        split_lock=False,
    )

    # Copy image to candidates
    dest = v2_dir / "candidates" / "positive" / image_path.name
    if not dest.exists():
        import shutil
        shutil.copy2(image_path, dest)

    return asset


def recover_excluded_images(
    v2_dir: Path,
    v1_dir: Path,
    audit_path: Path,
) -> dict:
    """Recover excluded V1 images into V2 candidates.

    Args:
        v2_dir: V2 dataset directory.
        v1_dir: V1 dataset directory.
        audit_path: Path to local_excluded_audit.json.

    Returns:
        Recovery report dict.
    """
    with open(audit_path) as f:
        audit = json.load(f)

    candidates_dir = v2_dir / "candidates" / "positive"
    candidates_dir.mkdir(parents=True, exist_ok=True)

    recovered = 0
    errors = []

    for img_record in audit["images"]:
        if img_record["classification"] != "RECOVERABLE_V2":
            continue

        img_id = img_record["image_id"]
        src = v1_dir / "images" / f"{img_id}.jpg"

        if not src.exists():
            errors.append(f"Missing source: {img_id}")
            continue

        # Register candidate
        asset = register_candidate(
            v2_dir=v2_dir,
            image_path=src,
            class_id=["bell_pepper", "broccoli", "carrot", "chicken", "egg", "mushroom", "potato", "tomato"].index(
                img_record["classes"][0]
            ) if img_record["classes"] else 0,
            source="open_images_v7",
        )

        if asset:
            recovered += 1
        else:
            errors.append(f"Registration failed: {img_id}")

    return {
        "total_in_audit": len(audit["images"]),
        "recoverable": len([i for i in audit["images"] if i["classification"] == "RECOVERABLE_V2"]),
        "recovered": recovered,
        "errors": errors,
    }
