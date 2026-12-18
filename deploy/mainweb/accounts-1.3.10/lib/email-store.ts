import "server-only";
import { createHmac, randomInt, timingSafeEqual } from "node:crypto";
import { chmodSync, mkdirSync } from "node:fs";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";

/**
 * Persistent store for CookWhat 1.3.10 email verification codes, email-send
 * quotas and security rate limits. Backed by a small local SQLite file so
 * state survives service restarts without adding infrastructure such as Redis.
 *
 * Security properties:
 * - 6-digit codes are generated with crypto.randomInt (CSPRNG).
 * - Only HMAC-SHA256 digests are stored (key: SITE_EMAIL_SECRET); plaintext
 *   codes never touch the database or logs.
 * - Codes are bound to an email address and a purpose ("register" | "reset").
 * - Verification and consumption run in one BEGIN IMMEDIATE transaction so a
 *   code can be consumed at most once even across processes/restarts.
 * - Resend supersedes the previous active code immediately.
 */

export type CodePurpose = "register" | "reset";
export type VerifyOutcome = "ok" | "invalid_code" | "code_expired" | "too_many_attempts";
export type MailKind = "register" | "reset" | "exists" | "health";
export type QuotaResult = { allowed: boolean; reason?: "email_hour" | "email_day" | "ip_hour" | "site_day" };

const CODE_TTL_MS = 10 * 60 * 1000;
const RESEND_INTERVAL_MS = 60 * 1000;
const MAX_ATTEMPTS = 5;
const HOUR_MS = 60 * 60 * 1000;
const DAY_MS = 24 * HOUR_MS;

const EMAIL_HOUR_LIMIT = 5;
const EMAIL_DAY_LIMIT = 10;
const IP_HOUR_LIMIT = 20;
const DEFAULT_SITE_DAY_LIMIT = 250;

const SCHEMA = `
CREATE TABLE IF NOT EXISTS email_codes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  purpose TEXT NOT NULL,
  email TEXT NOT NULL,
  digest TEXT NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0,
  max_attempts INTEGER NOT NULL DEFAULT 5,
  created_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL,
  resend_after INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'active',
  consumed_at INTEGER
);
CREATE INDEX IF NOT EXISTS email_codes_lookup ON email_codes(purpose, email, status);
CREATE TABLE IF NOT EXISTS mail_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,
  email TEXT NOT NULL,
  ip TEXT NOT NULL,
  created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS mail_events_email ON mail_events(email, created_at);
CREATE INDEX IF NOT EXISTS mail_events_ip ON mail_events(ip, created_at);
CREATE INDEX IF NOT EXISTS mail_events_time ON mail_events(created_at);
CREATE TABLE IF NOT EXISTS rate_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  bucket TEXT NOT NULL,
  created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS rate_events_bucket ON rate_events(bucket, created_at);
`;

let db: DatabaseSync | null = null;
let lastCleanup = 0;

export function normalizeEmail(raw: string): string {
  return raw.trim().toLowerCase();
}

export function emailStoreReady(): boolean {
  return (process.env.SITE_EMAIL_SECRET?.length ?? 0) >= 32;
}

function secret(): string {
  const value = process.env.SITE_EMAIL_SECRET;
  if (!value || value.length < 32) throw new Error("email_code_secret_unavailable");
  return value;
}

function dataDir(): string {
  return process.env.SITE_AUTH_DATA_DIR || "/home/hyatin/Mainweb/data";
}

function open(): DatabaseSync {
  if (db) return db;
  const dir = dataDir();
  mkdirSync(dir, { recursive: true, mode: 0o700 });
  try { chmodSync(dir, 0o700); } catch { /* best effort on existing directory */ }
  const file = join(dir, "site-email.sqlite");
  const database = new DatabaseSync(file);
  try { chmodSync(file, 0o600); } catch { /* best effort */ }
  database.exec("PRAGMA journal_mode = WAL");
  database.exec("PRAGMA busy_timeout = 3000");
  database.exec(SCHEMA);
  db = database;
  return database;
}

/** Test-only hook: close the handle so the next call re-opens from disk. */
export function closeStoreForTests() {
  if (!db) return;
  try { db.close(); } catch { /* already closed */ }
  db = null;
}

export function generateCode(): string {
  return String(randomInt(0, 1_000_000)).padStart(6, "0");
}

