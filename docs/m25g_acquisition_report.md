# M2.5G Acquisition Report

## Summary

| Metric | Value |
|--------|-------|
| Total assets in manifest | 322 |
| V1 baseline (locked) | 227 |
| Recovered from excluded | 27 |
| New from Open Images | 68 |
| Published train | 249 |
| Published dev | 73 |

## Per-Class Status

| Class | Train | Target | Gap | Dev | Target | Gap |
|-------|-------|--------|-----|-----|--------|-----|
| bell_pepper | 26 | 40 | 14 | 11 | 12 | 1 |
| broccoli | 25 | 40 | 15 | 10 | 12 | 2 |
| carrot | 34 | 40 | 6 | 10 | 12 | 2 |
| chicken | 24 | 40 | 16 | 10 | 12 | 2 |
| egg | 36 | 40 | 4 | 10 | 12 | 2 |
| mushroom | 55 | 50 | 0 | 12 | 15 | 3 |
| potato | 16 | 40 | 24 | 4 | 12 | 8 |
| tomato | 41 | 45 | 4 | 12 | 12 | 0 |

## Quality Gates

- H1 (train count): FAIL — 7 classes fail (mushroom passes)
- H2 (dev count): FAIL — 7 classes fail (tomato passes)
- H3 (dev CookWhat groups): FAIL — 0 CookWhat groups (no self-captured yet)
- H4-H14: PASS

## Acquisition Sources

1. **V1 baseline** (227): Locked from M2.5F. Open Images v7, CC-BY-2.0.
2. **Recovered excluded** (27): V1 images not in locked split. Valid Open Images annotations.
3. **New from Open Images** (68): Downloaded within budget. Rate limited after 68/120 target.

## Budget Usage

- Images downloaded: 68 / 120 (57%)
- Attempts: 165 / 200 (83%)
- Bytes: 153 MB / 1.5 GB (10%)
- Remaining budget: 52 images, 35 attempts

## Rate Limiting

Open Images CDN returned HTTP 429 (Too Many Requests) after 68 successful downloads.
Need to wait before retrying. Suggested: retry after 24-48 hours with 2s delay.

## Self-Capture Plan

To close remaining gaps and satisfy H3 (CookWhat-domain groups):

| Class | Train Need | Dev Need | Self-Capture Sessions |
|-------|-----------|----------|----------------------|
| potato | 24 | 8 | 4 sessions |
| chicken | 16 | 2 | 3 sessions |
| broccoli | 15 | 2 | 3 sessions |
| bell_pepper | 14 | 1 | 3 sessions |
| carrot | 6 | 2 | 2 sessions |
| egg | 4 | 2 | 1 session |
| tomato | 4 | 0 | 1 session |
| mushroom | 0 | 3 | 1 session |

Total: ~18 sessions × 4 photos each = ~72 self-captured images.

## Files Created

- `backend/app/vision/fixed_detector_v2/acquisition.py` — Public acquisition adapter
- `backend/app/vision/fixed_detector_v2/self_capture.py` — Self-capture workflow
- `data/vision/fixed_detector_v2/local_excluded_audit.json` — Audit of 27 excluded images
- `data/vision/fixed_detector_v2/acquisition_report.json` — Download report

## Next Steps

1. Wait for rate limit to clear, retry remaining 52 images
2. User self-captures ingredient photos (18 sessions)
3. Register self-captured images with `register-capture` CLI
4. Run `import-candidates` → `build` → `report`
5. Repeat until H1/H2/H3 pass
