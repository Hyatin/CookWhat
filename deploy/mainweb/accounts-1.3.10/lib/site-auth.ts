import "server-only";
import { createHmac } from "node:crypto";
import { isIP } from "node:net";
import { createClient, type Session, type SupabaseClient } from "@supabase/supabase-js";
import { NextRequest, NextResponse } from "next/server";
import {
  emailStoreReady, issueCode, mailQuota, recordMailSend, takeLimit, verifyAndConsume,
  type VerifyOutcome,
} from "./email-store";
import { awaitMailOutcome, enqueueMail, mailConfigured } from "./site-mail";
import { accountExistsMail, mailLocale, registerCodeMail, resetCodeMail, type MailLocale } from "./site-mail-templates";

const uuid = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/;
const ttl = 7 * 86400;
const refreshes = new Map<string, Promise<Session | null>>();
const attempts = new Map<string, { count: number; until: number }>();
const HOUR_MS = 3_600_000;
const TEN_MINUTES_MS = 600_000;
const RESEND_WINDOW_MS = 60_000;
export const signupOpen = () => process.env.SITE_AUTH_ALLOW_SIGNUP === "1";
export function siteOrigin() {
  const value = process.env.SITE_AUTH_ORIGIN;
  if (!value) return undefined;
  try {
    const url = new URL(value);
    if (url.origin === value && (url.protocol === "https:" ||
      (url.protocol === "http:" && ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname)))) return value;
  } catch { /* invalid deployment configuration */ }
  return undefined;
}
export const bridgeEnabled = () => (process.env.COOKWHAT_SITE_KEY?.length ?? 0) >= 32 && Boolean(siteOrigin());
const secure = () => siteOrigin()?.startsWith("https://") === true;
const cookieName = (name: string) => (secure() ? "__Host-" : "") + "hyatin_" + name;

export function sdk(token?: string) {
  return createClient(process.env.NEXT_PUBLIC_SUPABASE_URL!, process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!, {
    auth: { autoRefreshToken: false, persistSession: false, detectSessionInUrl: false, flowType: "pkce" },
    ...(token ? { accessToken: async () => token } : {}),
    global: { fetch: (url, init) => fetch(url, { ...init, cache: "no-store", signal: AbortSignal.timeout(4500) }) },
  });
}

/** Service-role auth administration (registration, confirmation, password reset). */
function adminAuth() {
  const serviceKey = process.env.SUPABASE_SERVICE_ROLE_KEY;
  if (!serviceKey) throw new Error("identity_unavailable");
  return createClient(process.env.NEXT_PUBLIC_SUPABASE_URL!, serviceKey, {
    auth: { autoRefreshToken: false, persistSession: false, detectSessionInUrl: false },
    global: { fetch: (url, init) => fetch(url, { ...init, cache: "no-store", signal: AbortSignal.timeout(8000) }) },
  }).auth.admin;
}

/**
 * Client IP for rate limiting. The web server is bound to loopback and is
 * only reachable through the Cloudflare Tunnel, where the Cloudflare edge
 * overwrites CF-Connecting-IP. Forwarding headers such as X-Forwarded-For are
 * ignored because a client could set them freely.
 */
function clientIp(request: NextRequest): string {
  const value = request.headers.get("cf-connecting-ip")?.trim();
  return value && isIP(value) ? value : "local";
}

type Cookies = { get(name: string): { value: string } | undefined };
export type Identity = { subject: string; session: string; token: string; administrator: boolean; rotated?: Session };
type SessionCheck = { identity: Identity | null; clear?: boolean };

function claims(token: string): { sub?: string; session_id?: string; exp?: number } {
  try { return JSON.parse(Buffer.from(token.split(".")[1], "base64url").toString()); }
  catch { return {}; }
}

async function refresh(client: SupabaseClient, token: string) {
  const running = refreshes.get(token);
  if (running) return running;
  const job = (async () => {
    const { data, error } = await client.auth.refreshSession({ refresh_token: token });
    if (error && (!error.status || error.status >= 500)) throw new Error("identity_unavailable");
    return data.session;
  })();
  refreshes.set(token, job);
  try { return await job; }
  finally { refreshes.delete(token); }
}

