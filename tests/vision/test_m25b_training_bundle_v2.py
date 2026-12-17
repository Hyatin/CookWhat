"""Tests for M2.5B Training Bundle V2.

Validates that all execution blockers from M2.5 audit are fixed.
"""

import json
from pathlib import Path

import pytest

BUNDLE_DIR = Path("data/vision/fixed_detector/TRAINING_READY_V2")
YOLO_DIR = BUNDLE_DIR / "yolo_format"
COCO_DIR = BUNDLE_DIR / "coco_format"
SCRIPTS_DIR = BUNDLE_DIR / "scripts"

CLASSES = [
    "bell_pepper",
    "broccoli",
    "carrot",
    "chicken",
    "egg",
    "mushroom",
    "potato",
    "tomato",
]


@pytest.fixture
def coco_train():
    path = COCO_DIR / "annotations" / "instances_train.json"
    if path.exists():
        with open(path) as f:
            return json.load(f)
    return None


@pytest.fixture
def coco_dev():
    path = COCO_DIR / "annotations" / "instances_dev.json"
    if path.exists():
        with open(path) as f:
            return json.load(f)
    return None


class TestBundleStructure:
    """Test bundle file structure."""

    def test_bundle_exists(self):
        assert BUNDLE_DIR.exists()

    def test_readme_exists(self):
        assert (BUNDLE_DIR / "README.md").exists()

    def test_scripts_dir_exists(self):
        assert SCRIPTS_DIR.exists()

    def test_yolo_dir_exists(self):
        assert YOLO_DIR.exists()

    def test_coco_dir_exists(self):
        assert COCO_DIR.exists()


class TestYOLOXReadiness:
    """Test YOLOX-specific requirements."""

    def test_custom_exp_exists(self):
        """YOLOX custom Exp file must exist."""
        assert (SCRIPTS_DIR / "cookwhat_yolox_nano.py").exists()

    def test_custom_exp_content(self):
        """Exp file must have num_classes=8 and class_names."""
        content = (SCRIPTS_DIR / "cookwhat_yolox_nano.py").read_text()
        assert "num_classes = 8" in content
        assert "class_names" in content
        assert "bell_pepper" in content

    def test_no_unsupported_dataset_flag(self):
        """Training script must not use --dataset flag."""
        content = (SCRIPTS_DIR / "train_yolox_nano_v2.sh").read_text()
        assert "--dataset" not in content

    def test_sanity_mode_exists(self):
        """Script must support --sanity mode."""
        content = (SCRIPTS_DIR / "train_yolox_nano_v2.sh").read_text()
        assert "--sanity" in content
        assert "SANITY CHECK" in content

    def test_tiny_overfit_mode_exists(self):
        """Script must support --tiny-overfit mode."""
        content = (SCRIPTS_DIR / "train_yolox_nano_v2.sh").read_text()
        assert "--tiny-overfit" in content

    def test_sanity_does_not_train(self):
        """Sanity mode must not run full training."""
        content = (SCRIPTS_DIR / "train_yolox_nano_v2.sh").read_text()
        # Find sanity section and verify no train command
        lines = content.split("\n")
        in_sanity = False
        for line in lines:
            if "=== SANITY CHECK ===" in line:
                in_sanity = True
            elif "=== SANITY CHECK PASSED ===" in line:
                in_sanity = False
            elif in_sanity and "yolox.tools.train" in line:
                # Check if it's actually a command (not in echo/print)
                stripped = line.strip()
                if not stripped.startswith("#") and not stripped.startswith("echo") and not stripped.startswith("print"):
                    pytest.fail("Sanity mode contains train command")

    def test_yolox_source_install(self):
        """README must specify YOLOX source installation."""
        readme = (BUNDLE_DIR / "README.md").read_text()
        assert "git clone" in readme
        assert "v0.3.0" in readme


