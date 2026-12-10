"""The supervisor must advance exactly one evidence-driven follow-up."""

import json

import pytest

from scripts.vision_loss_repair_cycle import CONTROL, VERIFIED_INCLUSIONS, digest, run


def write(path, data):
    path.write_text(json.dumps(data))
    return path


def checkpoint(folder, detections):
    weights = folder / "model" / "model.safetensors"
    weights.parent.mkdir(parents=True)
    weights.write_bytes(folder.name.encode())
    output = {"p95": 1.5, "per_image": [
        {"id": "meal", "detections": detections},
        {"id": "negative", "detections": []},
    ]}
    write(folder / "private-e2e.json", output)
    write(folder / "pi-diagnostic.json", output)
    write(folder / "dev.json", [{"target_classes": [0], "target_boxes_cxcywh": [[.5, .5, .6, .6]],
                                 "labels": [1], "boxes_cxcywh": [[.1, .1, .1, .1]]}])
    return {"code": 0, "details": {"weights_sha256": digest(weights)}}


@pytest.mark.parametrize(("detections", "expected"), [
    ([{"name": "pork_ribs", "confidence": .8}], "trusted-matches"),
    ([], "geometry-matches"),
])
def test_one_followup_and_budget_stop(tmp_path, detections, expected):
    state = tmp_path / "supervisor"
    approved = state / "approved-training"
    approved.mkdir(parents=True)
    write(state / "state.json", {"jobs": {}})
    manifest = write(tmp_path / "manifest.json", [
        {"id": "labeled", "split": "train", "boxes": [{"ingredient_id": "pork_chop"}],
         "verified_absent": ["cheese", "pork"]},
        {"id": "held out", "split": "dev", "boxes": [], "verified_absent": ["pork"]},
    ])
    frozen = digest(manifest)
    write(approved / f"{CONTROL}.json", {"manifest": str(manifest), "sha256": frozen})
    control = state / f"student-{CONTROL}"
    checkpoint(control, detections)
    write(control / "experiment.json", {"classes": {"pork_chop": 0, "pork_ribs": 1}})
    reevaluation = tmp_path / "reevaluation"
    reevaluation.mkdir()
    write(reevaluation / "catalog-parents.json", VERIFIED_INCLUSIONS)
    roster = [
        {"id": "meal", "truth": ["pork_chop"], "sha256": "meal-hash"},
        {"id": "negative", "truth": [], "sha256": "negative-hash"},
    ]
    baseline = [{**row, "predictions": [{"id": name} for name in row["truth"]]} for row in roster]
    for name, entries in (("roster", roster), ("pi-siglip", baseline)):
        (reevaluation / f"{name}.jsonl").write_text("".join(json.dumps(row) + "\n" for row in entries))

    for policy in ("all-matches", expected):
        status, details = run(state, reevaluation, lambda **kwargs: None)
        assert status == 2
        job = details["job"]
        approval = json.loads((approved / f"{job.removeprefix('student-')}.json").read_text())
        assert approval["repair_loss"] == policy
        assert run(state, reevaluation, lambda **kwargs: None) == (status, details)
        if policy != "all-matches":
            corrected_path = tmp_path / approval["manifest"]
            repaired = json.loads(corrected_path.read_text())
            assert repaired[0]["verified_absent"] == ["cheese"]
            assert repaired[1]["verified_absent"] == ["pork"]
            assert digest(manifest) == frozen
        write(state / f"{job}.result.json", checkpoint(state / job, detections))

    status, details = run(state, reevaluation, lambda **kwargs: None)
    assert status == 0
    assert "exhausted" in details["reason"]
    assert len(list(approved.glob("*.json"))) == 3
