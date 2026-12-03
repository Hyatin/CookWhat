# TRAINING_READY_V2_PATCH — M2.5C GPU Execution Repair

**execution_revision**: m2.5c-1

---

## A. What This Patch Fixes

| Blocker | Fix |
|---------|-----|
| Python 3.12 + torch 2.0.1 incompatibility | Conda environments with Python 3.10 |
| Single shared environment for two frameworks | Separate `cookwhat-yolox` / `cookwhat-nanodet` envs |
| YOLOX `exps/` directory missing | Created in workspace setup |
| Sanity uses `no_grad` + fake backward | Real CUDA training forward + backward |
| Sanity doesn't verify GPU tensors | Explicit CUDA assertions + device info |
| Tiny-overfit image/annotation mismatch | Images derived from COCO records, deterministic selection |
| Fake pretrained SHA-256 checksums | Download-then-verify with hard fail |
| Repo checkout integrity unchecked | Remote URL + dirty state checks |
| Requirements inconsistent with setup | Environment files are authoritative |
| NanoDet config vs alpha-1 alignment | Verified against actual alpha-1 schema |

## B. Patch Contents

```
TRAINING_READY_V2_PATCH/
├── README_ADDENDUM.md           # This file
├── EXECUTION_MANIFEST.json      # Exact SHAs, versions, metadata
├── apply_patch.sh               # Patch application script
└── scripts/
    ├── setup_yolox_env.sh       # Conda env for YOLOX
    ├── setup_nanodet_env.sh     # Conda env for NanoDet
    ├── generate_tiny_split.py   # Deterministic 16-image subset
    ├── train_yolox_nano_v3.sh   # Fixed training script
    └── train_nanodet_plus_v3.sh # Fixed training script
```

## C. How to Apply

```bash
cd ~/TRAINING_READY_V2
bash /path/to/TRAINING_READY_V2_PATCH/apply_patch.sh
```

The patch validates the target directory before copying.

## D. Environment Setup (After Patch)

```bash
# YOLOX environment
bash scripts/setup_yolox_env.sh
conda activate cookwhat-yolox

# ... run YOLOX commands ...

conda deactivate

# NanoDet environment
bash scripts/setup_nanodet_env.sh
conda activate cookwhat-nanodet

# ... run NanoDet commands ...

conda deactivate
```

## E. Commands After Patch

```bash
# YOLOX
conda activate cookwhat-yolox
bash scripts/train_yolox_nano_v3.sh --sanity
bash scripts/train_yolox_nano_v3.sh --tiny-overfit
conda deactivate

# NanoDet
conda activate cookwhat-nanodet
bash scripts/train_nanodet_plus_v3.sh --sanity
bash scripts/train_nanodet_plus_v3.sh --tiny-overfit
conda deactivate
```
