"""Tests for M2.5C GPU Execution Patch.

Validates patch structure, environment isolation, sanity semantics,
tiny-overfit consistency, checksum handling, and portability.
"""

import json
import re
import stat
from pathlib import Path

import pytest

PATCH_DIR = Path("data/vision/fixed_detector/TRAINING_READY_V2_PATCH")
BUNDLE_DIR = Path("data/vision/fixed_detector/TRAINING_READY_V2")
SCRIPTS_DIR = PATCH_DIR / "scripts"
MANIFEST_PATH = PATCH_DIR / "EXECUTION_MANIFEST.json"


@pytest.fixture
def manifest():
    with open(MANIFEST_PATH) as f:
        return json.load(f)


class TestPatchStructure:
    """Test patch directory structure."""

    def test_patch_dir_exists(self):
        assert PATCH_DIR.exists()

    def test_readme_addendum_exists(self):
        assert (PATCH_DIR / "README_ADDENDUM.md").exists()

    def test_manifest_exists(self):
        assert MANIFEST_PATH.exists()

    def test_apply_script_exists(self):
        assert (PATCH_DIR / "apply_patch.sh").exists()

    def test_scripts_dir_exists(self):
        assert SCRIPTS_DIR.exists()

    def test_setup_yolox_env_exists(self):
        assert (SCRIPTS_DIR / "setup_yolox_env.sh").exists()

    def test_setup_nanodet_env_exists(self):
        assert (SCRIPTS_DIR / "setup_nanodet_env.sh").exists()

    def test_generate_tiny_split_exists(self):
        assert (SCRIPTS_DIR / "generate_tiny_split.py").exists()

    def test_train_yolox_v3_exists(self):
        assert (SCRIPTS_DIR / "train_yolox_nano_v3.sh").exists()

    def test_train_nanodet_v3_exists(self):
        assert (SCRIPTS_DIR / "train_nanodet_plus_v3.sh").exists()

    def test_scripts_are_executable(self):
        for script in ["apply_patch.sh", "setup_yolox_env.sh", "setup_nanodet_env.sh",
                        "train_yolox_nano_v3.sh", "train_nanodet_plus_v3.sh"]:
            path = SCRIPTS_DIR / script if script != "apply_patch.sh" else PATCH_DIR / script
            assert path.stat().st_mode & stat.S_IXUSR, f"{script} not executable"


class TestNoSystemPython:
    """Test that scripts don't use system Python 3.12."""

    def test_setup_yolox_requires_conda(self):
        content = (SCRIPTS_DIR / "setup_yolox_env.sh").read_text()
        assert "conda create" in content
        assert "python=3.10" in content

    def test_setup_nanodet_requires_conda(self):
        content = (SCRIPTS_DIR / "setup_nanodet_env.sh").read_text()
        assert "conda create" in content
        assert "python=3.10" in content

    def test_no_system_pip_install(self):
        """Scripts should not use bare 'pip install' without conda env."""
        for script_name in ["setup_yolox_env.sh", "setup_nanodet_env.sh"]:
            content = (SCRIPTS_DIR / script_name).read_text()
            # pip install should only appear after conda activate
            lines = content.split("\n")
            in_conda_env = False
            for line in lines:
                if "conda activate" in line:
                    in_conda_env = True
                if "pip install" in line and not line.strip().startswith("#"):
                    assert in_conda_env, f"pip install before conda activate in {script_name}"


class TestEnvironmentIsolation:
    """Test that YOLOX and NanoDet use separate environments."""

    def test_yolox_env_name(self):
        content = (SCRIPTS_DIR / "setup_yolox_env.sh").read_text()
        assert 'ENV_NAME="cookwhat-yolox"' in content

    def test_nanodet_env_name(self):
        content = (SCRIPTS_DIR / "setup_nanodet_env.sh").read_text()
        assert 'ENV_NAME="cookwhat-nanodet"' in content

    def test_different_pytorch_versions(self):
        """YOLOX uses torch 2.0.1, NanoDet uses torch 1.13.1."""
        yolox = (SCRIPTS_DIR / "setup_yolox_env.sh").read_text()
        nanodet = (SCRIPTS_DIR / "setup_nanodet_env.sh").read_text()
        assert "torch==2.0.1+cu118" in yolox
        assert "torch==1.13.1+cu117" in nanodet

    def test_nanodet_torch_below_2(self):
        """NanoDet requires torch<2."""
        content = (SCRIPTS_DIR / "setup_nanodet_env.sh").read_text()
        assert "torch==1.13.1" in content


