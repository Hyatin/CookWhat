# Self-Capture Plan — M2.5G

## Dev Pack (3 Sessions, 8 Images)

All images: `preferred_split = dev`, `domain = cookwhat`

### Session D1: Kitchen Counter

`capture_session_id = cookwhat-dev-d1`

| Photo | Classes to Capture |
|-------|-------------------|
| D1-1 | bell_pepper, broccoli, potato, tomato |
| D1-2 | carrot, chicken, potato |
| D1-3 | egg, mushroom, potato |

**Scene**: Arrange ingredients on kitchen counter. Take 3 photos from different angles. Rearrange slightly between shots.

### Session D2: Refrigerator / Grocery Unpacking

`capture_session_id = cookwhat-dev-d2`

| Photo | Classes to Capture |
|-------|-------------------|
| D2-1 | bell_pepper, carrot, potato, tomato |
| D2-2 | broccoli, chicken, egg, potato |
| D2-3 | mushroom, potato |

**Scene**: Items on fridge shelf or grocery bag unpacking. Take 3 photos. Move items between shots.

### Session D3: Chopping Board / Food Prep

`capture_session_id = cookwhat-dev-d3`

| Photo | Classes to Capture |
|-------|-------------------|
| D3-1 | bell_pepper, broccoli, carrot, chicken, mushroom, potato, tomato |
| D3-2 | egg, potato |

**Scene**: Ingredients on cutting board or prep area. 2 photos from different angles.

### Potato Coverage

Total potato incidences across 8 photos: **8** (appears in every photo)

### H3 Satisfaction Check

Each class appears in all 3 distinct sessions → 3 CookWhat-domain groups per class.

**This is a planning minimum, NOT an annotation whitelist.** If another canonical target ingredient is visibly present in the frame, it MUST also be annotated.

## Photo Quality Guide

1. **Use original phone photos** — no screenshots, no social-media recompression
2. **Normal resolution** — default camera app settings are fine
3. **No portrait-mode synthetic blur** if avoidable — sharp ingredient edges help detection
4. **Ingredient clearly visible** — partial occlusion is OK, but each target should be identifiable
5. **Avoid extreme motion blur** — steady hand or rest phone on surface
6. **Vary camera angle** within each session — don't take 3 identical shots
7. **Change arrangement between sessions** — D1/D2/D3 must be genuinely different scenes
8. **No burst-near-duplicates** — each photo should be meaningfully different
9. **Do not crop before ingest** — preserve full frame
10. **Preserve EXIF if available** — helps with metadata

### Scene Differentiation

- D1: Kitchen counter (flat surface, overhead or 45° angle)
- D2: Refrigerator interior or grocery bag (vertical or tilted perspective)
- D3: Chopping board / prep area (close-up, food-prep context)

The 3 sessions must be genuinely different scenes, not the same counter rearranged.

## Annotation Workflow

After capturing photos:

### Step 1: Validate Images

```bash
python -m backend.app.vision.fixed_detector_v2.cli validate-capture --image path/to/photo.jpg
```

### Step 2: Annotate with Bounding Boxes

Use the annotation helper (see below) to draw bounding boxes around each ingredient.

### Step 3: Register and Import

Use batch manifest import (JSON) to register all images at once.

### Step 4: Build and Report

```bash
python -m backend.app.vision.fixed_detector_v2.cli import-candidates
python -m backend.app.vision.fixed_detector_v2.cli build
python -m backend.app.vision.fixed_detector_v2.cli report
```
