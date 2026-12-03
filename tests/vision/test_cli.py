"""Tests for the recognition CLI."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

SCRIPT = Path(__file__).resolve().parent.parent.parent / "scripts" / "recognize_ingredients.py"
PYTHON = sys.executable


def _run_cli(*args, check=True):
    """Run the CLI and return (stdout, stderr, returncode)."""
    result = subprocess.run(
        [PYTHON, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if check:
        assert result.returncode == 0, f"CLI failed:\nstdout: {result.stdout}\nstderr: {result.stderr}"
    return result.stdout, result.stderr, result.returncode


def _make_image(tmp_path, name="test.jpg", size=(200, 200)):
    p = tmp_path / name
    Image.new("RGB", size, (128, 128, 128)).save(p)
    return p


class TestCLIHelp:
    def test_help(self):
        result = subprocess.run(
            [PYTHON, str(SCRIPT), "--help"],
            capture_output=True, text=True,
        )
        assert result.returncode == 0
        assert "食材识别" in result.stdout


class TestCLIMockMode:
    def test_json_output(self, tmp_path):
        img = _make_image(tmp_path)
        stdout, _, _ = _run_cli(str(img), "--model", "mock", "--json")
        data = json.loads(stdout)
        assert "accepted_ingredient_ids" in data
        assert "detections" in data
        assert "total_ms" in data
        assert "model_id" in data
        assert data["model_id"] == "mock"

    def test_chinese_output(self, tmp_path):
        img = _make_image(tmp_path)
        stdout, _, _ = _run_cli(str(img), "--model", "mock")
        assert "识别结果" in stdout
        assert "mock" in stdout

    def test_nonexistent_file(self, tmp_path):
        _, stderr, rc = _run_cli(
            str(tmp_path / "nope.jpg"), "--model", "mock", check=False
        )
        assert rc != 0
        assert "不存在" in stderr or "not found" in stderr.lower()

    def test_unsupported_format(self, tmp_path):
        p = tmp_path / "test.gif"
        Image.new("RGB", (100, 100)).save(p)
        _, stderr, rc = _run_cli(str(p), "--model", "mock", check=False)
        assert rc != 0


class TestCLIOwlViTMode:
    """Tests that use the real OWL-ViT model (marked as slow)."""

    @pytest.mark.slow
    def test_json_output_owlvit(self, tmp_path):
        img = _make_image(tmp_path)
        stdout, _, _ = _run_cli(str(img), "--json")
        data = json.loads(stdout)
        assert data["model_id"] == "owlvit-base-patch32"
        assert "total_ms" in data

    @pytest.mark.slow
    def test_chinese_output_owlvit(self, tmp_path):
        img = _make_image(tmp_path)
        stdout, _, _ = _run_cli(str(img))
        assert "owlvit" in stdout.lower()
