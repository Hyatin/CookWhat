#!/usr/bin/env python3
"""CookWhat Vision — Ingredient recognition CLI.

Usage:
    python scripts/recognize_ingredients.py <image_path> [--json] [--model MODEL]

Default output is human-readable Chinese.
Use --json for machine-readable output.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.app.vision.postprocessing import DEFAULT_POLICY, ConfidencePolicy
from backend.app.vision.preprocessing import load_and_preprocess
from backend.app.vision.schemas import DetectionStatus
from backend.app.vision.service import VisionService
from backend.app.vision.vocabulary import VisionVocabulary


def main() -> int:
    parser = argparse.ArgumentParser(
        description="CookWhat 食材识别 — 从图片中识别食材"
    )
    parser.add_argument("image", type=Path, help="图片文件路径")
    parser.add_argument("--json", action="store_true", help="输出 JSON 格式")
    parser.add_argument(
        "--model",
        choices=["owlvit", "mock"],
        default="owlvit",
        help="视觉模型 (默认: owlvit)",
    )
    parser.add_argument(
        "--high-threshold",
        type=float,
        default=0.70,
        help="高置信度阈值 (默认: 0.70)",
    )
    parser.add_argument(
        "--low-threshold",
        type=float,
        default=0.35,
        help="低置信度阈值 (默认: 0.35)",
    )
    parser.add_argument(
        "--ambiguity-gap",
        type=float,
        default=0.10,
        help="歧义差距阈值 (默认: 0.10)",
    )
    args = parser.parse_args()

    # Validate image
    if not args.image.exists():
        print(f"错误: 图片不存在: {args.image}", file=sys.stderr)
        return 1

    # Load vocabulary
    data_dir = Path(__file__).resolve().parent.parent / "data" / "vision"
    vocabulary = VisionVocabulary(
        data_dir / "vocabulary.json",
        data_dir / "label_mappings.json",
    )

    # Build confidence policy
    policy = ConfidencePolicy(
        high_threshold=args.high_threshold,
        low_threshold=args.low_threshold,
        ambiguity_gap=args.ambiguity_gap,
    )

    # Create recognizer
    if args.model == "owlvit":
        from backend.app.vision.providers.owlvit import OwlViTRecognizer

        recognizer = OwlViTRecognizer(vocabulary=vocabulary)
    else:
        from backend.app.vision.providers.mock import MockVisionRecognizer

        recognizer = MockVisionRecognizer()

    # Create service and run
    service = VisionService(
        recognizer=recognizer,
        vocabulary=vocabulary,
        policy=policy,
    )

    try:
        start = time.perf_counter()
        accepted_ids, result = service.recognize_and_accept(args.image)
        total_ms = (time.perf_counter() - start) * 1000
    except FileNotFoundError as e:
        print(f"错误: {e}", file=sys.stderr)
        return 1
    except ValueError as e:
        print(f"错误: {e}", file=sys.stderr)
        return 1
    except Exception as e:
        print(f"推理失败: {e}", file=sys.stderr)
        return 1

    # Output
    if args.json:
        _output_json(result, accepted_ids, total_ms)
    else:
        _output_chinese(result, accepted_ids, total_ms)

    return 0


def _output_json(result, accepted_ids: list[str], total_ms: float) -> None:
    output = {
        "accepted_ingredient_ids": accepted_ids,
        "total_ms": round(total_ms, 1),
        "model_id": result.model_id,
        "inference_ms": round(result.inference_ms, 1),
        "detections": [],
        "warnings": result.warnings,
    }

    for det in result.detections:
        top = det.top_candidate
        output["detections"].append(
            {
                "bbox": {
                    "x1": round(det.bbox.x1, 4),
                    "y1": round(det.bbox.y1, 4),
                    "x2": round(det.bbox.x2, 4),
                    "y2": round(det.bbox.y2, 4),
                },
                "ingredient_id": top.ingredient_id if top else None,
                "confidence": round(top.confidence, 4) if top else 0.0,
                "source_label": top.source_label if top else None,
                "status": det.status.value,
                "candidates": [
                    {
                        "ingredient_id": c.ingredient_id,
                        "confidence": round(c.confidence, 4),
                        "source_label": c.source_label,
                    }
                    for c in det.candidates
                ],
            }
        )

    print(json.dumps(output, ensure_ascii=False, indent=2))


def _output_chinese(result, accepted_ids: list[str], total_ms: float) -> None:
    print(f"识别结果 ({result.model_id})")
    print(f"总耗时: {total_ms:.0f}ms (推理: {result.inference_ms:.0f}ms)")
    print()

    if not result.detections:
        print("未检测到已知食材。")
        return

    status_labels = {
        DetectionStatus.CONFIDENT: "✅ 高置信度",
        DetectionStatus.REVIEW: "🔍 需确认",
        DetectionStatus.AMBIGUOUS: "❓ 歧义",
        DetectionStatus.UNKNOWN: "❌ 未知",
    }

    print("检测结果:")
    for i, det in enumerate(result.detections, 1):
        top = det.top_candidate
        if top is None:
            continue
        status_label = status_labels.get(det.status, det.status.value)
        print(f"  {i}. {top.ingredient_id} (置信度: {top.confidence:.2f}) [{status_label}]")
        if top.source_label and top.source_label != top.ingredient_id:
            print(f"     原始标签: {top.source_label}")
        if len(det.candidates) > 1:
            others = det.candidates[1:3]
            others_str = ", ".join(
                f"{c.ingredient_id}({c.confidence:.2f})" for c in others
            )
            print(f"     其他候选: {others_str}")

    print()
    if accepted_ids:
        print(f"自动接受的食材: {', '.join(accepted_ids)}")
    else:
        print("没有高置信度食材被自动接受。")

    # Show items needing review
    review_ids = []
    for det in result.detections:
        if det.status in (DetectionStatus.REVIEW, DetectionStatus.AMBIGUOUS):
            top = det.top_candidate
            if top:
                review_ids.append(top.ingredient_id)
    if review_ids:
        print(f"需要用户确认: {', '.join(set(review_ids))}")


if __name__ == "__main__":
    sys.exit(main())