class TestFrameworkCompatibility:
    """Test PyTorch versions are framework-compatible."""

    def test_yolox_torch_compatible(self):
        """YOLOX v0.3.0 requires torch>=1.7."""
        content = (SCRIPTS_DIR / "setup_yolox_env.sh").read_text()
        assert "torch==2.0.1+cu118" in content

    def test_nanodet_torch_compatible(self):
        """NanoDet alpha-1 requires torch>=1.7."""
        content = (SCRIPTS_DIR / "setup_nanodet_env.sh").read_text()
        assert "torch==1.13.1+cu117" in content

    def test_manifest_torch_versions(self, manifest):
        assert manifest["environments"]["cookwhat-yolox"]["torch"] == "2.0.1+cu118"
        assert manifest["environments"]["cookwhat-nanodet"]["torch"] == "1.13.1+cu117"


class TestRepoIntegrity:
    """Test repo checkout integrity checks."""

    def test_yolox_sha_pinned(self, manifest):
        sha = manifest["frameworks"]["YOLOX"]["commit_sha"]
        assert len(sha) == 40  # Full SHA

    def test_nanodet_sha_pinned(self, manifest):
        sha = manifest["frameworks"]["NanoDet"]["commit_sha"]
        assert len(sha) == 40

    def test_yolox_sha_in_setup(self):
        content = (SCRIPTS_DIR / "setup_yolox_env.sh").read_text()
        assert "419778480ab6ec0590e5d3831b3afb3b46ab2aa3" in content

    def test_nanodet_sha_in_setup(self):
        content = (SCRIPTS_DIR / "setup_nanodet_env.sh").read_text()
        assert "08bad3294608953b1e1a8aacc50f67336420a435" in content

    def test_yolox_remote_check(self):
        content = (SCRIPTS_DIR / "setup_yolox_env.sh").read_text()
        assert "git remote get-url origin" in content

    def test_nanodet_remote_check(self):
        content = (SCRIPTS_DIR / "setup_nanodet_env.sh").read_text()
        assert "git remote get-url origin" in content

    def test_dirty_repo_check(self):
        content = (SCRIPTS_DIR / "setup_yolox_env.sh").read_text()
        assert "git status --porcelain" in content

    def test_sha_mismatch_fails(self):
        content = (SCRIPTS_DIR / "setup_yolox_env.sh").read_text()
        assert "exit 1" in content  # Should fail on SHA mismatch


class TestWorkspaceSetup:
    """Test YOLOX workspace directory creation."""

    def test_yolox_exps_dir_created(self):
        content = (SCRIPTS_DIR / "train_yolox_nano_v3.sh").read_text()
        assert 'mkdir -p "$YOLOX_WORKDIR/exps"' in content

    def test_yolox_datasets_dir_created(self):
        content = (SCRIPTS_DIR / "train_yolox_nano_v3.sh").read_text()
        assert 'mkdir -p "$YOLOX_WORKDIR/datasets"' in content

    def test_yolox_weights_dir_created(self):
        content = (SCRIPTS_DIR / "train_yolox_nano_v3.sh").read_text()
        assert 'mkdir -p "$YOLOX_WORKDIR/weights"' in content

    def test_nanodet_config_dir_created(self):
        content = (SCRIPTS_DIR / "train_nanodet_plus_v3.sh").read_text()
        assert 'mkdir -p "$NANODET_WORKDIR/config"' in content


