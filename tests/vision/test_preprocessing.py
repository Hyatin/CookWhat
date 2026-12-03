"""Tests for image preprocessing."""

from pathlib import Path

import pytest
from PIL import Image

from backend.app.vision.preprocessing import (
    SUPPORTED_FORMATS,
    load_and_preprocess,
    validate_format,
)


class TestValidateFormat:
    def test_valid_jpg(self, tmp_path):
        p = tmp_path / "test.jpg"
        p.touch()
        validate_format(p)  # should not raise

    def test_valid_png(self, tmp_path):
        p = tmp_path / "test.png"
        p.touch()
        validate_format(p)

    def test_valid_webp(self, tmp_path):
        p = tmp_path / "test.webp"
        p.touch()
        validate_format(p)

    def test_invalid_format(self, tmp_path):
        p = tmp_path / "test.gif"
        p.touch()
        with pytest.raises(ValueError, match="Unsupported image format"):
            validate_format(p)

    def test_invalid_format_bmp(self, tmp_path):
        p = tmp_path / "test.bmp"
        p.touch()
        with pytest.raises(ValueError, match="Unsupported image format"):
            validate_format(p)


def _make_test_image(path: Path, size: tuple[int, int] = (200, 150), mode: str = "RGB"):
    """Create a test image file."""
    img = Image.new(mode, size, color=(128, 64, 32))
    img.save(path)


class TestLoadAndPreprocess:
    def test_load_rgb(self, tmp_path):
        p = tmp_path / "test.jpg"
        _make_test_image(p, (300, 200))
        img = load_and_preprocess(p)
        assert img.mode == "RGB"
        assert img.size == (300, 200)  # no resize needed (max=1024)

    def test_resize_large_image(self, tmp_path):
        p = tmp_path / "big.jpg"
        _make_test_image(p, (2000, 1500))
        img = load_and_preprocess(p, max_dim=1024)
        w, h = img.size
        assert max(w, h) == 1024
        assert w == pytest.approx(1024, abs=2)
        assert h == pytest.approx(768, abs=2)

    def test_convert_rgba(self, tmp_path):
        p = tmp_path / "rgba.png"
        _make_test_image(p, (100, 100), mode="RGBA")
        img = load_and_preprocess(p)
        assert img.mode == "RGB"

    def test_convert_palette(self, tmp_path):
        p = tmp_path / "pal.png"
        _make_test_image(p, (100, 100), mode="P")
        img = load_and_preprocess(p)
        assert img.mode == "RGB"

    def test_file_not_found(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            load_and_preprocess(tmp_path / "nonexistent.jpg")

    def test_unsupported_format(self, tmp_path):
        p = tmp_path / "test.gif"
        _make_test_image(p, (100, 100))
        with pytest.raises(ValueError, match="Unsupported"):
            load_and_preprocess(p)
