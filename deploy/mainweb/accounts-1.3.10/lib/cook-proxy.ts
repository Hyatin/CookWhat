import { NextRequest, NextResponse } from "next/server";
import { attachSession, bridgeEnabled, cookAssertion, identityFrom, sameOrigin, siteAuth } from "@/lib/site-auth";

/**
 * CookWhat public entry proxy — hyatin.com/cook → 127.0.0.1:8087
 *
 * Strict allowlist: only the documented public surface is forwarded.
 * Vision uses its own opt-in route allowlist. OpenAPI and docs stay private.
 * Mainweb verifies site sessions and forwards only signed identity assertions.
 *
 * Path contract (see MAINWEB_INTEGRATION_CONTRACT.md):
 * - Public page base: /cookwhat (canonical) and /cook (legacy page entry, redirected)
 * - Backend API and static asset paths stay under /cook/api/v1 and /cook/static
 * - Upstream routes stay root-mounted; this proxy strips the /cook prefix.
 */

const UPSTREAM_ORIGIN = process.env.COOKWHAT_UPSTREAM ?? "http://127.0.0.1:8087";
const VISION_API_BASE = "/cook";
const CANONICAL_APP_PATH = "/cookwhat";
const CANONICAL_URL = "https://hyatin.com/cookwhat";
const MAX_POST_BYTES = 32 * 1024;
const TIMEOUT_MS_GET = 15_000;
const TIMEOUT_MS_POST = 30_000;
/** Body read deadline at the proxy, before upstream rate limiting is reached. */
const TIMEOUT_MS_BODY_READ = 5_000;

type Method = "GET" | "HEAD" | "POST";

/** Headers forwarded to CookWhat. Deliberately excludes cookie/authorization. */
const REQUEST_HEADER_ALLOWLIST = [
  "accept",
  "accept-language",
  "content-type",
  "if-none-match",
  "if-modified-since",
] as const;

/**
 * Headers copied back from CookWhat. Drops set-cookie and hop-by-hop headers.
 *
 * `content-length` is intentionally NOT copied: the upstream fetch may
 * auto-decompress the body, so the upstream length can disagree with the
 * bytes actually forwarded. The runtime frames the response instead.
 */
const RESPONSE_HEADER_ALLOWLIST = [
  "content-type",
  "content-language",
  "cache-control",
  "etag",
  "last-modified",
  "content-security-policy",
  "x-content-type-options",
  "referrer-policy",
  "retry-after",
  "allow",
] as const;

const API_WHITELIST: Record<string, readonly Method[]> = {
  "/api/v1/health": ["GET", "HEAD"],
  "/api/v1/ingredients/search": ["GET", "HEAD"],
  "/api/v1/equipment": ["GET", "HEAD"],
  "/api/v1/seasoning-profiles": ["GET", "HEAD"],
  "/api/v1/recommendations": ["POST"],
};

const ACCOUNT = "/api/v1/account/";
const LOCAL_AUTH = new Set([
  "login", "register", "logout", "session",
  "verify-register", "resend-code", "forgot-password", "reset-password",
]);
const ACCOUNT_METHODS: Record<string, readonly Method[]> = {
  session: ["GET"], register: ["POST"], login: ["POST"], logout: ["POST"],
  "verify-register": ["POST"], "resend-code": ["POST"], "forgot-password": ["POST"], "reset-password": ["POST"],
  kitchen: ["GET", "POST"], favorites: ["GET", "POST"], options: ["GET"],
};
const privateTimes: number[] = [];
function privateBudget() {
  const now = Date.now();
  while (privateTimes.length && privateTimes[0] <= now - 60_000) privateTimes.shift();
  if (privateTimes.length >= 360) return false;
  privateTimes.push(now);
  return true;
}

function jsonError(status: number, code: string): Response {
  return new Response(JSON.stringify({ error: { code } }), {
    status,
    headers: {
      "content-type": "application/json; charset=utf-8",
      "cache-control": "no-store",
      "x-content-type-options": "nosniff",
    },
  });
}

function wantsHtml(req: NextRequest): boolean {
  return (req.headers.get("accept") ?? "").includes("text/html");
}

