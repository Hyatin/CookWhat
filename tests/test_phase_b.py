import asyncio
import io
import threading
from pathlib import Path

import pytest
from fastapi import HTTPException
from PIL import Image

from backend.app.web import photos
from scripts.build_reviewed_vision import partition_negative


def test_reuse_timeout_cleanup(monkeypatch):
    payload = io.BytesIO()
    Image.new("RGB", (20, 20)).save(payload, "PNG")
    constructed = []
    paths = []
    release = threading.Event()

    class Service:
        def recognize(self, path):
            paths.append(path)
            assert path.exists()
            release.wait(2)
            return "recognized"

    def factory():
        constructed.append(True)
        return Service()

    async def exercise():
        runner = photos.PhotoRunner(factory)
        monkeypatch.setattr(photos, "TIMEOUT", .05)
        with pytest.raises(HTTPException) as timeout:
            await runner.recognize(payload.getvalue())
        assert timeout.value.status_code == 504
        with pytest.raises(HTTPException) as busy:
            await runner.recognize(payload.getvalue())
        assert busy.value.status_code == 429
        release.set()
        await runner.pending
        monkeypatch.setattr(photos, "TIMEOUT", 2)
        assert await runner.recognize(payload.getvalue()) == "recognized"
        with pytest.raises(HTTPException) as invalid:
            await runner.recognize(b"not an image")
        assert invalid.value.status_code == 415
    asyncio.run(exercise())
    assert len(constructed) == 1
    assert len(paths) == 2 and all(not p.exists() for p in paths)


@pytest.mark.parametrize(("role","expected"), [
    ("calibration_only","calibration"), ("evaluation_negative","negative_eval"),
    ("train_negative","quarantine"),
])
def test_negative_partition(role, expected):
    asset = dict(positive_or_negative="negative", annotations=[], class_ids=[],
                 provenance=dict(negative_role=role))
    assert partition_negative(asset) == expected
    asset["annotations"] = [{}]
    assert partition_negative(asset) == "quarantine"
