import asyncio
import io
import threading
from contextlib import asynccontextmanager

import httpx
from fastapi.testclient import TestClient
from PIL import Image

from backend.app.vision.jobs import create_service
from backend.app.web.vision_gateway import gateway


def image(color):
    data = io.BytesIO()
    Image.new("RGB", (20, 20), color).save(data, "PNG")
    return data.getvalue()


async def wait_for(client, identifier, owner, states):
    async with asyncio.timeout(3):
        while True:
            result = (await client.get("/jobs/" + identifier, headers=owner)).json()
            if result["status"] in states:
                return result
            await asyncio.sleep(.01)


def test_rotates_photos_and_enforces_job_isolation():
    release = threading.Event()
    entered = threading.Event()
    colors = []

    def provider(im):
        color = im.getpixel((0, 0))
        colors.append(color)
        if color == (255, 0, 0):
            entered.set()
            assert release.wait(3)
        return ["tomato"]

    async def run():
        service = create_service(lambda: provider, capacity=2)
        a, b, c = [{"X-Vision-Owner": key * 64} for key in "abc"]
        red, blue, green = image("red"), image("blue"), image("lime")
        async with service.router.lifespan_context(service):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=service), base_url="http://vision") as client:
                first = await client.post("/jobs", content=red + green,
                                          headers={**a, "X-Photo-Sizes": f"{len(red)},{len(green)}"})
                assert first.status_code == 202
                identifier = first.json()["id"]
                assert await asyncio.to_thread(entered.wait, 2)
                second = await client.post("/jobs", content=blue, headers={**b, "X-Photo-Sizes": str(len(blue))})
                assert second.json()["queue_position"] == 1
                assert (await client.get("/jobs/" + identifier, headers=b)).status_code == 404
                assert (await client.post("/jobs/" + identifier + "/cancel", headers=b)).status_code == 404
                assert (await client.post("/jobs", content=blue, headers={**c, "X-Photo-Sizes": str(len(blue))})).status_code == 429
                release.set()
                result = await wait_for(client, identifier, a, {"complete"})
                assert result["completed"] == 2
                assert colors == [(255, 0, 0), (0, 0, 255), (0, 255, 0)]
    asyncio.run(run())


def test_cancellation_keeps_worker_reserved_until_native_call_returns():
    release = threading.Event()
    entered = threading.Event()

    def provider(im):
        entered.set()
        assert release.wait(3)
        return ["egg"]

    async def run():
        service = create_service(lambda: provider, capacity=1, ttl=.25)
        owner = {"X-Vision-Owner": "a" * 64}
        photo = image("white")
        async with service.router.lifespan_context(service):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=service), base_url="http://vision") as client:
                headers = {**owner, "X-Photo-Sizes": str(len(photo))}
                created = await client.post("/jobs", content=photo, headers=headers)
                identifier = created.json()["id"]
                assert await asyncio.to_thread(entered.wait, 2)
                cancelled = await client.post("/jobs/" + identifier + "/cancel", headers=owner)
                assert cancelled.json()["status"] == "cancelled"
                assert (await client.post("/jobs", content=photo, headers=headers)).status_code == 429
                release.set()
                await asyncio.sleep(.4)
                assert (await client.get("/jobs/" + identifier, headers=owner)).status_code == 404
    asyncio.run(run())


def test_gateway_cookie_upload_and_partial_error():
    from fastapi import FastAPI

    service = create_service(lambda: lambda im: ["egg"], supported_classes=["egg"])

    @asynccontextmanager
    async def lifespan(app):
        async with service.router.lifespan_context(service):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=service), base_url="http://vision") as peer:
                app.state.vision_client = peer
                yield

    app = FastAPI(lifespan=lifespan)
    app.include_router(gateway("", "https://cook.example", lambda req, key, locale: {"id": key, "name": locale}))
    prefix = "/api/v1/vision"
    body = image("white")
    headers = {"Content-Type": "application/octet-stream", "X-Photo-Sizes": f"{len(body)},3",
               "Origin": "https://cook.example", "X-CookWhat-CSRF": "1"}
    with TestClient(app, base_url="https://cook.example") as browser:
        assert browser.post(prefix + "/jobs", content=body + b"bad", headers=headers).status_code == 403
        capability = browser.get(prefix + "/status?locale=en")
        assert capability.json()["supported_ingredients"] == [{"id": "egg", "name": "en"}]
        assert "HttpOnly" in capability.headers["Set-Cookie"]
        assert "Secure" in capability.headers["Set-Cookie"]
        assert browser.post(prefix + "/jobs", content=body, headers=headers).status_code == 400
        job = browser.post(prefix + "/jobs", content=body + b"bad", headers=headers)
        assert job.status_code == 202
        url = prefix + "/jobs/" + job.json()["id"] + "?locale=en"
        assert browser.get(url, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
        assert browser.portal.call(wait_for, app.state.vision_client, job.json()["id"],
                                   {"X-Vision-Owner": browser.cookies["cw_vision"]}, {"complete"})
        first, second = browser.get(url).json()["photos"]
        assert first["candidates"] == [{"id": "egg", "name": "en"}]
        assert first["timing_ms"]["inference"] >= 0
        assert second["error"] == "invalid_image"


def test_native_and_queue_timeouts_discard_pending_photos():
    release = threading.Event()
    entered = threading.Event()
    calls = []

    def provider(im):
        calls.append(im.getpixel((0, 0)))
        entered.set()
        release.wait(3)
        return ["egg"]

    async def run():
        service = create_service(lambda: provider, capacity=2, queue_timeout=.04, infer_timeout=.08)
        a, b = [{"X-Vision-Owner": key * 64} for key in "ab"]
        photo = image("white")
        async with service.router.lifespan_context(service):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=service), base_url="http://vision") as client:
                first = await client.post("/jobs", content=photo, headers={**a, "X-Photo-Sizes": str(len(photo))})
                assert await asyncio.to_thread(entered.wait, 2)
                second = await client.post("/jobs", content=photo, headers={**b, "X-Photo-Sizes": str(len(photo))})
                for job, owner in ((first, a), (second, b)):
                    result = await wait_for(client, job.json()["id"], owner, {"timeout"})
                    assert result["photos"] == []
                release.set()
                assert len(calls) == 1
    asyncio.run(run())