/** Mainweb-styled fallback when CookWhat is down. Keeps the homepage untouched. */
function unavailablePage(): Response {
  const html = `<!DOCTYPE html>
<html lang="zh-CN"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>CookWhat · 暂时不可用</title>
<style>
  :root { color-scheme: light dark; --bg: oklch(1 0 0); --fg: oklch(0.145 0 0); --muted: oklch(0.556 0 0); --primary: oklch(0.55 0.2 250); --border: oklch(0.922 0 0); --card: oklch(1 0 0); }
  @media (prefers-color-scheme: dark) {
    :root { --bg: oklch(0.13 0.01 260); --fg: oklch(0.95 0 0); --muted: oklch(0.7 0 0); --primary: oklch(0.65 0.2 250); --border: oklch(0.28 0.01 260); --card: oklch(0.18 0.01 260); }
  }
  * { box-sizing: border-box; }
  body { margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center;
    background: var(--bg); color: var(--fg); font-family: ui-sans-serif, system-ui, "Segoe UI", Roboto, "PingFang SC", "Microsoft YaHei", sans-serif; padding: 24px; }
  .card { width: 100%; max-width: 28rem; border: 1px solid var(--border); border-radius: 0.75rem; background: var(--card); padding: 2rem; }
  h1 { margin: 0 0 0.75rem; font-size: 1.25rem; letter-spacing: -0.01em; }
  p { margin: 0 0 0.5rem; color: var(--muted); font-size: 0.925rem; line-height: 1.6; }
  .actions { display: flex; flex-wrap: wrap; gap: 0.75rem; margin-top: 1.5rem; }
  a { display: inline-flex; align-items: center; border-radius: 0.5rem; padding: 0.55rem 1rem; font-size: 0.875rem; text-decoration: none; }
  a.primary { background: var(--primary); color: oklch(0.985 0 0); }
  a.ghost { border: 1px solid var(--border); color: var(--fg); }
  a:hover { opacity: 0.9; }
</style></head>
<body><div class="card">
  <h1>CookWhat 暂时不可用</h1>
  <p>应用服务当前无法访问，个人主页的其他页面不受影响。</p>
  <p>请稍后重试；若问题持续，请联系站点管理员。</p>
  <div class="actions">
    <a class="primary" href="${CANONICAL_APP_PATH}">重新加载</a>
    <a class="ghost" href="/">返回个人主页</a>
    <a class="ghost" href="/projects">查看项目介绍</a>
  </div>
</div></body></html>`;
  return new Response(html, {
    status: 503,
    headers: {
      "content-type": "text/html; charset=utf-8",
      "cache-control": "no-store",
      "x-content-type-options": "nosniff",
      "referrer-policy": "no-referrer",
    },
  });
}

/**
 * Validate and normalize the sub-path after /cook.
 * Rejects traversal, backslashes, NUL, and malformed percent-encoding.
 * Returns upstream path segments (re-encoded, safe to join).
 */
function safeSegments(rawPath: string): string[] | null {
  let decoded: string;
  try {
    decoded = decodeURIComponent(rawPath);
  } catch {
    return null;
  }
  if (decoded.includes("\\") || decoded.includes("\0")) return null;
  // A second decode must not reveal traversal either (e.g. %252e%252e).
  let twice = decoded;
  try {
    twice = decodeURIComponent(decoded);
  } catch {
    twice = decoded;
  }
  for (const candidate of [decoded, twice]) {
    if (candidate.split("/").some((s) => s === ".." || s === ".")) return null;
  }
  return decoded
    .split("/")
    .filter((s) => s.length > 0)
    .map((s) => encodeURIComponent(s));
}

const VISION_PREFIX = "/api/v1/vision/";
const VISION_COOKIE = "cw_vision";
const OWNER_TOKEN = /^[a-f0-9]{64}$/;
let visionUploads = 0;
const visionTimes: number[] = [];
function visionBudget() {
  const now = Date.now();
  while (visionTimes.length && visionTimes[0] <= now - 60_000) visionTimes.shift();
  if (visionTimes.length >= 360) return false;
  visionTimes.push(now);
  return true;
}

function visionMethods(path: string): readonly Method[] | undefined {
  if (process.env.COOKWHAT_VISUAL_PROXY !== "1") return;
  if (path === VISION_PREFIX + "status") return ["GET"];
  if (path === VISION_PREFIX + "jobs") return ["POST"];
  if (path === VISION_PREFIX + "feedback") return ["POST"];
  if (/^\/api\/v1\/vision\/jobs\/[a-f0-9]{32}(\/cancel)?$/.test(path)) {
    return path.endsWith("/cancel") ? ["POST"] : ["GET"];
  }
}

