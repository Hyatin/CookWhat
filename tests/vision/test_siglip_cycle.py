from scripts.vision_supervisor import graph


def cycle_graph(state):
    return graph(state, {"enabled": True, "batches": [], "bulk": True,
                         "extended_holdout": True, "followup_holdout": True,
                         "continuous": True, "teacher_waves": []})


def test_holdout_recheck_runs_independently_of_acquisition_and_fit():
    jobs = cycle_graph({})
    assert jobs["siglip-cycle-001-recheck"] == ("siglip-cycle-001-holdout",)
    assert jobs["siglip-cycle-001-acquire"] == jobs["siglip-cycle-001-holdout"]
    assert jobs["siglip-cycle-001-fit"] == ("siglip-cycle-001-prepare",)
    assert jobs["siglip-cycle-001-teacher"] == ("siglip-cycle-001-plan",)
    assert jobs["siglip-cycle-001-evaluate"] == ("siglip-cycle-001-fit",)


def test_next_cycle_uses_pipeline_receipt_even_when_no_package_was_eligible():
    jobs = cycle_graph({f"siglip-cycle-001-{phase}": {"status": "complete"} for phase in ("plan", "acquire")})
    assert jobs["siglip-cycle-002-plan"] == ("siglip-cycle-001-acquire",)
    assert jobs["siglip-cycle-002-acquire"] == ("siglip-cycle-002-plan",)
    assert "siglip-cycle-002-teacher" not in jobs
    assert all("sudo" not in name and "install" not in name for name in jobs)


def test_assessment_reuse_requires_same_fit_pixels_and_labels(tmp_path):
    import json

    from scripts.vision_siglip_bulk_job import digest, reusable_rows

    records = [{"id": name, "sha256": name, "positive": ["tomato"]}
               for name in ("unchanged", "changed_pixels", "changed_label")]
    manifest = tmp_path / "independent.json"
    manifest.write_text(json.dumps(records))
    assessment = tmp_path / "assessment.json"
    assessment.write_text(json.dumps({
        "fit_sha256": "frozen-fit",
        "manifest_sha256": digest(manifest),
        "rows": {record["id"]: {"corroborated": ["tomato"], "computed": 23}
                 for record in records},
    }))
    current = [records[0], dict(records[1], sha256="replacement"),
               dict(records[2], positive=["potato"])]
    reused = reusable_rows(assessment, manifest, current, "frozen-fit")
    assert set(reused) == {"unchanged"}
    assert reused["unchanged"]["corroborated"] == ["tomato"]
    assert reused["unchanged"]["computed"] == 0
    assert reused["unchanged"]["reused_assessment"]
    assert not reusable_rows(assessment, manifest, current, "other-fit")
    manifest.write_text("[]")
    assert not reusable_rows(assessment, manifest, current, "frozen-fit")


def test_sparse_label_can_reserve_calibration_without_consuming_fit_groups():
    from scripts.vision_siglip_bulk import balanced_calibration_groups

    labels = {"a": {"fish"}, "b": {"fish", "pumpkin"}, "c": {"fish", "pumpkin"},
              "d": {"pumpkin"}, "e": {"rare"}}
    chosen = balanced_calibration_groups(labels, 2, "frozen")
    assert len(chosen) == 1
    assert chosen <= {"b", "c"}


def test_stall_rearms_transient_work_and_rotates_source_strategy(tmp_path, monkeypatch):
    from scripts import vision_supervisor as supervisor

    monkeypatch.setattr(supervisor, "STATE", tmp_path)
    fitted = "siglip-cycle-001-fit"
    teacher = "siglip-cycle-002-teacher"
    state = {
        fitted: {"status": "complete", "result": {"time": 100, "details": {"fitted_classes": 3}}},
        teacher: {"status": "blocked", "attempts": 5,
                  "result": {"time": 150, "code": 1, "details": {"error": "Windows SSH unavailable"}}},
    }
    supervisor.monitor_delivery(state, 1899, None)
    assert state[teacher]["attempts"] == 5
    supervisor.monitor_delivery(state, 1900, None)
    receipt = supervisor.load(tmp_path / "delivery-watchdog.json")
    assert receipt["strategy"] == 1
    assert receipt["retry_rearmed"] == [teacher]
    assert state[teacher]["result"]["time"] == 150
    assert state[teacher]["attempts"] == 0


def test_fit_reuses_cached_views_after_gpu_release(tmp_path):
    import json
    from types import SimpleNamespace

    import numpy as np

    from scripts.vision_siglip_bulk import PREPROCESS, digest, fit, key, open_cache

    encoder = tmp_path / "encoder.onnx"
    encoder.write_bytes(b"fixture encoder, never initialized")
    encoder_sha = digest(encoder)
    cohort = tmp_path / "cohort.json"
    records = [
        dict(sha256=split, bbox=[0, 0, 5, 5], label="tomato", weight=1,
             split=split, known_absent=[])
        for split in ("fit", "calibration")
    ]
    cohort.write_text(json.dumps(dict(encoder_sha256=encoder_sha, preprocessing=PREPROCESS,
                                      rows=records, classes=["tomato"])))
    cache = tmp_path / "cache"
    with open_cache(cache / f"{encoder_sha}-{PREPROCESS}.sqlite") as connection:
        connection.executemany("INSERT INTO features VALUES (?,?)", [
            (key(row["sha256"], row["bbox"]), np.ones(768, dtype="<f4").tobytes()) for row in records
        ])
    output = tmp_path / "results"
    fit(SimpleNamespace(cohort=cohort, encoder=encoder, cache=cache, output=output,
                        migrate=[], gpu_lock=tmp_path / "gpu.lock"))
    receipt = json.loads((output / "fit.json").read_text())
    assert receipt["cache_hits"] == 2
    assert receipt["computed"] == 0
    assert receipt["backend"] == "cached_features"
    assert not (tmp_path / "gpu.lock").exists()
    assert receipt["model_sha256"] == digest(output / "bulk-heads.npz")


def test_delivery_plan_can_advance_while_training_acquisition_is_blocked():
    state = {"siglip-cycle-001-plan": {"status": "complete"},
             "siglip-cycle-001-acquire": {"status": "blocked"},
             "siglip-cycle-001-recheck": {"status": "complete"}}
    jobs = cycle_graph(state)
    assert jobs["siglip-cycle-002-plan"] == ("siglip-cycle-001-recheck",)
    assert "siglip-cycle-002-acquire" not in jobs
