"""Canonical asset record and related types for V2 dataset pipeline."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, asdict
from enum import Enum
from pathlib import Path
from typing import Optional


class ProvenanceStatus(str, Enum):
    COMPLETE = "complete"
    LEGACY_UNVERIFIED = "legacy_unverified"
    QUARANTINED = "quarantined"


class LicenseStatus(str, Enum):
    VERIFIED = "verified"
    UNKNOWN_LEGACY = "unknown_legacy"
    QUARANTINED = "quarantined"


class NegativeRole(str, Enum):
    CALIBRATION_ONLY = "calibration_only"
    EVALUATION_NEGATIVE = "evaluation_negative"
    TRAIN_NEGATIVE = "train_negative"


class SplitName(str, Enum):
    TRAIN = "train"
    DEV = "dev"


class QuarantineReason(str, Enum):
    MISSING_LICENSE = "missing_license"
    UNKNOWN_LICENSE = "unknown_license"
    INVALID_IMAGE = "invalid_image"
    EXACT_DUPLICATE = "exact_duplicate"
    MISSING_PROVENANCE = "missing_provenance"
    FORMAT_ERROR = "format_error"


@dataclass
class Annotation:
    """Single COCO-format annotation."""
    category_id: int
    bbox: list[float]  # [x, y, width, height] in COCO pixel-space
    area: float = 0.0


@dataclass
class Provenance:
    """Provenance and license metadata for an asset."""
    image_id: str
    source_provider: str
    source_asset_id: str
    source_url: str
    acquired_at: str  # ISO 8601
    license_id: str
    license_name: str
    license_url: str
    license_recorded_at: str
    redistribution_allowed: bool
    derivative_allowed: bool
    commercial_use_allowed: bool
    usable_for_local_training: bool
    redistributable_with_dataset: bool
    domain: str  # "public" or "cookwhat"
    source_group_id: str
    domain_group_id: str
    content_sha256: str
    perceptual_hash: str
    # Optional
    source_page_url: Optional[str] = None
    author: Optional[str] = None
    creator: Optional[str] = None
    capture_session_id: Optional[str] = None
    negative_role: Optional[str] = None
    derived_from_asset_id: Optional[str] = None
    notes: Optional[str] = None
    # Legacy states
    provenance_status: str = "complete"
    license_status: str = "verified"
    # Dataset-level reported license (distinct from per-asset verified license)
    source_dataset_reported_license_id: Optional[str] = None
    # Per-asset license (null when not individually verified)
    asset_license_id: Optional[str] = None


@dataclass
class CanonicalAssetRecord:
    """Stable canonical record for a V2 candidate asset.

    asset_id is deterministic: derived from source_provider + source_asset_id + content_sha256.
    """
    asset_id: str
    origin_dataset: str
    original_file_name: str
    candidate_path: Optional[str] = None
    published_path: Optional[str] = None

    width: int = 0
    height: int = 0

    positive_or_negative: str = "positive"  # "positive" or "negative"

    class_ids: list[int] = field(default_factory=list)
    annotation_count: int = 0
    annotations: list[Annotation] = field(default_factory=list)

    derived_from_asset_id: Optional[str] = None
    preferred_split: Optional[str] = None  # "train", "dev", or None
    split_lock: bool = False

    provenance: Optional[Provenance] = None
    group_id: Optional[str] = None  # Assigned during grouping phase

    def to_dict(self) -> dict:
        d = asdict(self)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> CanonicalAssetRecord:
        if "annotations" in d and d["annotations"]:
            d["annotations"] = [Annotation(**a) for a in d["annotations"]]
        if "provenance" in d and d["provenance"]:
            d["provenance"] = Provenance(**d["provenance"])
        return cls(**d)


def compute_asset_id(source_provider: str, source_asset_id: str, content_sha256: str) -> str:
    """Deterministic asset ID from stable inputs.

    Uses first 16 hex chars of SHA-256(provider + asset_id + content_hash).
    """
    raw = f"{source_provider}:{source_asset_id}:{content_sha256}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def compute_content_sha256(file_path: Path) -> str:
    """Compute SHA-256 of a file."""
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def load_asset_manifest(manifest_path: Path) -> list[CanonicalAssetRecord]:
    """Load asset manifest from JSON."""
    with open(manifest_path) as f:
        data = json.load(f)
    return [CanonicalAssetRecord.from_dict(d) for d in data]


def save_asset_manifest(assets: list[CanonicalAssetRecord], manifest_path: Path) -> None:
    """Save asset manifest to JSON."""
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    with open(manifest_path, "w") as f:
        json.dump([a.to_dict() for a in assets], f, indent=2)