class TestSanitySemantics:
    """Test sanity checks use real CUDA training forward/backward."""

    def test_yolox_no_no_grad_in_sanity(self):
        """Sanity must NOT use no_grad for backward pass."""
        content = (SCRIPTS_DIR / "train_yolox_nano_v3.sh").read_text()
        # Extract the sanity python block
        sanity_start = content.find("=== SANITY CHECK ===")
        sanity_end = content.find("=== SANITY CHECK PASSED ===")
        sanity_block = content[sanity_start:sanity_end]
        assert "torch.no_grad" not in sanity_block

    def test_yolox_sanity_uses_model_train(self):
        content = (SCRIPTS_DIR / "train_yolox_nano_v3.sh").read_text()
        sanity_start = content.find("=== SANITY CHECK ===")
        sanity_block = content[sanity_start:]
        assert "model.train()" in sanity_block

    def test_yolox_sanity_checks_cuda(self):
        content = (SCRIPTS_DIR / "train_yolox_nano_v3.sh").read_text()
        sanity_start = content.find("=== SANITY CHECK ===")
        sanity_block = content[sanity_start:]
        assert "is_cuda" in sanity_block
        assert "torch.cuda.get_device_name" in sanity_block

    def test_yolox_sanity_backward(self):
        content = (SCRIPTS_DIR / "train_yolox_nano_v3.sh").read_text()
        sanity_start = content.find("=== SANITY CHECK ===")
        sanity_block = content[sanity_start:]
        assert "total_loss.backward()" in sanity_block
        assert "grad_norm" in sanity_block

    def test_yolox_sanity_uses_dict_api(self):
        """YOLOX returns dict in training mode."""
        content = (SCRIPTS_DIR / "train_yolox_nano_v3.sh").read_text()
        sanity_start = content.find("=== SANITY CHECK ===")
        sanity_block = content[sanity_start:]
        assert "outputs['total_loss']" in sanity_block

    def test_nanodet_no_no_grad_in_sanity(self):
        content = (SCRIPTS_DIR / "train_nanodet_plus_v3.sh").read_text()
        sanity_start = content.find("=== SANITY CHECK ===")
        sanity_end = content.find("=== SANITY CHECK PASSED ===")
        sanity_block = content[sanity_start:sanity_end]
        assert "torch.no_grad" not in sanity_block

    def test_nanodet_sanity_uses_forward_train(self):
        """NanoDet uses forward_train API, not model(x)."""
        content = (SCRIPTS_DIR / "train_nanodet_plus_v3.sh").read_text()
        sanity_start = content.find("=== SANITY CHECK ===")
        sanity_block = content[sanity_start:]
        assert "model.forward_train(batch)" in sanity_block

    def test_nanodet_sanity_uses_stack_batch_img(self):
        """NanoDet needs stack_batch_img for variable-size images."""
        content = (SCRIPTS_DIR / "train_nanodet_plus_v3.sh").read_text()
        sanity_start = content.find("=== SANITY CHECK ===")
        sanity_block = content[sanity_start:]
        assert "stack_batch_img" in sanity_block

    def test_nanodet_sanity_backward(self):
        content = (SCRIPTS_DIR / "train_nanodet_plus_v3.sh").read_text()
        sanity_start = content.find("=== SANITY CHECK ===")
        sanity_block = content[sanity_start:]
        assert "loss.backward()" in sanity_block
        assert "grad_norm" in sanity_block


class TestTinyOverfitConsistency:
    """Test tiny-overfit uses consistent image selection."""

    def test_generate_tiny_split_script_exists(self):
        assert (SCRIPTS_DIR / "generate_tiny_split.py").exists()

    def test_tiny_split_sorts_by_id(self):
        content = (SCRIPTS_DIR / "generate_tiny_split.py").read_text()
        assert 'sorted(coco["images"], key=lambda img: img["id"])' in content

    def test_tiny_split_derives_images_from_coco(self):
        content = (SCRIPTS_DIR / "generate_tiny_split.py").read_text()
        assert "selected_images" in content
        assert "selected_ids" in content
        assert "selected_annotations" in content

    def test_tiny_split_writes_metadata(self):
        content = (SCRIPTS_DIR / "generate_tiny_split.py").read_text()
        assert "tiny_split_meta.json" in content

    def test_yolox_uses_generate_tiny_split(self):
        content = (SCRIPTS_DIR / "train_yolox_nano_v3.sh").read_text()
        assert "generate_tiny_split.py" in content

    def test_nanodet_uses_generate_tiny_split(self):
        content = (SCRIPTS_DIR / "train_nanodet_plus_v3.sh").read_text()
        assert "generate_tiny_split.py" in content

    def test_no_ls_head_16(self):
        """Old pattern 'ls | head -16' must not appear."""
        for script_name in ["train_yolox_nano_v3.sh", "train_nanodet_plus_v3.sh"]:
            content = (SCRIPTS_DIR / script_name).read_text()
            assert "head -16" not in content


class TestChecksumHandling:
    """Test pretrained weight checksum handling."""

    def test_no_fake_checksum(self):
        """The old hardcoded fake hash must not appear."""
        fake_hash = "d29304d20b10f1d2f434a44e2e1e56deb6a3e7b1a2b2d2e2f2a2b2c2d2e2f2a2"
        for script_name in ["train_yolox_nano_v3.sh", "train_nanodet_plus_v3.sh"]:
            content = (SCRIPTS_DIR / script_name).read_text()
            assert fake_hash not in content

    def test_yolox_stores_actual_hash(self):
        content = (SCRIPTS_DIR / "train_yolox_nano_v3.sh").read_text()
        assert 'echo "$ACTUAL_SHA256" > "$WEIGHTS_DIR/yolox_nano.sha256"' in content

    def test_nanodet_stores_actual_hash(self):
        content = (SCRIPTS_DIR / "train_nanodet_plus_v3.sh").read_text()
        assert 'echo "$ACTUAL_SHA256" > "$WEIGHTS_DIR/nanodet-plus-m_320.sha256"' in content


