import json
from pathlib import Path

from backend.app.vision.providers.yolo_world import YoloWorldRecognizer
from scripts.evaluate_open_vocab import metrics


def test_decode_clips_letterbox_and_rejects_bad_box():
    provider = YoloWorldRecognizer.__new__(YoloWorldRecognizer)
    provider.classes = ["chicken"]
    detections = provider.decode(3, [0, 0, 99], [.9, .8, .7],
        [[64, 224, 576, 416], [0, 0, 10, 10], [64, 224, 576, 416]],
        200, 100, 200, 0, 50)
    assert len(detections) == 1
    assert detections[0].bbox.x1 == .1
    assert detections[0].bbox.y1 == .2
    assert detections[0].candidates[0].ingredient_id == "chicken"


def test_presence_metrics_count_empty_targets():
    outcome = metrics([{"egg", "carrot"}, set()], [{"egg"}, {"carrot"}], ["egg", "carrot"])
    assert outcome["micro"]["tp"] == outcome["micro"]["fp"] == outcome["micro"]["fn"] == 1
    assert outcome["false_positive_images"] == 1 and outcome["multi_exact"] == 0


def test_frozen_intersection_and_canonical_ids():
    root = Path("data/vision/open_vocab")
    rows = json.loads((root / "eval-v1.json").read_text())
    prompts = set(json.loads((root / "prompts-v1.json").read_text()))
    ontology = set(json.loads(Path("data/vision/canonical_ingredients.json").read_text())["ingredient_ids"])
    assert prompts <= ontology
    assert len({r["sha256"] for r in rows}) == len(rows)
    assert all(set(r["labels"]) <= prompts for r in rows)
    assert {r["split"] for r in rows} == {"calibration", "frozen"}
