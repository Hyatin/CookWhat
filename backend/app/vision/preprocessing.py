"""Image preprocessing — safe, reusable transforms before inference."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ExifTags

SUPPORTED_FORMATS = {".jpg", ".jpeg", ".png", ".webp"}
MAX_DIMENSION = 1024  # resize longest side to this before inference


def validate_format(path: Path) -> None:
    """Raise ValueError if the file format is unsupported."""
    ext = path.suffix.lower()
    if ext not in SUPPORTED_FORMATS:
        raise ValueError(
            f"Unsupported image format: {ext}. "
            f"Supported: {', '.join(sorted(SUPPORTED_FORMATS))}"
        )


def load_and_preprocess(path: Path, max_dim: int = MAX_DIMENSION) -> Image.Image:
    """Load an image, fix EXIF orientation, convert to RGB, resize if needed.

    Args:
        path: Path to the image file.
        max_dim: Maximum dimension (longest side) after resize.

    Returns:
        PIL Image in RGB mode, oriented and resized.

    Raises:
        FileNotFoundError: If path does not exist.
        ValueError: If format is unsupported or image is corrupt.
    """
    if not path.exists():
        raise FileNotFoundError(f"Image not found: {path}")

    validate_format(path)

    img = Image.open(path)

    # Fix EXIF orientation
    img = _fix_exif_orientation(img)

    # Convert to RGB (handles RGBA, P, L, etc.)
    if img.mode != "RGB":
        img = img.convert("RGB")

    # Resize longest side to max_dim, preserving aspect ratio
    w, h = img.size
    if max(w, h) > max_dim:
        scale = max_dim / max(w, h)
        new_w = int(w * scale)
        new_h = int(h * scale)
        img = img.resize((new_w, new_h), Image.LANCZOS)

    return img


def _fix_exif_orientation(img: Image.Image) -> Image.Image:
    """Apply EXIF orientation tag to produce a correctly oriented image."""
    try:
        exif = img._getexif()
        if exif is None:
            return img
        for tag, value in exif.items():
            if ExifTags.TAGS.get(tag) == "Orientation":
                if value == 3:
                    img = img.rotate(180, expand=True)
                elif value == 6:
                    img = img.rotate(270, expand=True)
                elif value == 8:
                    img = img.rotate(90, expand=True)
                break
    except (AttributeError, KeyError, IndexError):
        pass
    return img
