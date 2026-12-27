"""Incremental release checks. No external service, model or live account required."""

import asyncio
import json
import os
import runpy
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from backend.app.web.app import create_app
from scripts import catalog_143 as patch


def test_partition_and_no_overwrite(tmp_path):
    assert len(patch.HELD | patch.REVIEW.keys()) == 51
    assert len(patch.QUARANTINE) == 39
    assert patch.QUARANTINE >= {4514, 10737, 21106, 26099}
    source = tmp_path / "invalid"
    source.write_text("unchanged")
    with pytest.raises(ValueError):
        patch.build(source, source)
    assert source.read_text() == "unchanged"


def test_capture_path_is_read_from_entry(monkeypatch, tmp_path, capsys):
    from backend.app.vision.fixed_detector_v2 import cli, self_capture

    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {"capture_session_id": "synthetic", "images": [{}, {"path": "sample.jpg"}]}
        )
    )
    seen = []

    def check(path):
        seen.append(path)
        return SimpleNamespace(passed=False, issues=["fixture"])

    monkeypatch.setattr(self_capture, "validate_captured_image", check)
    cli.cmd_batch_register(SimpleNamespace(manifest=manifest, v2_dir=tmp_path))
    assert seen == [Path("sample.jpg")]
    assert len(json.loads(capsys.readouterr().out)["errors"]) == 2


@pytest.mark.skipif(
    not os.getenv("CW143_TEST_DB"), reason="requires private RC snapshot"
)
def test_candidate_catalog(tmp_path, databases):
    path = Path(os.environ["CW143_TEST_DB"])
    gate = runpy.run_path("deploy/check-live.py")
    users = databases[1]

    async def verify():
        app = create_app(path, user_database=users, account_origin="http://localhost")
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://localhost"
            ) as client,
        ):
            for rid in patch.QUARANTINE:
                assert rid not in app.state.private_images
                assert (await client.get(f"/api/v1/recipes/{rid}")).status_code == 404
            for rid in patch.REVIEW.keys() - patch.QUARANTINE:
                for locale in ("en", "zh-CN"):
                    response = await client.get(
                        f"/api/v1/recipes/{rid}?locale={locale}"
                    )
                    assert response.status_code == 200
                    assert any(
                        row["role"] == "CORE" for row in response.json()["ingredients"]
                    )

            async def ready(foods, tools):
                query = {
                    "user_ingredients": foods,
                    "user_equipment": tools,
                    "limit": 100,
                }
                result = (
                    (await client.post("/api/v1/recommendations", json=query))
                    .raise_for_status()
                    .json()
                )
                return {r["recipe_id"] for r in result["can_cook_now"]}

            sandwich = ["peanut_butter", "flash:0b49cb29a5be5a730ae0424c"]
            assert 5744 not in await ready(sandwich, [])
            assert 5744 in await ready(sandwich + ["bread"], [])
            assert 6197 in await ready(["carrot", "olive_oil"], ["oven"])
            assert 6197 not in await ready(["carrot", "olive_oil"], [])
            assert 6197 not in await ready(["olive_oil"], ["oven"])
            assert 3356 in await ready(["bacon"], ["oven"])
            assert 22862 in await ready(["速冻汤圆"], [])

    asyncio.run(verify())
    gate["inspect"](path, users, "rc")
    from datetime import date

    from scripts.user_database import backup

    backup(users, tmp_path, date.today())
    runpy.run_path("deploy/restore-drill.py")["drill"](tmp_path)
    with sqlite3.connect(users) as con:
        con.execute("INSERT INTO cookwhat_favorites VALUES ('fake',-1)")
    with pytest.raises(SystemExit, match="foreign keys"):
        gate["inspect"](path, users, "rc")
    with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as db:
        patch.validate(db)
