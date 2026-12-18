import { NextRequest, NextResponse } from "next/server";
import { attachSession, failure, identityFrom, siteOrigin } from "@/lib/site-auth";

const CANONICAL_APP = "/cookwhat";

/**
 * Page-entry normalization for the CookWhat app.
 * - Any case variant of /cookwhat -> 308 /cookwhat (+ sub-path, query kept)
 * - /cook, /cook/ and /cook/<page sub-path> (old page entry) -> 308 /cookwhat
 * - Backend API (/cook/api/...) and static assets (/cook/static/...) are NOT
 *   redirected: they stay on their existing paths.
 */
function appRedirectTarget(pathname: string, search: string): string | null {
  if (!pathname.startsWith("/")) return null;
  const first = pathname.split("/")[1] ?? "";
  const rest = pathname.slice(1 + first.length); // "" or "/..."
  const lower = first.toLowerCase();
  if (lower === "cookwhat") {
    if (first !== "cookwhat") return CANONICAL_APP + rest + search;
    if (rest === "/") return CANONICAL_APP + search;
    return null;
  }
  if (lower === "cook") {
    if (first === "cook" &&
        (rest === "/api" || rest.startsWith("/api/") || rest === "/static" || rest.startsWith("/static/"))) {
      return null; // keep API + static asset paths exactly as before
    }
    const suffix = rest === "/" ? "" : rest;
    return CANONICAL_APP + suffix + search;
  }
  return null;
}

export async function proxy(request: NextRequest) {
  const pathname = request.nextUrl.pathname;
  if (pathname === "/admin" || pathname.startsWith("/admin/")) {
    if (pathname === "/admin/login") return NextResponse.next();
    try {
      const check = await identityFrom(request.cookies);
      if (!check.identity) {
        const origin = siteOrigin();
        if (!origin) return failure(503, "identity_unavailable");
        const redirect = NextResponse.redirect(new URL("/admin/login", origin), 303);
        redirect.headers.set("cache-control", "no-store");
        return attachSession(redirect, check);
      }
      if (!check.identity.administrator) return failure(403, "admin_required");
      const response = NextResponse.next();
      response.headers.set("cache-control", "no-store");
      return attachSession(response, check);
    } catch { return failure(503, "identity_unavailable"); }
  }
  const target = appRedirectTarget(pathname, request.nextUrl.search);
  if (target) {
    const redirect = NextResponse.redirect(new URL(target, request.url), 308);
    redirect.headers.set("cache-control", "no-store");
    return redirect;
  }
  return NextResponse.next();
}
export const config = { matcher: ["/((?!_next/static|_next/image|favicon.ico).*)"] };