class TestNanoDetReadiness:
    """Test NanoDet-specific requirements."""

    def test_config_exists(self):
        """NanoDet config must exist."""
        assert (SCRIPTS_DIR / "cookwhat_nanodet_plus.yml").exists()

    def test_config_has_required_fields(self):
        """Config must have all required fields."""
        import yaml
        with open(SCRIPTS_DIR / "cookwhat_nanodet_plus.yml") as f:
            cfg = yaml.safe_load(f)

        assert "model" in cfg
        assert "data" in cfg
        assert "device" in cfg
        assert "schedule" in cfg
        assert "evaluator" in cfg
        assert "log" in cfg
        assert "class_names" in cfg

    def test_config_num_classes(self):
        """Config must have num_classes=8."""
        import yaml
        with open(SCRIPTS_DIR / "cookwhat_nanodet_plus.yml") as f:
            cfg = yaml.safe_load(f)

        assert cfg["model"]["arch"]["head"]["num_classes"] == 8

    def test_config_uses_coco_dataset(self):
        """Config must use CocoDataset (not YoloDataset with wrong paths)."""
        import yaml
        with open(SCRIPTS_DIR / "cookwhat_nanodet_plus.yml") as f:
            cfg = yaml.safe_load(f)

        assert cfg["data"]["train"]["name"] == "CocoDataset"
        assert cfg["data"]["val"]["name"] == "CocoDataset"
        assert "instances_train.json" in cfg["data"]["train"]["ann_path"]
        assert "instances_dev.json" in cfg["data"]["val"]["ann_path"]

    def test_sanity_mode_exists(self):
        """Script must support --sanity mode."""
        content = (SCRIPTS_DIR / "train_nanodet_plus_v2.sh").read_text()
        assert "--sanity" in content
        assert "SANITY CHECK" in content

    def test_tiny_overfit_mode_exists(self):
        """Script must support --tiny-overfit mode."""
        content = (SCRIPTS_DIR / "train_nanodet_plus_v2.sh").read_text()
        assert "--tiny-overfit" in content

    def test_nanodet_source_install(self):
        """README must specify NanoDet source installation."""
        readme = (BUNDLE_DIR / "README.md").read_text()
        assert "git clone" in readme
        assert "v1.0.0-alpha-1" in readme


class TestCOCOAnnotations:
    """Test COCO JSON annotations."""

    def test_train_annotations_exist(self):
        assert (COCO_DIR / "annotations" / "instances_train.json").exists()

    def test_dev_annotations_exist(self):
        assert (COCO_DIR / "annotations" / "instances_dev.json").exists()

    def test_train_has_images(self, coco_train):
        assert coco_train is not None
        assert len(coco_train["images"]) > 0

    def test_dev_has_images(self, coco_dev):
        assert coco_dev is not None
        assert len(coco_dev["images"]) > 0

    def test_categories_match_classes(self, coco_train):
        assert coco_train is not None
        cats = {c["id"]: c["name"] for c in coco_train["categories"]}
        assert len(cats) == 8
        for i, name in enumerate(CLASSES):
            assert cats[i] == name

    def test_annotations_have_required_fields(self, coco_train):
        assert coco_train is not None
        for ann in coco_train["annotations"][:10]:
            assert "id" in ann
            assert "image_id" in ann
            assert "category_id" in ann
            assert "bbox" in ann
            assert "area" in ann
            assert "iscrowd" in ann

    def test_bbox_format_xywh(self, coco_train):
        """COCO bbox must be [x, y, width, height]."""
        assert coco_train is not None
        for ann in coco_train["annotations"][:10]:
            bbox = ann["bbox"]
            assert len(bbox) == 4
            x, y, w, h = bbox
            assert w > 0
            assert h > 0


