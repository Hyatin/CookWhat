"""SHA-256 and perceptual hashing for V2 dataset pipeline.

Uses only Pillow + stdlib. No external dependencies.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from PIL import Image


def compute_sha256(file_path: Path) -> str:
    """Compute SHA-256 hash of a file."""
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def compute_phash(image_path: Path, hash_size: int = 8) -> str:
    """Compute 64-bit perceptual hash (pHash) of an image.

    Algorithm:
    1. Convert to grayscale
    2. Resize to (hash_size+1) x hash_size using area interpolation
    3. Compute DCT-like hash via row/column differences
    4. Threshold by median to produce 64-bit binary hash
    5. Return as 16-character hex string

    Deterministic: same image always produces same hash.
    """
    img = Image.open(image_path).convert("L")
    # Resize to (hash_size+1) x hash_size
    img = img.resize((hash_size + 1, hash_size), Image.Resampling.LANCZOS)
    pixels = list(img.getdata())

    # Build difference hash: compare adjacent pixels
    bits = []
    for row in range(hash_size):
        for col in range(hash_size):
            idx = row * (hash_size + 1) + col
            bits.append(pixels[idx] < pixels[idx + 1])

    # Convert to hex
    value = 0
    for bit in bits:
        value = (value << 1) | int(bit)
    return format(value, f"0{hash_size * hash_size // 4}x")


def hamming_distance(hash1: str, hash2: str) -> int:
    """Compute Hamming distance between two hex hash strings."""
    if len(hash1) != len(hash2):
        raise ValueError(f"Hash length mismatch: {len(hash1)} vs {len(hash2)}")
    v1 = int(hash1, 16)
    v2 = int(hash2, 16)
    xor = v1 ^ v2
    return bin(xor).count("1")


def is_near_duplicate(hash1: str, hash2: str, threshold: int = 6) -> bool:
    """Check if two images are perceptual near-duplicates."""
    return hamming_distance(hash1, hash2) <= threshold
