"""Self-capture workflow for CookWhat-domain images.

Defines the contract for user-captured ingredient photos:
- Capture session management
- Image validation and registration
- Annotation workflow
- Quality checks for self-captured images
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from PIL import Image

from .hashing import compute_sha256, compute_phash
from .models import (
    CanonicalAssetRecord, Provenance, Annotation,
    ProvenanceStatus, LicenseStatus, compute_asset_id,
)

# Canonical classes
CLASSES = ["bell_pepper", "broccoli", "carrot", "chicken", "egg", "mushroom", "potato", "tomato"]
CLASS_TO_IDX = {c: i for i, c in enumerate(CLASSES)}


@dataclass
class CaptureSession:
    """A self-capture session (one physical scene/arrangement).

    All images from the same session share capture_session_id.
    Same scene = same session, even with different cameras/angles.
    """
    session_id: str
    created_at: str
    description: str = ""
    camera: str = ""
    location: str = ""
    images: list[str] = field(default_factory=list)  # image_ids

    def to_dict(self) -> dict:
        return {
            "session_id": self.session_id,
            "created_at": self.created_at,
            "description": self.description,
            "camera": self.camera,
            "location": self.location,
            "images": self.images,
        }

    @classmethod
    def from_dict(cls, d: dict) -> CaptureSession:
        return cls(**d)


@dataclass
class SelfCaptureAnnotation:
    """User-provided annotation for a self-captured image."""
    image_id: str
    class_id: int
    class_name: str
    bbox: list[float]  # [x, y, width, height] normalized [0, 1]
    notes: str = ""

    def to_dict(self) -> dict:
        return {
            "image_id": self.image_id,
            "class_id": self.class_id,
            "class_name": self.class_name,
            "bbox": self.bbox,
            "notes": self.notes,
        }


@dataclass
class CaptureQualityCheck:
    """Quality check result for a self-captured image."""
    image_id: str
    passed: bool
    width: int = 0
    height: int = 0
    file_size: int = 0
    issues: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "image_id": self.image_id,
            "passed": self.passed,
            "width": self.width,
            "height": self.height,
            "file_size": self.file_size,
            "issues": self.issues,
        }


def validate_captured_image(image_path: Path) -> CaptureQualityCheck:
    """Validate a self-captured image meets quality requirements.

    Requirements:
    - File exists and is readable
    - Valid JPEG/PNG
    - Minimum 320x320 pixels
    - Maximum 4096x4096 pixels
    - File size < 20MB
    - Not corrupted

    Returns CaptureQualityCheck with results.
    """
    image_id = image_path.stem
    issues = []

    if not image_path.exists():
        return CaptureQualityCheck(image_id=image_id, passed=False, issues=["File not found"])

    file_size = image_path.stat().st_size
    if file_size > 20_000_000:
        issues.append(f"File too large: {file_size:,} bytes (max 20MB)")

    if file_size < 1000:
        issues.append(f"File too small: {file_size:,} bytes")

    try:
        img = Image.open(image_path)
        img.verify()
        img = Image.open(image_path)
        width, height = img.size
    except Exception as e:
        return CaptureQualityCheck(
            image_id=image_id,
            passed=False,
            file_size=file_size,
            issues=[f"Invalid image: {e}"],
        )

    if width < 320 or height < 320:
        issues.append(f"Too small: {width}x{height} (min 320x320)")

    if width > 4096 or height > 4096:
        issues.append(f"Too large: {width}x{height} (max 4096x4096)")

    return CaptureQualityCheck(
        image_id=image_id,
        passed=len(issues) == 0,
        width=width,
        height=height,
        file_size=file_size,
        issues=issues,
    )


def register_self_captured(
    v2_dir: Path,
    image_path: Path,
    class_id: int,
    bbox: list[float],
    capture_session_id: str,
    notes: str = "",
) -> Optional[CanonicalAssetRecord]:
    """Register a self-captured image into the V2 pipeline.

    Args:
        v2_dir: V2 dataset directory.
        image_path: Path to the captured image.
        class_id: Canonical class ID (0-7).
        bbox: Normalized bounding box [x, y, w, h].
        capture_session_id: Session ID for this capture.
        notes: Optional annotation notes.

    Returns:
        CanonicalAssetRecord if successful, None if validation fails.
    """
    # Validate image
    qc = validate_captured_image(image_path)
    if not qc.passed:
        return None

    if class_id < 0 or class_id > 7:
        return None

    # Read image
    img = Image.open(image_path)
    width, height = img.size

    # Compute hashes
    content_bytes = image_path.read_bytes()
    content_sha256 = hashlib.sha256(content_bytes).hexdigest()
    perceptual_hash = compute_phash(image_path)

    # Generate asset ID
    asset_id = compute_asset_id("self", image_path.stem, content_sha256)

    # Convert normalized bbox to COCO pixel-space
    x, y, w, h = bbox
    coco_bbox = [
        round(x * width),
        round(y * height),
        round(w * width),
        round(h * height),
    ]

    # Create annotation
    annotation = Annotation(
        category_id=class_id,
        bbox=coco_bbox,
        area=coco_bbox[2] * coco_bbox[3],
    )

    # Create provenance
    provenance = Provenance(
        image_id=image_path.stem,
        source_provider="self",
        source_asset_id=image_path.stem,
        source_url="",
        acquired_at=time.strftime("%Y-%m-%dT%H:%M:%SZ"),
        license_id="CC-BY-4.0",  # User grants CC-BY-4.0 for self-captured
        license_name="Creative Commons Attribution 4.0",
        license_url="https://creativecommons.org/licenses/by/4.0/",
        license_recorded_at=time.strftime("%Y-%m-%dT%H:%M:%SZ"),
        redistribution_allowed=True,
        derivative_allowed=True,
        commercial_use_allowed=True,
        usable_for_local_training=True,
        redistributable_with_dataset=True,
        domain="cookwhat",
        source_group_id=f"self:{capture_session_id}",
        domain_group_id=capture_session_id,
        content_sha256=content_sha256,
        perceptual_hash=perceptual_hash,
        capture_session_id=capture_session_id,
        negative_role=None,
        provenance_status=ProvenanceStatus.COMPLETE.value,
        license_status=LicenseStatus.VERIFIED.value,
        source_dataset_reported_license_id=None,
        asset_license_id="CC-BY-4.0",
        notes=notes or "Self-captured for CookWhat",
    )

    # Create asset record
    asset = CanonicalAssetRecord(
        asset_id=asset_id,
        origin_dataset="self_captured",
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

    # Copy to candidates
    candidates_dir = v2_dir / "candidates" / "positive"
    candidates_dir.mkdir(parents=True, exist_ok=True)
    dest = candidates_dir / image_path.name
    if not dest.exists():
        import shutil
        shutil.copy2(image_path, dest)

    return asset


def create_capture_session(
    session_id: str,
    description: str = "",
    camera: str = "",
    location: str = "",
) -> CaptureSession:
    """Create a new capture session."""
    return CaptureSession(
        session_id=session_id,
        created_at=time.strftime("%Y-%m-%dT%H:%M:%SZ"),
        description=description,
        camera=camera,
        location=location,
    )


def save_capture_session(session: CaptureSession, path: Path) -> None:
    """Save capture session to JSON."""
    with open(path, "w") as f:
        json.dump(session.to_dict(), f, indent=2)


def load_capture_session(path: Path) -> CaptureSession:
    """Load capture session from JSON."""
    with open(path) as f:
        return CaptureSession.from_dict(json.load(f))