async function proxyVision(req: NextRequest, path: string, method: Method): Promise<Response> {
  const requestSite = req.headers.get("sec-fetch-site");
  if ((requestSite && requestSite !== "same-origin" && requestSite !== "none")
      || (method === "POST" && !sameOrigin(req))) return jsonError(403, "csrf_rejected");
  if (!visionBudget()) return jsonError(429, "rate_limited");

  const headers = new Headers();
  const owner = req.cookies.get(VISION_COOKIE)?.value;
  if (owner && OWNER_TOKEN.test(owner)) headers.set("cookie", `${VISION_COOKIE}=${owner}`);
  const origin = req.headers.get("origin");
  if (origin) headers.set("origin", origin);
  if (method === "POST") headers.set("x-cookwhat-csrf", "1");
  if (requestSite) headers.set("sec-fetch-site", requestSite);

  let body: ReadableStream<Uint8Array> | undefined;
  const feedback = path === VISION_PREFIX + "feedback";
  let framingError = false;
  const upload = path === VISION_PREFIX + "jobs";
  if (upload) {
    if (!owner || !OWNER_TOKEN.test(owner)) return jsonError(403, "vision_session_required");
    if (visionUploads >= 4) return jsonError(429, "vision_busy");
    if (req.headers.get("content-type") !== "application/octet-stream") return jsonError(415, "invalid_image");
    const sizes = req.headers.get("x-photo-sizes") ?? "";
    if (!/^[1-9]\d{0,7}(,[1-9]\d{0,7}){0,3}$/.test(sizes)) return jsonError(400, "invalid_photo_sizes");
    const lengths = sizes.split(",").map(Number);
    const total = lengths.reduce((sum, size) => sum + size, 0);
    if (total > 16 * 1024 * 1024 || lengths.some(size => size > 8 * 1024 * 1024)) {
      return jsonError(413, "body_too_large");
    }
    const declared = req.headers.get("content-length");
    if (!req.body || (declared !== null && declared !== String(total))) return jsonError(400, "invalid_photo_sizes");
    headers.set("content-type", "application/octet-stream");
    headers.set("x-photo-sizes", sizes);
    let remaining = total;
    body = req.body.pipeThrough(new TransformStream<Uint8Array, Uint8Array>({
      transform(chunk, controller) {
        remaining -= chunk.byteLength;
        if (remaining < 0) {
          framingError = true;
          controller.error(new Error("invalid_photo_sizes"));
        } else {
          controller.enqueue(chunk);
        }
      },
      flush(controller) {
        if (remaining !== 0) {
          framingError = true;
          controller.error(new Error("invalid_photo_sizes"));
        }
      },
    }));
    visionUploads++;
  }

  if (feedback) {
    if (!owner || !OWNER_TOKEN.test(owner)) return jsonError(403, "vision_session_required");
    if (req.headers.get("content-type") !== "application/json") return jsonError(415, "invalid_feedback");
    const declared = req.headers.get("content-length") ?? "";
    if (!req.body || !/^[1-9]\d{0,2}$/.test(declared) || Number(declared) > 512) {
      return jsonError(413, "body_too_large");
    }
    let remaining = Number(declared);
    headers.set("content-type", "application/json");
    body = req.body.pipeThrough(new TransformStream<Uint8Array>({
      transform(chunk, controller) {
        remaining -= chunk.byteLength;
        if (remaining < 0) { framingError = true; controller.error(new Error("invalid_feedback")); }
        else controller.enqueue(chunk);
      },
      flush(controller) {
        if (remaining !== 0) { framingError = true; controller.error(new Error("invalid_feedback")); }
      },
    }));
  }

  const timeout = AbortSignal.timeout(upload ? 26_000 : 4_000);
  try {
    const streamOptions = body ? { body, duplex: "half" as const } : {};
    const upstream = await fetch(new URL(path + req.nextUrl.search, UPSTREAM_ORIGIN), {
      method, headers, ...streamOptions, redirect: "error", cache: "no-store",
      signal: AbortSignal.any([req.signal, timeout]),
    });
    const output = new Headers({ "cache-control": "no-store", "x-content-type-options": "nosniff" });
    for (const name of ["content-type", "retry-after", "referrer-policy"]) {
      const value = upstream.headers.get(name);
      if (value) output.set(name, value);
    }
    const response = new NextResponse(upstream.body, { status: upstream.status, headers: output });
    if (path === VISION_PREFIX + "status") {
      const token = upstream.headers.getSetCookie().map(value => /^cw_vision=([a-f0-9]{64});/.exec(value)?.[1]).find(Boolean);
      if (token) response.cookies.set(VISION_COOKIE, token, {
        httpOnly: true, secure: true, sameSite: "strict", path: VISION_API_BASE + VISION_PREFIX.slice(0, -1), maxAge: 86400,
      });
    }
    return response;
  } catch {
    if (framingError) return jsonError(400, "invalid_photo_sizes");
    if (timeout.aborted) return jsonError(504, "upstream_timeout");
    return jsonError(503, "vision_unavailable");
  } finally {
    if (upload) visionUploads--;
  }
}