export async function identityFrom(cookies: Cookies, mayRefresh = true): Promise<SessionCheck> {
  let token = cookies.get(cookieName("access"))?.value;
  const refreshToken = cookies.get(cookieName("refresh"))?.value;
  if (!token && !refreshToken) return { identity: null }; // anonymous never contacts Supabase
  let rotated: Session | null = null;
  let fields = token ? claims(token) : {};
  if (!token || !Number.isSafeInteger(fields.exp) || fields.exp! <= Math.floor(Date.now() / 1000)) {
    if (!mayRefresh) return { identity: null };
    if (!refreshToken) return { identity: null, clear: true };
    rotated = await refresh(sdk(), refreshToken);
    if (!rotated) return { identity: null, clear: true };
    token = rotated.access_token;
    fields = claims(token);
  }

  const { data, error } = await sdk().auth.getUser(token);
  if (error && (!error.status || error.status >= 500)) throw new Error("identity_unavailable");
  if (!data.user || fields.sub !== data.user.id || !uuid.test(data.user.id) || !uuid.test(fields.session_id ?? "")) {
    return { identity: null, clear: true };
  }
  const access = await sdk(token).rpc("site_access");
  if (access.error) throw new Error("identity_policy_unavailable");
  if (access.data !== "ordinary" && access.data !== "administrator") return { identity: null, clear: true };
  return { identity: { subject: data.user.id, session: fields.session_id!, token,
    administrator: access.data === "administrator", rotated: rotated ?? undefined } };
}

function cookiesOn(response: NextResponse, session?: Session | null) {
  const options = { httpOnly: true, secure: secure(), sameSite: "lax" as const, path: "/" };
  response.cookies.set(cookieName("access"), session?.access_token ?? "", { ...options, maxAge: session ? ttl : 0 });
  response.cookies.set(cookieName("refresh"), session?.refresh_token ?? "", { ...options, maxAge: session ? ttl : 0 });
  return response;
}
export function attachSession(response: NextResponse, check: SessionCheck) {
  if (check.identity?.rotated || check.clear) cookiesOn(response, check.identity?.rotated);
  return response;
}
export function sameOrigin(request: NextRequest) {
  return Boolean(siteOrigin()) && request.headers.get("origin") === siteOrigin() &&
    request.headers.get("x-cookwhat-csrf") === "1";
}
export function reply(data: unknown, status = 200) {
  return NextResponse.json(data, { status, headers: { "cache-control": "no-store", "x-content-type-options": "nosniff" } });
}
export function failure(status: number, code: string) { return reply({ error: { code } }, status); }
function limited(code = "account_rate_limited", retryAfterMs = 0) {
  const seconds = retryAfterMs > 0 ? Math.ceil(retryAfterMs / 1000) : undefined;
  return NextResponse.json(
    { error: { code }, ...(seconds ? { retry_after: seconds } : {}) },
    { status: 429, headers: {
      "cache-control": "no-store", "x-content-type-options": "nosniff",
      ...(seconds ? { "retry-after": String(seconds) } : {}),
    } }
  );
}

function mac(message: string) {
  if (!bridgeEnabled()) throw new Error("identity_bridge_unavailable");
  return createHmac("sha256", process.env.COOKWHAT_SITE_KEY!).update(message).digest("hex");
}
export function cookAssertion(identity: Identity) {
  const payload = `${identity.subject}:${identity.session}:${Math.floor(Date.now() / 1000) + 20}`;
  return payload + "." + mac("cookwhat:v1:" + payload);
}
function profile(identity: Identity | null) {
  return { authority: "supabase", signup: signupOpen(), username: identity ? "site_account" : null,
    administrator: identity?.administrator ?? false,
    ...(identity ? { csrf: mac(`cookwhat:csrf:v1:${identity.subject}:${identity.session}`) } : {}) };
}

async function readBodyJson(request: NextRequest, limit = 4096): Promise<Record<string, unknown> | null> {
  const reader = request.body?.getReader();
  if (!reader) return null;
  const decoder = new TextDecoder();
  let total = 0, text = "";
  const timer = setTimeout(() => { void reader.cancel(); }, 5000);
  try {
    for (;;) {
      const part = await reader.read();
      if (part.done) break;
      total += part.value.byteLength;
      if (total > limit) { void reader.cancel(); return null; }
      text += decoder.decode(part.value, { stream: true });
    }
    const parsed: unknown = JSON.parse(text + decoder.decode());
    if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) return parsed as Record<string, unknown>;
  } catch { /* malformed input */ }
  finally { clearTimeout(timer); }
  return null;
}