export function codeDigest(purpose: CodePurpose, email: string, code: string): string {
  return createHmac("sha256", secret())
    .update(`cookwhat:email:v1:${purpose}:${normalizeEmail(email)}:${code}`)
    .digest("hex");
}

function siteDayLimit(): number {
  const raw = Number(process.env.MAIL_SITE_DAILY_LIMIT);
  return Number.isFinite(raw) && raw >= 1 ? Math.min(Math.floor(raw), 300) : DEFAULT_SITE_DAY_LIMIT;
}

function maybeCleanup(database: DatabaseSync, now: number) {
  if (now - lastCleanup < 60_000) return;
  lastCleanup = now;
  const cutoff = now - 2 * DAY_MS;
  database.prepare("DELETE FROM rate_events WHERE created_at < ?").run(cutoff);
  database.prepare("DELETE FROM mail_events WHERE created_at < ?").run(cutoff);
  // Expired codes are invalidated immediately; old rows are pruned after a day.
  database.prepare("UPDATE email_codes SET status = 'expired' WHERE status = 'active' AND expires_at <= ?").run(now);
  database.prepare("DELETE FROM email_codes WHERE status != 'active' AND created_at < ?").run(now - DAY_MS);
}

/**
 * Issue a fresh code for (purpose, email). Any previous active code for the
 * same purpose and email is superseded in the same transaction, so an older
 * code can never be replayed after a resend.
 */
export function issueCode(purpose: CodePurpose, email: string, now = Date.now()):
  { code: string; expiresAt: number; resendAfter: number } {
  const database = open();
  const normalized = normalizeEmail(email);
  const code = generateCode();
  const digest = codeDigest(purpose, normalized, code);
  const expiresAt = now + CODE_TTL_MS;
  const resendAfter = now + RESEND_INTERVAL_MS;
  database.exec("BEGIN IMMEDIATE");
  try {
    database.prepare(
      "UPDATE email_codes SET status = 'superseded' WHERE purpose = ? AND email = ? AND status = 'active'"
    ).run(purpose, normalized);
    database.prepare(
      "INSERT INTO email_codes (purpose, email, digest, attempts, max_attempts, created_at, expires_at, resend_after, status) VALUES (?, ?, ?, 0, ?, ?, ?, ?, 'active')"
    ).run(purpose, normalized, digest, MAX_ATTEMPTS, now, expiresAt, resendAfter);
    database.exec("COMMIT");
  } catch (error) {
    database.exec("ROLLBACK");
    throw error;
  }
  return { code, expiresAt, resendAfter };
}

/** ms until another code may be requested for this (purpose, email), 0 if ready. */
export function resendWaitMs(purpose: CodePurpose, email: string, now = Date.now()): number {
  const database = open();
  const row = database.prepare(
    "SELECT resend_after FROM email_codes WHERE purpose = ? AND email = ? ORDER BY id DESC LIMIT 1"
  ).get(purpose, normalizeEmail(email)) as { resend_after: number } | undefined;
  if (!row) return 0;
  return Math.max(0, row.resend_after - now);
}

/**
 * Verify and consume a code atomically. Runs in one BEGIN IMMEDIATE
 * transaction; a code transitions to "consumed" at most once, which defeats
 * concurrent replay.
 */
export function verifyAndConsume(purpose: CodePurpose, email: string, code: string, now = Date.now()): VerifyOutcome {
  const database = open();
  const normalized = normalizeEmail(email);
  database.exec("BEGIN IMMEDIATE");
  try {
    const row = database.prepare(
      "SELECT id, digest, attempts, max_attempts, expires_at FROM email_codes WHERE purpose = ? AND email = ? AND status = 'active' ORDER BY id DESC LIMIT 1"
    ).get(purpose, normalized) as
      | { id: number; digest: string; attempts: number; max_attempts: number; expires_at: number }
      | undefined;
    if (!row) {
      const latest = database.prepare(
        "SELECT status FROM email_codes WHERE purpose = ? AND email = ? ORDER BY id DESC LIMIT 1"
      ).get(purpose, normalized) as { status: string } | undefined;
      database.exec("COMMIT");
      return latest?.status === "locked" ? "too_many_attempts" : "code_expired";
    }
    if (row.expires_at <= now) {
      database.prepare("UPDATE email_codes SET status = 'expired' WHERE id = ?").run(row.id);
      database.exec("COMMIT");
      return "code_expired";
    }
    if (row.attempts >= row.max_attempts) {
      database.exec("COMMIT");
      return "too_many_attempts";
    }
    const expected = Buffer.from(row.digest, "hex");
    const supplied = Buffer.from(codeDigest(purpose, normalized, code), "hex");
    const matches = expected.length === supplied.length && timingSafeEqual(expected, supplied);
    if (matches) {
      database.prepare(
        "UPDATE email_codes SET status = 'consumed', consumed_at = ? WHERE id = ? AND status = 'active'"
      ).run(now, row.id);
      database.exec("COMMIT");
      return "ok";
    }
    const attempts = row.attempts + 1;
    const status = attempts >= row.max_attempts ? "locked" : "active";
    database.prepare("UPDATE email_codes SET attempts = ?, status = ? WHERE id = ?").run(attempts, status, row.id);
    database.exec("COMMIT");
    return attempts >= row.max_attempts ? "too_many_attempts" : "invalid_code";
  } catch (error) {
    try { database.exec("ROLLBACK"); } catch { /* transaction already ended */ }
    throw error;
  }
}