function matchRoute(segments: string[]): { path: string; methods: readonly Method[] } | null {
  if (segments.length === 0) {
    return { path: "/", methods: ["GET", "HEAD"] };
  }
  const path = "/" + segments.join("/");
  if (segments[0] === "static") {
    return { path, methods: ["GET", "HEAD"] };
  }
  if (segments[0] === "api" && segments[1] === "v1") {
    // Recipes detail: /api/v1/recipes/{numeric id}
    if (segments.length === 4 && segments[2] === "recipes" && /^\d+$/.test(segments[3])) {
      return { path, methods: ["GET", "HEAD"] };
    }
    const vision = visionMethods(path);
    if (vision) return { path, methods: vision };
    const methodKey = path.startsWith(ACCOUNT) && bridgeEnabled() ? path.slice(ACCOUNT.length) : "";
    const methods = Object.hasOwn(ACCOUNT_METHODS, methodKey) ? ACCOUNT_METHODS[methodKey]
      : Object.hasOwn(API_WHITELIST, path) ? API_WHITELIST[path] : undefined;
    return methods ? { path, methods } : null;
  }
  return null;
}

/**
 * Stream the request body with a hard byte cap and read deadline.
 * Returns an ArrayBuffer on success, or a Response (413/408) on violation.
 */
async function readBodyCapped(
  req: NextRequest,
  limit: number,
  timeoutMs: number
): Promise<ArrayBuffer | Response> {
  const stream = req.body;
  if (!stream) return new ArrayBuffer(0);

  const reader = stream.getReader();
  const chunks: Uint8Array[] = [];
  let total = 0;

  const readAll = async (): Promise<ArrayBuffer | Response> => {
    try {
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        total += value.byteLength;
        if (total > limit) {
          await reader.cancel().catch(() => {});
          return jsonError(413, "body_too_large");
        }
        chunks.push(value);
      }
    } catch {
      return jsonError(408, "upload_timeout");
    }
    const out = new Uint8Array(total);
    let offset = 0;
    for (const chunk of chunks) {
      out.set(chunk, offset);
      offset += chunk.byteLength;
    }
    return out.buffer;
  };

  let timer: ReturnType<typeof setTimeout> | undefined;
  const timeout = new Promise<Response>((resolve) => {
    timer = setTimeout(() => {
      reader.cancel().catch(() => {});
      resolve(jsonError(408, "upload_timeout"));
    }, timeoutMs);
  });

  try {
    return await Promise.race([readAll(), timeout]);
  } finally {
    if (timer) clearTimeout(timer);
  }
}

