"""One event-loop-owned queue. Workers rotate at photo boundaries."""
import asyncio
import io
import json
import os
from collections import deque
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from threading import Event
from time import monotonic
from typing import Annotated
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException, Request
from PIL import Image, ImageOps
from starlette.requests import ClientDisconnect

from .upload import MAX_BATCH, MAX_FILES, MAX_PHOTO, photo_sizes

MAX_PIXELS = 25_000_000
TERMINAL = {"complete", "cancelled", "timeout"}


class PhotoRejected(ValueError):
    pass


def prepare_photo(data):
    with Image.open(io.BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as raw:
        if raw.width * raw.height > MAX_PIXELS:
            raise PhotoRejected("photo_resolution")
        # Inspect the primary image only, including WebP containers and JPEGs with
        # embedded secondary images such as gain maps or previews.
        image = ImageOps.exif_transpose(raw).convert("RGB")
    image.info.clear()
    image.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
    return image


def infer(provider, data, phase, cancelled, *, experimental=False):
    phase("preprocessing")
    try:
        image = prepare_photo(data)
    except PhotoRejected as error:
        return {"error": str(error)}
    except Image.DecompressionBombError:
        return {"error": "photo_resolution"}
    except (OSError, ValueError, SyntaxError):
        return {"error": "invalid_image"}
    with image:
        phase("inference")
        progressive = getattr(provider, "recognize_with_progress", None)
        if progressive and experimental:
            candidates = progressive(image, phase, cancelled, experimental=True)
        else:
            candidates = progressive(image, phase, cancelled) if progressive else provider(image)
        phase("organizing")
        return {"candidates": candidates, "outcome": "candidates" if candidates else "no_confident_candidates"}

@dataclass(eq=False)
class Job:
    owner: str
    photos: deque
    deadline: float
    total: int
    experimental: bool = False
    id: str = field(default_factory=lambda: uuid4().hex)
    status: str = "queued"
    results: list = field(default_factory=list)
    running: bool = False
    cancelled: Event = field(default_factory=Event)
    queued_at: float = field(default_factory=monotonic)
    expires: float = float("inf")


def create_service(factory, *, workers=1, capacity=4, ttl=180, queue_timeout=60,
                   infer_timeout=12, fatal_timeout=None, supported_classes=(), experimental_classes=(), experimental_default=False):
    if min(workers, capacity, ttl, queue_timeout, infer_timeout) <= 0 or workers > capacity:
        raise ValueError("Invalid vision resource limits")
    jobs = {}
    uploads = set()
    queue = deque()
    durations = deque(maxlen=32)
    wake = asyncio.Event()

    def finish(job, status):
        job.photos.clear()
        job.status = status
        job.expires = monotonic() + ttl
        if status != "complete":
            job.cancelled.set()
            job.results.clear()
        if job in queue:
            queue.remove(job)

    async def reap():
        while True:
            await asyncio.sleep(.2)
            now = monotonic()
            for job in list(jobs.values()):
                if job.status == "queued" and job.deadline <= now:
                    finish(job, "timeout")
                if not job.running and job.expires <= now:
                    del jobs[job.id]

    async def work(provider):
        loop = asyncio.get_running_loop()
        while True:
            if not queue:
                wake.clear()
                await wake.wait()
                continue
            job = queue.popleft()
            if job.deadline <= monotonic():
                finish(job, "timeout")
                continue
            job.running = True
            job.status = "preprocessing"
            start = monotonic()
            stages = {}

            def phase(status, current=job, timing=stages):
                timing[status] = monotonic()
                if current.status not in TERMINAL:
                    current.status = status

            data = job.photos.popleft()
            progress = partial(loop.call_soon_threadsafe, phase)
            call = asyncio.create_task(asyncio.to_thread(infer, provider, data, progress, job.cancelled.is_set,
                                                               experimental=job.experimental))
            del data
            try:
                done, _ = await asyncio.wait({call}, timeout=infer_timeout)
                if not done:
                    finish(job, "timeout")
                    if fatal_timeout:
                        fatal_timeout()
                result = await asyncio.shield(call)
            except asyncio.CancelledError:
                await asyncio.gather(call, return_exceptions=True)
                raise
            except Exception:
                result = {"error": "vision_failed"}
            finally:
                job.running = False
            if job.status in TERMINAL:
                continue
            ended = monotonic()
            durations.append(ended - start)
            result["timing_ms"] = {
                "queue": round((start - job.queued_at) * 1000),
                "processing": round((ended - start) * 1000),
            }
            if "organizing" in stages:
                result["timing_ms"].update(
                    preprocessing=round((stages["inference"] - start) * 1000),
                    inference=round((stages["organizing"] - stages["inference"]) * 1000),
                )
            job.results.append(result)
            if job.photos:
                job.queued_at = monotonic()
                job.deadline = job.queued_at + queue_timeout
                job.status = "queued"
                queue.append(job)
                wake.set()
            else:
                finish(job, "complete")

    @asynccontextmanager
    async def lifespan(app):
        providers = [await asyncio.to_thread(factory) for _ in range(workers)]
        tasks = [asyncio.create_task(work(provider)) for provider in providers]
        tasks.append(asyncio.create_task(reap()))
        try:
            yield
        finally:
            queue.clear()
            for job in jobs.values():
                finish(job, "cancelled")
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            jobs.clear()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    owner_header = Annotated[str, Header(alias="X-Vision-Owner", pattern=r"^[a-f0-9]{64}$")]

    def snapshot(job):
        position = queue.index(job) + 1 if job.status == "queued" else None
        wait = None
        if position is not None and len(durations) >= 5:
            running = sum(other.running for other in jobs.values())
            wait = round((running + position - 1) * (sum(durations) / len(durations)) / workers)
        return dict(id=job.id, status=job.status, total=job.total, completed=len(job.results),
                    photos=job.results, queue_position=position, estimated_wait_seconds=wait)

    @app.get("/status")
    async def status():
        return dict(available=True, max_files=MAX_FILES, max_photo_bytes=MAX_PHOTO, max_batch_bytes=MAX_BATCH,
                    supported_classes=supported_classes, experimental_classes=experimental_classes,
                    experimental_default=experimental_default)

    @app.post("/jobs", status_code=202)
    async def create(request: Request, owner: owner_header, x_photo_sizes: Annotated[str, Header()]):
        sizes = photo_sizes(x_photo_sizes)
        active = [job for job in jobs.values() if job.running or job.status not in TERMINAL]
        if owner in uploads or any(job.owner == owner for job in active):
            raise HTTPException(429, "vision_owner_busy")
        if len(active) + len(uploads) >= capacity or len(jobs) >= capacity * 16:
            raise HTTPException(429, "vision_busy")

        uploads.add(owner)
        photos = deque()
        current = bytearray()
        try:
            async with asyncio.timeout(25):
                async for chunk in request.stream():
                    view = memoryview(chunk)
                    while view:
                        if len(photos) == len(sizes):
                            raise HTTPException(400, "invalid_photo_sizes")
                        take = min(len(view), sizes[len(photos)] - len(current))
                        current.extend(view[:take])
                        view = view[take:]
                        if len(current) == sizes[len(photos)]:
                            photos.append(current)
                            current = bytearray()
            if len(photos) != len(sizes):
                raise HTTPException(400, "invalid_photo_sizes")
            experimental = request.headers.get("x-vision-experimental")
            job = Job(owner, photos, monotonic() + queue_timeout, len(sizes),
                      experimental=bool(experimental_classes and
                                        (experimental_default if experimental is None else experimental == "1")))
            jobs[job.id] = job
            queue.append(job)
            wake.set()
            return snapshot(job)
        except TimeoutError:
            raise HTTPException(408, "upload_timeout") from None
        except ClientDisconnect:
            raise HTTPException(400, "upload_disconnected") from None
        finally:
            uploads.discard(owner)

    def owned(identifier, owner):
        job = jobs.get(identifier)
        if not job or job.owner != owner or job.expires <= monotonic():
            raise HTTPException(404, "vision_job_not_found")
        return job

    @app.get("/jobs/{identifier}")
    async def result(identifier: str, owner: owner_header):
        return snapshot(owned(identifier, owner))

    @app.post("/jobs/{identifier}/cancel")
    async def cancel(identifier: str, owner: owner_header):
        job = owned(identifier, owner)
        if job.status not in TERMINAL:
            finish(job, "cancelled")
        return snapshot(job)

    return app


def service_from_environment():
    from .runtime import load_provider

    config = json.loads(Path(os.environ["COOKWHAT_VISION_MANIFEST"]).read_text())
    thresholds = config.get("thresholds", {})
    supported = [key for key in config["classes"] if thresholds.get(key, 0) is not None]
    supported.extend(config.get("prototype_enabled", []))
    for extension in config.get("prototype_extensions", []):
        supported.extend(extension["prototype_enabled"])
    experimental = [key for bank in config.get("experimental_extensions", [])
                    for key in bank["prototype_enabled"]]
    return create_service(load_provider, supported_classes=supported, experimental_classes=experimental,
                          experimental_default=config.get("experimental_default", False), workers=int(os.getenv("COOKWHAT_VISION_WORKERS", "1")),
                          capacity=int(os.getenv("COOKWHAT_VISION_CAPACITY", "4")),
                          ttl=int(os.getenv("COOKWHAT_VISION_TTL", "180")),
                          queue_timeout=int(os.getenv("COOKWHAT_QUEUE_TIMEOUT", "60")),
                          infer_timeout=int(os.getenv("COOKWHAT_INFER_TIMEOUT", "12")),
                          fatal_timeout=lambda: os._exit(75))
