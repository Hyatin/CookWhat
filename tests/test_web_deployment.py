import asyncio

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.app.database.seed import seed_all
from backend.app.domain.models import Base
from backend.app.web.app import create_app
from backend.app.web.boundary import PublicBoundary, normalize_base


@pytest.mark.parametrize("base", ["", "/cook"])
def test_deployment_paths(tmp_path, base):
    database = tmp_path / "recipes.db"
    engine = create_engine(f"sqlite:///{database}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        seed_all(session)
        session.commit()
    engine.dispose()
    initial_bytes = database.read_bytes()

    async def verify():
        app = create_app(database, base_path=base, vision_factory=(lambda: None) if base else None)
        async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://cookwhat"
        ) as client:
            for path in {"/", base or "/", base + "/"}:
                page = await client.get(path)
                assert page.status_code == 200 and f'href="{base}/static/style.css"' in page.text
                assert f'href="{base}/static/hyatin-design-tokens.css"' in page.text
                assert '<html lang="zh-CN" class="hy-cookwhat">' in page.text
                assert '<option value="chinese" data-zh=' in page.text
            script = await client.get(base + "/static/app.js")
            assert script.status_code == 200 and script.headers["cache-control"] == "no-store"
            assert "1.3.10 Beta" not in script.text
            assert "supported_ingredients" in script.text and "experimental_ingredients" in script.text
            assert "standard classes" in script.text and "optional Beta classes" in script.text
            illustration = await client.get(base + "/static/illustrations/plate.svg")
            assert illustration.status_code == 200
            assert illustration.headers["cache-control"] == "public, max-age=86400"
            outside = await client.get(base + f"/api/v1/recipes/{2**63}")
            assert outside.status_code == 404
            assert outside.json() == {"error": {"code": "recipe_not_found"}}
            private = await client.get(base + "/api/v1/recipes/1?image=480")
            assert private.status_code == 404 and private.headers["cache-control"] == "no-store"
            for asset in ["hyatin-design-tokens.css", "fonts/geist-latin.woff2", "fonts/geist-mono-latin.woff2"]:
                assert (await client.get(base + "/static/" + asset)).status_code == 200
            assert (await client.head(base + "/api/v1/health")).status_code == 200
            result = await client.post(base + "/api/v1/recommendations",
                json={"user_ingredients":["tomato","egg"],"user_equipment":["wok"]})
            recipe = result.json()["can_cook_now"][0]["recipe_id"]
            assert (await client.get(base + f"/api/v1/recipes/{recipe}")).json()["steps"]
            for route in ["docs", "redoc", "openapi.json", "admin", "debug"]:
                assert (await client.get(base + "/" + route)).status_code == 404
            assert (await client.post(base + "/api/v1/recommendations", content=b"x"*32769)).status_code == 413
            if base:
                assert (await client.get(base + "/api/v1/vision/status")).status_code == 404
                assert (await client.post(base + "/api/v1/vision/recognize")).status_code == 404
    asyncio.run(verify())
    assert database.read_bytes() == initial_bytes


def test_api_budget():
    async def verify():
        release = asyncio.Event()
        async def handler(scope, receive, send):
            await release.wait()
            await send({"type":"http.response.start","status":200,"headers":[]})
            await send({"type":"http.response.body","body":b"ok"})
        app = PublicBoundary(handler, rate=1, concurrent=1, timeout=.01)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://cookwhat") as client:
            assert (await client.get("/api/v1/health")).status_code == 504
            assert len(app.pending) == 1
            app.rate = 2
            assert (await client.get("/api/v1/health")).status_code == 503
            release.set()
            await asyncio.gather(*app.pending)
            app.rate = 1
            assert (await client.get("/api/v1/health")).status_code == 429
    asyncio.run(verify())
    with pytest.raises(ValueError):
        normalize_base("//hyatin.com")