async function readCredentials(request: NextRequest) {
  const body = await readBodyJson(request);
  if (!body) return null;
  const { username, password } = body;
  if (typeof username === "string" && username.length <= 254 && /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(username)
      && typeof password === "string" && password.length >= 1 && password.length <= 128) {
    return { email: username.trim(), password };
  }
  return null;
}

const emailPattern = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
function parseEmail(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const email = value.trim().toLowerCase();
  return email && email.length <= 254 && emailPattern.test(email) ? email : null;
}
function validPassword(value: unknown): value is string {
  return typeof value === "string" && value.length >= 12 && value.length <= 128;
}
function parseCode(value: unknown): string | null {
  return typeof value === "string" && /^\d{6}$/.test(value) ? value : null;
}

function takeAttempt(bucket: string, limit: number) {
  const now = Date.now();
  for (const [key, record] of attempts) if (record.until <= now) attempts.delete(key);
  const current = attempts.get(bucket);
  if (current && current.count >= limit) return false;
  attempts.set(bucket, { count: (current?.count ?? 0) + 1, until: current?.until ?? now + 600_000 });
  return true;
}

async function findUserByEmail(email: string) {
  const admin = adminAuth();
  for (let page = 1; page <= 50; page++) {
    const { data, error } = await admin.listUsers({ page, perPage: 1000 });
    if (error) throw new Error("identity_unavailable");
    const match = data.users.find((user) => user.email?.toLowerCase() === email);
    if (match) return match;
    if (data.users.length < 1000) return null;
  }
  throw new Error("identity_unavailable");
}

const mailReady = () => emailStoreReady() && mailConfigured();

async function sendCodeMail(purpose: "register" | "reset", email: string, code: string, expiresAt: number, locale: MailLocale) {
  const content = purpose === "register" ? registerCodeMail(locale, code) : resetCodeMail(locale, code);
  const { accepted, outcome } = enqueueMail({
    to: email, subject: content.subject, text: content.text, html: content.html,
    notAfter: expiresAt, label: `${purpose}_code`,
  });
  if (!accepted) return "failed" as const;
  return awaitMailOutcome(outcome);
}

async function sendExistsNotice(email: string, locale: MailLocale) {
  const content = accountExistsMail(locale);
  const { accepted, outcome } = enqueueMail({
    to: email, subject: content.subject, text: content.text, html: content.html,
    label: "exists_notice",
  });
  if (!accepted) return "failed" as const;
  return awaitMailOutcome(outcome);
}

function verifyFailure(outcome: VerifyOutcome): NextResponse {
  if (outcome === "too_many_attempts") return failure(429, "too_many_attempts");
  if (outcome === "code_expired") return failure(400, "code_expired");
  return failure(400, "invalid_code");
}

async function handleRegister(request: NextRequest): Promise<NextResponse> {
  if (!signupOpen()) return failure(403, "registration_closed");
  if (!mailReady()) return failure(503, "mail_unavailable");
  const body = await readBodyJson(request);
  const email = parseEmail(body?.username);
  const password = body?.password;
  if (!email || !validPassword(password) || body?.password_confirm !== password) {
    return failure(422, "invalid_request");
  }
  const ip = clientIp(request);
  if (!takeLimit(`register:ip:${ip}`, 10, HOUR_MS).ok) return limited();
  if (!takeLimit(`register:email:${email}`, 5, HOUR_MS).ok) return limited();
  const gate = takeLimit(`send:register:${email}`, 1, RESEND_WINDOW_MS);
  if (!gate.ok) return limited("resend_too_soon", gate.retryAfterMs);
  if (!mailQuota(email, ip).allowed) return limited("mail_rate_limited");

  const locale = mailLocale(request.nextUrl.searchParams.get("locale"));
  const existing = await findUserByEmail(email);
  if (existing?.email_confirmed_at) {
    // Address belongs to an active account. Respond exactly like a fresh
    // registration so the API does not reveal which emails are registered,
    // and notify the mailbox owner instead of creating anything.
    recordMailSend("exists", email, ip);
    await sendExistsNotice(email, locale);
    return reply({ ...profile(null), confirmation_pending: true, resend_after: 60 }, 202);
  }
  // Registration never creates or modifies Supabase credentials. The password
  // submitted here is validated for the client-side confirmation step only;
  // the account and its password are created/updated exclusively by
  // verify-register after the email code has been consumed atomically. This
  // prevents concurrent registration requests from overwriting pending or
  // confirmed credentials.
  const issued = issueCode("register", email);
  recordMailSend("register", email, ip);
  const outcome = await sendCodeMail("register", email, issued.code, issued.expiresAt, locale);
  if (outcome === "failed") return failure(502, "mail_failed");
  return reply({ ...profile(null), confirmation_pending: true, resend_after: 60 }, 202);
}

