"""Bounded local readers for packaging text and barcode evidence."""
import io
import sqlite3
import subprocess

from .hybrid import gtin


def decode_barcodes(image):
    import cv2
    import numpy as np

    reader = cv2.barcode_BarcodeDetector()
    _, codes, _, _ = reader.detectAndDecodeWithType(np.asarray(image.convert("RGB")))
    return sorted({identifier for value in codes if (identifier := gtin(value))})


def read_text(image, executable="tesseract", languages="eng+nld+chi_sim"):
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    completed = subprocess.run(
        [executable, "stdin", "stdout", "-l", languages, "--psm", "11"],
        input=buffer.getvalue(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        timeout=4, check=True,
    )
    return completed.stdout[:8192].decode("utf-8", errors="replace")


class ProductIndex:
    """Read an independently maintained product-to-ingredient index in read-only mode."""
    def __init__(self, path):
        self.database_uri = path.resolve().as_uri() + "?mode=ro"

    def lookup(self, decoded):
        identifier = gtin(decoded)
        if identifier is None:
            return None
        from contextlib import closing

        with closing(sqlite3.connect(self.database_uri, uri=True)) as db:
            row = db.execute("SELECT ingredient_id FROM products WHERE gtin=? AND reviewed=1", (identifier,)).fetchone()
        return row[0] if row else None