class TestPatchNoDatasetImages:
    """Test that patch contains no dataset images."""

    def test_no_jpg_in_patch(self):
        jpgs = list(PATCH_DIR.rglob("*.jpg"))
        assert len(jpgs) == 0

    def test_no_png_in_patch(self):
        pngs = list(PATCH_DIR.rglob("*.png"))
        assert len(pngs) == 0

    def test_no_images_dir(self):
        assert not (PATCH_DIR / "images").exists()
        assert not (PATCH_DIR / "yolo_format").exists()
        assert not (PATCH_DIR / "coco_format").exists()


class TestManifestConsistency:
    """Test manifest matches script contents."""

    def test_yolox_torch_in_manifest_and_script(self, manifest):
        m_torch = manifest["environments"]["cookwhat-yolox"]["torch"]
        s_content = (SCRIPTS_DIR / "setup_yolox_env.sh").read_text()
        assert m_torch in s_content

    def test_nanodet_torch_in_manifest_and_script(self, manifest):
        m_torch = manifest["environments"]["cookwhat-nanodet"]["torch"]
        s_content = (SCRIPTS_DIR / "setup_nanodet_env.sh").read_text()
        assert m_torch in s_content

    def test_yolox_sha_in_manifest_and_script(self, manifest):
        m_sha = manifest["frameworks"]["YOLOX"]["commit_sha"]
        s_content = (SCRIPTS_DIR / "setup_yolox_env.sh").read_text()
        assert m_sha in s_content

    def test_nanodet_sha_in_manifest_and_script(self, manifest):
        m_sha = manifest["frameworks"]["NanoDet"]["commit_sha"]
        s_content = (SCRIPTS_DIR / "setup_nanodet_env.sh").read_text()
        assert m_sha in s_content

    def test_execution_revision(self, manifest):
        assert manifest["execution_revision"] == "m2.5c-1"

    def test_dataset_counts_in_manifest(self, manifest):
        assert manifest["dataset"]["train_images"] == 183
        assert manifest["dataset"]["dev_images"] == 44


class TestApplyPatchValidation:
    """Test apply_patch.sh validates target directory."""

    def test_checks_readme(self):
        content = (PATCH_DIR / "apply_patch.sh").read_text()
        assert 'README.md' in content

    def test_checks_coco_format(self):
        content = (PATCH_DIR / "apply_patch.sh").read_text()
        assert 'coco_format' in content

    def test_checks_yolo_format(self):
        content = (PATCH_DIR / "apply_patch.sh").read_text()
        assert 'yolo_format' in content

    def test_checks_image_count(self):
        content = (PATCH_DIR / "apply_patch.sh").read_text()
        assert "TRAIN_IMG_COUNT" in content

    def test_verifies_dataset_unchanged(self):
        content = (PATCH_DIR / "apply_patch.sh").read_text()
        assert "POST_TRAIN_IMG_COUNT" in content
        assert "unchanged" in content.lower() or "UNCHANGED" in content


class TestBundleUnchanged:
    """Test that TRAINING_READY_V2 dataset is intact."""

    def test_train_images_count(self):
        train_imgs = list((BUNDLE_DIR / "yolo_format" / "images" / "train").glob("*.jpg"))
        assert len(train_imgs) == 183

    def test_dev_images_count(self):
        dev_imgs = list((BUNDLE_DIR / "yolo_format" / "images" / "dev").glob("*.jpg"))
        assert len(dev_imgs) == 44

    def test_coco_train_annotations(self):
        with open(BUNDLE_DIR / "coco_format" / "annotations" / "instances_train.json") as f:
            coco = json.load(f)
        assert len(coco["images"]) == 183
        assert len(coco["annotations"]) == 490

    def test_coco_dev_annotations(self):
        with open(BUNDLE_DIR / "coco_format" / "annotations" / "instances_dev.json") as f:
            coco = json.load(f)
        assert len(coco["images"]) == 44
        assert len(coco["annotations"]) == 107