async function handleVerifyRegister(request: NextRequest): Promise<NextResponse> {
  if (!signupOpen()) return failure(403, "registration_closed");
  if (!emailStoreReady()) return failure(503, "verification_unavailable");
  const body = await readBodyJson(request);
  const email = parseEmail(body?.username);
  const code = parseCode(body?.code);
  const password = body?.password;
  if (!email || !code || !validPassword(password) || body?.password_confirm !== password) {
    return failure(422, "invalid_request");
  }
  const ip = clientIp(request);
  if (!takeLimit(`verify:ip:${ip}`, 30, HOUR_MS).ok) return limited();
  if (!takeLimit(`verify:register:email:${email}`, 15, HOUR_MS).ok) return limited();
  // Atomic single-use consumption: only the verifying request that wins this
  // transaction may set the account password. Concurrent verifications with
  // the same code fail with invalid_code/code_expired and never write
  // credentials.
  const outcome = verifyAndConsume("register", email, code);
  if (outcome !== "ok") return verifyFailure(outcome);
  const existing = await findUserByEmail(email);
  if (existing?.email_confirmed_at) {
    // Never overwrite the credentials of an already confirmed account.
    return failure(409, "already_verified");
  }
  const admin = adminAuth();
  const { error } = existing
    ? await admin.updateUserById(existing.id, { password, email_confirm: true })
    : await admin.createUser({ email, password, email_confirm: true });
  if (error) {
    if (error.status === 429) return failure(429, "account_rate_limited");
    if (error.status && error.status < 500) return failure(422, "invalid_request");
    return failure(503, "identity_unavailable");
  }
  return reply({ verified: true });
}

async function handleResend(request: NextRequest): Promise<NextResponse> {
  if (!mailReady()) return failure(503, "mail_unavailable");
  const body = await readBodyJson(request);
  const email = parseEmail(body?.username);
  const purpose = body?.purpose;
  if (!email || (purpose !== "register" && purpose !== "reset")) return failure(422, "invalid_request");
  if (purpose === "register" && !signupOpen()) return failure(403, "registration_closed");
  const ip = clientIp(request);
  if (!takeLimit(`resend:ip:${ip}`, 20, HOUR_MS).ok) return limited();
  if (!takeLimit(`resend:email:${email}`, 10, HOUR_MS).ok) return limited();
  const gate = takeLimit(`send:${purpose}:${email}`, 1, RESEND_WINDOW_MS);
  if (!gate.ok) return limited("resend_too_soon", gate.retryAfterMs);
  if (!mailQuota(email, ip).allowed) return limited("mail_rate_limited");

  const existing = await findUserByEmail(email);
  // Registration codes may be resent while the email is not yet confirmed,
  // including before any Supabase user exists (registration creates users
  // only at verification time). Reset codes require a confirmed account.
  const eligible = purpose === "register"
    ? !existing?.email_confirmed_at
    : Boolean(existing && existing.email_confirmed_at);
  if (eligible) {
    const issued = issueCode(purpose, email);
    recordMailSend(purpose, email, ip);
    const locale = mailLocale(request.nextUrl.searchParams.get("locale"));
    const outcome = await sendCodeMail(purpose, email, issued.code, issued.expiresAt, locale);
    if (outcome === "failed") return failure(502, "mail_failed");
  }
  return reply({ sent: true, resend_after: 60 }, 202);
}

async function handleForgot(request: NextRequest): Promise<NextResponse> {
  if (!mailReady()) return failure(503, "mail_unavailable");
  const body = await readBodyJson(request);
  const email = parseEmail(body?.username);
  if (!email) return failure(422, "invalid_request");
  const ip = clientIp(request);
  if (!takeLimit(`forgot:ip:${ip}`, 20, HOUR_MS).ok) return limited();
  if (!takeLimit(`forgot:email:${email}`, 10, HOUR_MS).ok) return limited();
  const gate = takeLimit(`send:reset:${email}`, 1, RESEND_WINDOW_MS);
  if (!gate.ok) return limited("resend_too_soon", gate.retryAfterMs);
  if (!mailQuota(email, ip).allowed) return limited("mail_rate_limited");

  const existing = await findUserByEmail(email);
  if (existing?.email_confirmed_at) {
    const issued = issueCode("reset", email);
    recordMailSend("reset", email, ip);
    const locale = mailLocale(request.nextUrl.searchParams.get("locale"));
    const outcome = await sendCodeMail("reset", email, issued.code, issued.expiresAt, locale);
    if (outcome === "failed") return failure(502, "mail_failed");
  }
  // Uniform reply: do not reveal whether the address has an account.
  return reply({ sent: true, resend_after: 60 }, 202);
}

