"""Public URL normalization and per-worker API budgets."""
import asyncio
import re
from collections import deque
from time import monotonic

from starlette.responses import JSONResponse

from .accounts import PREFIX, READ, WRITE


def normalize_base(value):
    if value in ("", "/"):
        return ""
    if not re.fullmatch(r"/[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*/?", value):
        raise ValueError("Invalid COOKWHAT_BASE_PATH")
    return value.rstrip("/")


class PublicBoundary:
    def __init__(self, app, base="", public=False, rate=600, concurrent=8, timeout=12, account_routes=False, vision_routes=False):
        self.app = app
        self.base = base
        self.account_routes = account_routes
        self.vision_routes = vision_routes
        self.public = public
        self.rate = rate
        self.concurrent = concurrent
        self.timeout = timeout
        self.requests = deque()
        self.pending = set()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope["path"]
        if self.base and (path == self.base or path.startswith(self.base + "/")):
            path = path[len(self.base):] or "/"
            scope = {**scope, "path": path, "raw_path": path.encode("utf-8")}

        async def reject(status, code, retry=None):
            headers = {"Cache-Control": "no-store"}
            if retry:
                headers["Retry-After"] = str(retry)
            await JSONResponse({"error": {"code": code}}, status, headers=headers)(scope, receive, send)

        if self.public:
            if path == "/api/v1/recommendations":
                methods = {"POST"}
            elif self.vision_routes and path in {"/api/v1/vision/status", "/api/v1/vision/jobs", "/api/v1/vision/feedback"}:
                methods = {"GET"} if path.endswith("/status") else {"POST"}
            elif self.vision_routes and re.fullmatch(r"/api/v1/vision/jobs/[a-f0-9]{32}(/cancel)?", path):
                methods = {"POST"} if path.endswith("/cancel") else {"GET"}
            elif self.account_routes and path.startswith(PREFIX + "/"):
                action = path.removeprefix(PREFIX + "/")
                methods = ({"GET"} if action in READ else set()) | ({"POST"} if action in WRITE else set())
                if not methods:
                    return await reject(404, "not_found")
            elif (path in {"/", "/api/v1/health", "/api/v1/ingredients/search",
                           "/api/v1/equipment", "/api/v1/seasoning-profiles", "/api/v1/cuisines"}
                  or path.startswith("/static/") or re.fullmatch(r"/api/v1/recipes/[0-9]+(?:/image/(?:480|960))?", path)):
                methods = {"GET", "HEAD"}
            else:
                return await reject(404, "not_found")
            if scope["method"] not in methods:
                return await reject(405, "method_not_allowed")
        if not path.startswith("/api/") or path.startswith("/api/v1/vision/"):
            return await self.app(scope, receive, send)

        now = monotonic()
        while self.requests and now - self.requests[0] >= 60:
            self.requests.popleft()
        if len(self.requests) >= self.rate:
            return await reject(429, "rate_limited", 60)
        if len(self.pending) >= self.concurrent:
            return await reject(503, "api_busy", 1)
        self.requests.append(now)

        started = expired = False

        async def forward(message):
            nonlocal started
            if expired:
                return
            started |= message["type"] == "http.response.start"
            await send(message)

        task = asyncio.create_task(self.app(scope, receive, forward))
        self.pending.add(task)
        def finished(job):
            self.pending.discard(job)
            if not job.cancelled():
                job.exception()
        task.add_done_callback(finished)
        done, _ = await asyncio.wait({task}, timeout=self.timeout)
        if not done and not started:
            expired = True
            return await reject(504, "api_timeout")
        await task