export function mailQuota(email: string, ip: string, now = Date.now()): QuotaResult {
  const database = open();
  const normalized = normalizeEmail(email);
  const count = (sql: string, ...args: (string | number)[]) =>
    (database.prepare(sql).get(...args) as { n: number }).n;
  if (count("SELECT COUNT(*) AS n FROM mail_events WHERE email = ? AND created_at > ?", normalized, now - HOUR_MS) >= EMAIL_HOUR_LIMIT) {
    return { allowed: false, reason: "email_hour" };
  }
  if (count("SELECT COUNT(*) AS n FROM mail_events WHERE email = ? AND created_at > ?", normalized, now - DAY_MS) >= EMAIL_DAY_LIMIT) {
    return { allowed: false, reason: "email_day" };
  }
  if (count("SELECT COUNT(*) AS n FROM mail_events WHERE ip = ? AND created_at > ?", ip, now - HOUR_MS) >= IP_HOUR_LIMIT) {
    return { allowed: false, reason: "ip_hour" };
  }
  if (count("SELECT COUNT(*) AS n FROM mail_events WHERE created_at > ?", now - DAY_MS) >= siteDayLimit()) {
    return { allowed: false, reason: "site_day" };
  }
  return { allowed: true };
}

/** Latest recorded mail event of a given kind (epoch ms), 0 if none. */
export function lastMailEventAt(kind: MailKind): number {
  const database = open();
  const row = database.prepare("SELECT MAX(created_at) AS latest FROM mail_events WHERE kind = ?").get(kind) as
    | { latest: number | null }
    | undefined;
  return row?.latest ?? 0;
}

/** Record a mail-send attempt against the per-email, per-IP and site quotas. */
export function recordMailSend(kind: MailKind, email: string, ip: string, now = Date.now()) {
  const database = open();
  database.prepare("INSERT INTO mail_events (kind, email, ip, created_at) VALUES (?, ?, ?, ?)")
    .run(kind, normalizeEmail(email), ip, now);
}

/**
 * Persistent fixed-window limiter: at most `limit` events per `windowMs`.
 * Returns retryAfterMs when the limit is already reached.
 */
export function takeLimit(bucket: string, limit: number, windowMs: number, now = Date.now()):
  { ok: boolean; retryAfterMs: number } {
  const database = open();
  maybeCleanup(database, now);
  const since = now - windowMs;
  database.exec("BEGIN IMMEDIATE");
  try {
    database.prepare("DELETE FROM rate_events WHERE bucket = ? AND created_at <= ?").run(bucket, since);
    const rows = database.prepare(
      "SELECT created_at FROM rate_events WHERE bucket = ? AND created_at > ? ORDER BY created_at ASC"
    ).all(bucket, since) as { created_at: number }[];
    if (rows.length >= limit) {
      database.exec("COMMIT");
      const oldest = rows[0]?.created_at ?? now;
      return { ok: false, retryAfterMs: Math.max(0, oldest + windowMs - now) };
    }
    database.prepare("INSERT INTO rate_events (bucket, created_at) VALUES (?, ?)").run(bucket, now);
    database.exec("COMMIT");
    return { ok: true, retryAfterMs: 0 };
  } catch (error) {
    try { database.exec("ROLLBACK"); } catch { /* transaction already ended */ }
    throw error;
  }
}

/** Remove expired codes and old events. Safe to call periodically. */
export function cleanupEmailStore(now = Date.now()) {
  lastCleanup = 0;
  maybeCleanup(open(), now);
}