async function handleReset(request: NextRequest): Promise<NextResponse> {
  if (!emailStoreReady()) return failure(503, "verification_unavailable");
  const body = await readBodyJson(request);
  const email = parseEmail(body?.username);
  const code = parseCode(body?.code);
  const password = body?.password;
  if (!email || !code || !validPassword(password) || body?.password_confirm !== password) {
    return failure(422, "invalid_request");
  }
  const ip = clientIp(request);
  if (!takeLimit(`verify:ip:${ip}`, 30, HOUR_MS).ok) return limited();
  if (!takeLimit(`verify:reset:email:${email}`, 15, HOUR_MS).ok) return limited();
  const outcome = verifyAndConsume("reset", email, code);
  if (outcome !== "ok") return verifyFailure(outcome);
  const existing = await findUserByEmail(email);
  if (!existing || !existing.email_confirmed_at) return failure(400, "invalid_code");
  // Updating the password through the admin API revokes the account's
  // existing sessions in Supabase Auth (verified against the live project).
  const { error } = await adminAuth().updateUserById(existing.id, { password });
  if (error) return failure(503, "identity_unavailable");
  return reply({ reset: true });
}

async function handleLogin(request: NextRequest): Promise<NextResponse> {
  const ip = clientIp(request);
  if (!takeLimit(`login:ip:${ip}`, 60, TEN_MINUTES_MS).ok) return limited();
  const credentials = await readCredentials(request);
  if (!credentials) return failure(422, "invalid_request");
  if (!takeLimit(`login:email:${credentials.email.toLowerCase()}`, 10, TEN_MINUTES_MS).ok) return limited();
  const auth = sdk().auth;
  const { data, error } = await auth.signInWithPassword(credentials);
  if (error) {
    if (!error.status || error.status >= 500) return failure(503, "identity_unavailable");
    if (error.status === 429) return failure(429, "account_rate_limited");
    if (error.code === "email_not_confirmed") return failure(403, "email_not_verified");
    return failure(401, "invalid_credentials");
  }
  if (!data.session) return reply({ ...profile(null), confirmation_pending: true }, 202);
  const check = await identityFrom({ get: (name) => name === cookieName("access") ? { value: data.session!.access_token } : undefined }, false);
  if (!check.identity) return failure(401, "invalid_credentials");
  return cookiesOn(reply(profile(check.identity), 200), data.session);
}

export async function siteAuth(request: NextRequest, action: string) {
  if (!bridgeEnabled()) return failure(404, "not_found");
  if (action === "session" && request.method !== "GET") return failure(405, "method_not_allowed");
  if (action !== "session" && request.method !== "POST") return failure(405, "method_not_allowed");
  if (action !== "session" && !sameOrigin(request)) return failure(403, "csrf_rejected");
  try {
    if (action === "session" || action === "logout") {
      if (request.cookies.get(cookieName("access")) && !takeAttempt("session", 360)) {
        return failure(429, "account_rate_limited");
      }
      const check = await identityFrom(request.cookies);
      if (action === "session") return attachSession(reply(profile(check.identity)), check);
      if (!check.identity) return cookiesOn(reply(profile(null)));
      if (request.headers.get("x-cookwhat-session") !== profile(check.identity).csrf) return failure(403, "csrf_rejected");
      const { error } = await sdk().auth.admin.signOut(check.identity.token, "local");
      if (error) return failure(503, "identity_unavailable");
      return cookiesOn(reply(profile(null)));
    }
    switch (action) {
      case "login": return await handleLogin(request);
      case "register": return await handleRegister(request);
      case "verify-register": return await handleVerifyRegister(request);
      case "resend-code": return await handleResend(request);
      case "forgot-password": return await handleForgot(request);
      case "reset-password": return await handleReset(request);
      default: return failure(404, "not_found");
    }
  } catch { return failure(503, "identity_unavailable"); }
}
