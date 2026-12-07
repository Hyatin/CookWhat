"""Shared limits and framing for browser-to-worker uploads."""
from fastapi import HTTPException

MAX_PHOTO = 8 * 1024 * 1024
MAX_BATCH = 16 * 1024 * 1024
MAX_FILES = 4


def photo_sizes(value):
    parts = value.split(",")
    if len(parts) > MAX_FILES or any(not part.isascii() or not part.isdecimal() or len(part) > 8 for part in parts):
        raise HTTPException(400, "invalid_photo_sizes")
    sizes = [int(part) for part in parts]
    if min(sizes) < 1:
        raise HTTPException(400, "invalid_photo_sizes")
    if max(sizes) > MAX_PHOTO or sum(sizes) > MAX_BATCH:
        raise HTTPException(413, "body_too_large")
    return sizes
