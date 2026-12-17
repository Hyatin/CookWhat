"""Same-origin browser sessions and bounded streaming to a private socket."""
import asyncio
import json
import os
import re
import secrets
from collections import deque
from pathlib import Path
from time import monotonic

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from starlette.requests import ClientDisconnect

from backend.app.vision.upload import photo_sizes

PREFIX = "/api/v1/vision"
COOKIE = "cw_vision"
OWNER = re.compile(r"[a-f0-9]{64}")


def gateway(base, site_origin, ingredient):
    router = APIRouter(prefix=PREFIX)
    recent = deque()
    feedback_times = deque()
    incoming = set()

    def owner_for(request):
        owner = request.cookies.get(COOKIE, "")
        return owner if OWNER.fullmatch(owner) else None

    def check_origin(request):
        if request.headers.get("sec-fetch-site") not in (None, "same-origin", "none"):
            raise HTTPException(403, "invalid_origin")
        origin = request.headers.get("origin")
        expected = site_origin or str(request.base_url).rstrip("/")
        if origin is not None and origin != expected:
            raise HTTPException(403, "invalid_origin")
        if site_origin and request.method == "POST" and (origin != expected or request.headers.get("x-cookwhat-csrf") != "1"):
            raise HTTPException(403, "invalid_origin")

    async def proxy(request, path, owner=None, **options):
        headers = options.pop("headers", {})
        if owner:
            headers["X-Vision-Owner"] = owner
        try:
            response = await request.app.state.vision_client.request(request.method, path, headers=headers, **options)
        except ClientDisconnect:
            raise HTTPException(400, "upload_disconnected") from None
        except (httpx.HTTPError, TimeoutError):
            raise HTTPException(503, "vision_unavailable") from None
        data = response.json()
        if response.is_error:
            raise HTTPException(response.status_code, data.get("detail", "vision_failed"))
        return data

    @router.get("/status")
    async def status(request: Request, response: Response, locale: str = "zh-CN"):
        check_origin(request)
        try:
            limits = await proxy(request, "/status", timeout=1)
        except HTTPException:
            return {"available": False}
        if not owner_for(request):
            response.set_cookie(COOKIE, secrets.token_hex(32), httponly=True, secure=bool(site_origin and site_origin.startswith("https:")),
                                samesite="strict", path=base + PREFIX, max_age=86400)
        locale = locale if locale == "en" else "zh-CN"
        supported = [item for key in limits.pop("supported_classes", [])
                     if (item := ingredient(request, key, locale)) is not None]
        experimental = [item for key in limits.pop("experimental_classes", [])
                        if (item := ingredient(request, key, locale)) is not None]
        return dict(limits, asynchronous=True, supported_ingredients=supported,
                    experimental_ingredients=experimental,
                    feedback=bool(os.getenv("COOKWHAT_VISION_FEEDBACK")), model_version=os.getenv("COOKWHAT_VISION_VERSION"))

    @router.post("/feedback", status_code=204)
    async def feedback(request: Request):
        destination = os.getenv("COOKWHAT_VISION_FEEDBACK")
        if not destination:
            raise HTTPException(404, "not_found")
        check_origin(request)
        if not owner_for(request):
            raise HTTPException(403, "vision_session_required")
        if request.headers.get("content-type") != "application/json":
            raise HTTPException(415, "invalid_feedback")
        now = monotonic()
        while feedback_times and now - feedback_times[0] >= 60:
            feedback_times.popleft()
        if len(feedback_times) >= 60:
            raise HTTPException(429, "vision_busy")
        feedback_times.append(now)
        body = bytearray()
        try:
            async with asyncio.timeout(3):
                async for chunk in request.stream():
                    if len(body) + len(chunk) > 512:
                        raise HTTPException(413, "body_too_large")
                    body.extend(chunk)
            entry = json.loads(body)
        except (ValueError, ClientDisconnect, TimeoutError):
            raise HTTPException(400, "invalid_feedback") from None
        if (not isinstance(entry, dict) or set(entry) != {"consent", "action", "ingredient_id"}
                or entry["consent"] is not True or entry["action"] not in ("confirm", "remove", "change")
                or not isinstance(entry["ingredient_id"], str)
                or ingredient(request, entry["ingredient_id"], "en") is None):
            raise HTTPException(400, "invalid_feedback")
        path = Path(destination)
        if path.exists() and path.stat().st_size >= 2 * 1024 * 1024:
            raise HTTPException(503, "feedback_full")
        record = {"action": entry["action"], "ingredient_id": entry["ingredient_id"],
                  "model_version": os.getenv("COOKWHAT_VISION_VERSION")}
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")
        return Response(status_code=204)

    @router.post("/jobs", status_code=202)
    async def create(request: Request):
        check_origin(request)
        owner = owner_for(request)
        if not owner:
            raise HTTPException(403, "vision_session_required")
        if request.headers.get("content-type") != "application/octet-stream":
            raise HTTPException(415, "invalid_image")
        framing = request.headers.get("x-photo-sizes", "")
        limit = sum(photo_sizes(framing))
        declared = request.headers.get("content-length")
        if declared is not None and declared != str(limit):
            raise HTTPException(400, "invalid_photo_sizes")
        now = monotonic()
        while recent and recent[0] <= now - 60:
            recent.popleft()
        if len(recent) >= 24 or owner in incoming or len(incoming) >= 4:
            raise HTTPException(429, "vision_busy")

        async def chunks():
            remaining = limit
            async for chunk in request.stream():
                if not chunk:
                    continue
                remaining -= len(chunk)
                if remaining < 0:
                    raise HTTPException(400, "invalid_photo_sizes")
                yield chunk
            if remaining:
                raise HTTPException(400, "invalid_photo_sizes")

        recent.append(now)
        incoming.add(owner)
        try:
            async with asyncio.timeout(23):
                headers = {"X-Photo-Sizes": framing, "Content-Type": "application/octet-stream"}
                experimental = request.query_params.get("experimental")
                if experimental is None:
                    experimental = request.headers.get("x-vision-experimental")
                if experimental in {"0", "1"}:
                    headers["X-Vision-Experimental"] = experimental
                return await proxy(request, "/jobs", owner, content=chunks(), headers=headers)
        except TimeoutError:
            raise HTTPException(408, "upload_timeout") from None
        finally:
            incoming.discard(owner)

    async def job(request, identifier, locale, suffix=""):
        owner = owner_for(request)
        if not owner or not re.fullmatch(r"[a-f0-9]{32}", identifier):
            raise HTTPException(404, "vision_job_not_found")
        check_origin(request)
        data = await proxy(request, "/jobs/" + identifier + suffix, owner, timeout=2)
        for photo in data["photos"]:
            if "candidates" in photo:
                candidates = []
                for entry in photo["candidates"]:
                    key = entry["id"] if isinstance(entry, dict) else entry
                    item = ingredient(request, key, locale)
                    if item is not None:
                        if isinstance(entry, dict):
                            item["tier"] = entry["tier"]
                            if entry.get("alternatives"):
                                item["alternatives"] = [
                                    other for name in entry["alternatives"]
                                    if (other := ingredient(request, name, locale)) is not None
                                ]
                        candidates.append(item)
                if photo["candidates"] and not candidates:
                    photo["outcome"] = "filtered"
                photo["candidates"] = candidates
        return data

    @router.get("/jobs/{identifier}")
    async def result(request: Request, identifier: str, locale: str = "zh-CN"):
        return await job(request, identifier, locale if locale == "en" else "zh-CN")

    @router.post("/jobs/{identifier}/cancel")
    async def cancel(request: Request, identifier: str):
        return await job(request, identifier, "zh-CN", "/cancel")

    return router