class TestYOLOCOCOConsistency:
    """Test that YOLO and COCO annotations are equivalent."""

    def test_image_count_match(self, coco_train):
        """YOLO and COCO must have same number of images."""
        yolo_train = list((YOLO_DIR / "images" / "train").glob("*.jpg"))
        assert coco_train is not None
        assert len(yolo_train) == len(coco_train["images"])

    def test_annotation_count_match(self, coco_train):
        """YOLO and COCO must have same number of annotations."""
        # Count YOLO annotations
        yolo_count = 0
        for label_file in (YOLO_DIR / "labels" / "train").glob("*.txt"):
            with open(label_file) as f:
                yolo_count += sum(1 for line in f if line.strip())

        assert coco_train is not None
        assert yolo_count == len(coco_train["annotations"])

    def test_class_distribution_match(self, coco_train):
        """Class distribution must match between YOLO and COCO."""
        from collections import Counter

        # Count in YOLO
        yolo_counts = Counter()
        for label_file in (YOLO_DIR / "labels" / "train").glob("*.txt"):
            with open(label_file) as f:
                for line in f:
                    if line.strip():
                        cls_id = int(line.strip().split()[0])
                        yolo_counts[cls_id] += 1

        # Count in COCO
        coco_counts = Counter()
        assert coco_train is not None
        for ann in coco_train["annotations"]:
            coco_counts[ann["category_id"]] += 1

        assert yolo_counts == coco_counts


class TestClassMapConsistency:
    """Test that class map is consistent across all files."""

    def test_dataset_yaml_classes(self):
        """dataset.yaml must have correct class mapping."""
        import yaml
        with open(YOLO_DIR / "dataset.yaml") as f:
            cfg = yaml.safe_load(f)

        assert cfg["nc"] == 8
        for i, name in enumerate(CLASSES):
            assert cfg["names"][i] == name

    def test_exp_classes(self):
        """YOLOX Exp must have correct class names."""
        content = (SCRIPTS_DIR / "cookwhat_yolox_nano.py").read_text()
        for cls in CLASSES:
            assert f'"{cls}"' in content

    def test_nanodet_classes(self):
        """NanoDet config must have correct class names."""
        import yaml
        with open(SCRIPTS_DIR / "cookwhat_nanodet_plus.yml") as f:
            cfg = yaml.safe_load(f)

        assert cfg["class_names"] == CLASSES


class TestBundlePortability:
    """Test that bundle has no hardcoded paths."""

    def test_no_home_paths_in_scripts(self):
        """No /home/ or ~/ paths in scripts."""
        for script in SCRIPTS_DIR.glob("*.sh"):
            content = script.read_text()
            assert "/home/" not in content, f"{script.name} contains /home/"
            assert "~/CookWhat" not in content, f"{script.name} contains ~/CookWhat"

    def test_no_absolute_paths_in_config(self):
        """No absolute paths in config files."""
        for config in SCRIPTS_DIR.glob("*.yml"):
            content = config.read_text()
            assert "/home/" not in content
            assert "/Users/" not in content

    def test_dataset_yaml_relative_path(self):
        """dataset.yaml must use relative path."""
        import yaml
        with open(YOLO_DIR / "dataset.yaml") as f:
            cfg = yaml.safe_load(f)

        assert cfg["path"] == "."


class TestDependencyPinning:
    """Test that dependencies are pinned."""

    def test_requirements_yolox_exists(self):
        assert (SCRIPTS_DIR / "requirements-yolox.txt").exists()

    def test_requirements_nanodet_exists(self):
        assert (SCRIPTS_DIR / "requirements-nanodet.txt").exists()

    def test_yolox_requirements_pinned(self):
        content = (SCRIPTS_DIR / "requirements-yolox.txt").read_text()
        assert "torch==2.0.1+cu118" in content
        assert "torchvision==0.15.2+cu118" in content

    def test_nanodet_requirements_pinned(self):
        content = (SCRIPTS_DIR / "requirements-nanodet.txt").read_text()
        assert "torch==2.0.1+cu118" in content
        assert "torchvision==0.15.2+cu118" in content


class TestDatasetAccounting:
    """Test dataset acquisition vs final numbers."""

    def test_dataset_counts_documented(self):
        """README must document 254 acquired vs final counts."""
        readme = (BUNDLE_DIR / "README.md").read_text()
        assert "254" in readme  # acquired
        assert "183" in readme  # train
        assert "44" in readme   # dev

    def test_exclusion_reason_documented(self):
        """README must document why images were excluded."""
        readme = (BUNDLE_DIR / "README.md").read_text()
        assert "depiction" in readme.lower() or "filter" in readme.lower()