async function proxy(req: NextRequest, method: Method, base: string): Promise<Response> {
  const pathname = req.nextUrl.pathname;
  // Defense in depth: only ever handle paths under the requested public base.
  if (pathname !== base && !pathname.startsWith(base + "/")) {
    return jsonError(400, "invalid_path");
  }
  let rawPath = pathname.slice(base.length);
  if (rawPath.startsWith("/")) rawPath = rawPath.slice(1);

  const segments = safeSegments(rawPath);
  if (!segments) return jsonError(400, "invalid_path");

  const route = matchRoute(segments);
  if (!route) return jsonError(404, "not_found");
  if (!route.methods.includes(method)) return jsonError(405, "method_not_allowed");

  if (route.path.startsWith(VISION_PREFIX)) return proxyVision(req, route.path, method);

  const action = route.path.startsWith(ACCOUNT) ? route.path.slice(ACCOUNT.length) : "";
  if (action && LOCAL_AUTH.has(action)) {
    if (!privateBudget()) return jsonError(429, "rate_limited");
    return siteAuth(req, action);
  }
  if (action && method === "POST" && !sameOrigin(req)) return jsonError(403, "csrf_rejected");
  const usesIdentity = bridgeEnabled() && Boolean(action || route.path === "/api/v1/recommendations"
    || route.path.startsWith("/api/v1/recipes/"));
  let check: Awaited<ReturnType<typeof identityFrom>> | undefined;
  if (usesIdentity) {
    if (action && !privateBudget()) return jsonError(429, "rate_limited");
    try { check = await identityFrom(req.cookies); }
    catch { return jsonError(503, "identity_unavailable"); }
  }

  const target = new URL(route.path + req.nextUrl.search, UPSTREAM_ORIGIN);

  const headers = new Headers();
  for (const name of REQUEST_HEADER_ALLOWLIST) {
    const value = req.headers.get(name);
    if (value) headers.set(name, value);
  }

  if (check?.identity) headers.set("x-cookwhat-site-identity", cookAssertion(check.identity));
  if (action && method === "POST") {
    for (const name of ["origin", "x-cookwhat-csrf", "x-cookwhat-session"]) {
      const value = req.headers.get(name);
      if (value) headers.set(name, value);
    }
  }

  let body: ArrayBuffer | undefined;
  if (method === "POST") {
    const declared = req.headers.get("content-length");
    if (declared !== null) {
      if (!/^\d+$/.test(declared)) return jsonError(400, "invalid_length");
      if (Number(declared) > MAX_POST_BYTES) return jsonError(413, "body_too_large");
    }
    // Hard cap while streaming: a lying or absent Content-Length must not
    // buffer unbounded data inside Next.js before CookWhat's own limits.
    const read = await readBodyCapped(req, MAX_POST_BYTES, TIMEOUT_MS_BODY_READ);
    if (read instanceof Response) return read;
    body = read;
  }

  const timeoutMs = method === "POST" ? TIMEOUT_MS_POST : TIMEOUT_MS_GET;
  let upstream: Response;
  try {
    upstream = await fetch(target, {
      method,
      headers,
      body,
      redirect: "manual",
      cache: "no-store",
      signal: AbortSignal.timeout(timeoutMs),
    });
  } catch (err) {
    const timedOut =
      err instanceof Error && (err.name === "TimeoutError" || err.name === "AbortError");
    if (timedOut) return jsonError(504, "upstream_timeout");
    if (wantsHtml(req)) return unavailablePage();
    return jsonError(503, "service_unavailable");
  }

  // Never follow upstream redirects off-origin; surface only same-origin Location.
  if (upstream.status >= 300 && upstream.status < 400) {
    const location = upstream.headers.get("location");
    if (location && /^\/(?![\\/])/.test(location)) {
      return new Response(null, {
        status: upstream.status,
        headers: { location: location.startsWith(base) ? location : base + location },
      });
    }
    return jsonError(502, "bad_upstream_redirect");
  }

  const responseHeaders = new Headers();
  for (const name of RESPONSE_HEADER_ALLOWLIST) {
    const value = upstream.headers.get(name);
    if (value) responseHeaders.set(name, value);
  }
  if (usesIdentity || !responseHeaders.has("cache-control")) responseHeaders.set("cache-control", "no-store");
  responseHeaders.set("x-content-type-options", responseHeaders.get("x-content-type-options") ?? "nosniff");

  const isHtmlIndex = route.path === "/" && method === "GET" &&
    (upstream.headers.get("content-type") ?? "").toLowerCase().includes("text/html");
  if (isHtmlIndex) {
    // The app page has one canonical URL regardless of which base served it.
    responseHeaders.set("link", `<${CANONICAL_URL}>; rel="canonical"`);
  }

  if (method === "HEAD") {
    return new Response(null, { status: upstream.status, headers: responseHeaders });
  }
  if (isHtmlIndex) {
    let html = await upstream.text();
    const canonicalTag = `<link rel="canonical" href="${CANONICAL_URL}">`;
    const anchor = /<meta name="cookwhat-base" content="[^"]*">/;
    if (anchor.test(html)) html = html.replace(anchor, (tag) => tag + canonicalTag);
    else if (html.includes("</head>")) html = html.replace("</head>", `${canonicalTag}</head>`);
    else html = canonicalTag + html;
    const response = new NextResponse(html, { status: upstream.status, headers: responseHeaders });
    return check ? attachSession(response, check) : response;
  }
  const response = new NextResponse(upstream.body, { status: upstream.status, headers: responseHeaders });
  return check ? attachSession(response, check) : response;
}

export async function handleCookProxy(req: NextRequest, method: string, base: string): Promise<Response> {
  if (method !== "GET" && method !== "HEAD" && method !== "POST") {
    return jsonError(405, "method_not_allowed");
  }
  return proxy(req, method, base);
}
