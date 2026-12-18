#!/usr/bin/env node
// Monthly SMTP health check for the Hyatin shared transactional mail path.
// Run by hyatin-smtp-healthcheck.service (systemd oneshot, User=hyatin).
// Reuses the production Mainweb mail module and credentials (.env.local):
// no second copy of the SMTP key is stored anywhere.
import { registerHooks } from "node:module";
import { readFileSync, existsSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const APP_ROOT = resolve(HERE, "..");
const ENV_FILE = process.env.MAINWEB_ENV_FILE || join(APP_ROOT, ".env.local");
const RECIPIENT = "weiyanj.nl@gmail.com";
const SERVICE = "hyatin-smtp-healthcheck.service";
const DEDUPE_MS = 24 * 60 * 60 * 1000;
const TIMEOUT_MS = 12_000;
const MAX_ATTEMPTS = 2;

function log(message) {
  // Plain stdout lines are captured by systemd/journald for this unit.
  console.log(message);
}

// The Mainweb modules are TypeScript and import "server-only"; Node 24 strips
// types natively. Resolve "server-only" to an empty module before importing.
registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier === "server-only" || specifier === "client-only") {
      return { url: "data:text/javascript,export {};", shortCircuit: true };
    }
    return nextResolve(specifier, context);
  },
});

function loadEnv(file) {
  if (!existsSync(file)) throw new Error(`env_file_missing:${file}`);
  for (const raw of readFileSync(file, "utf8").split("\n")) {
    const line = raw.trim();
    if (!line || line.startsWith("#")) continue;
    const idx = line.indexOf("=");
    if (idx < 1) continue;
    const key = line.slice(0, idx);
    if (!/^[A-Z0-9_]+$/.test(key)) continue;
    process.env[key] = line.slice(idx + 1);
  }
}

function mainwebVersion() {
  let version = "unknown";
  let build = "unknown";
  try {
    version = JSON.parse(readFileSync(join(APP_ROOT, "package.json"), "utf8")).version || "unknown";
  } catch { /* keep unknown */ }
  try {
    build = readFileSync(join(APP_ROOT, ".next", "BUILD_ID"), "utf8").trim() || "unknown";
  } catch { /* keep unknown */ }
  return `${version} (build ${build})`;
}

function checkTime(now) {
  const utc = now.toISOString().replace(".000Z", "Z");
  const local = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Europe/Amsterdam", year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false, timeZoneName: "short",
  }).format(now);
  return `${utc} · ${local}`;
}

async function run() {
  const force = process.argv.includes("--force");
  const now = new Date();
  const startedAt = checkTime(now);
  const version = mainwebVersion();
  log(`start service=${SERVICE} time=${startedAt} mainweb_version=${version}`);

  loadEnv(ENV_FILE);
  const mail = await import(new URL("../src/lib/site-mail.ts", import.meta.url).href);
  const store = await import(new URL("../src/lib/email-store.ts", import.meta.url).href);

  if (!mail.mailConfigured()) {
    log("smtp_result=failed reason=smtp_not_configured");
    return 1;
  }

  const recent = store.lastMailEventAt("health");
  if (!force && recent && now.getTime() - recent < DEDUPE_MS) {
    log(`smtp_result=skipped reason=recent_run last_sent=${new Date(recent).toISOString()} (use --force to override)`);
    return 0;
  }

  const quota = store.mailQuota(RECIPIENT, "healthcheck");
  if (!quota.allowed) {
    log(`smtp_result=skipped reason=daily_mail_quota_exhausted detail=${quota.reason}`);
    return 1;
  }

  const subject = "Hyatin — Monthly SMTP Health Check";
  const text = [
    "Hyatin — Monthly SMTP Health Check",
    "",
    `Check time: ${startedAt}`,
    `Service: ${SERVICE}`,
    `Mainweb version: ${version}`,
    "",
    "This is an automated monthly check of the hyatin.com transactional email path.",
    "It verifies that the Mainweb mail module can connect to the SMTP relay over",
    "forced STARTTLS with certificate verification and that the relay accepts a",
    "test message for delivery to this mailbox. It also keeps the SMTP key active",
    "(unused Brevo SMTP keys expire after 90 days).",
    "",
    "This message contains no credentials, user data or internal addresses.",
    "",
    "— Hyatin",
  ].join("\n");
  const html = `<!doctype html><html lang="en"><body style="margin:0;padding:24px 12px;background:#f6f7f9;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif">` +
    `<div style="max-width:480px;margin:0 auto;background:#fff;border:1px solid #e5e7eb;border-radius:12px;padding:26px">` +
    `<p style="margin:0 0 10px;font-size:13px;color:#9ca3af;letter-spacing:.04em">Hyatin</p>` +
    `<h1 style="margin:0 0 14px;font-size:19px;color:#111827">Monthly SMTP Health Check</h1>` +
    `<p style="margin:0 0 14px;font-size:14px;color:#111827;line-height:1.6">This is an automated monthly check of the hyatin.com transactional email path.</p>` +
    `<p style="margin:0 0 6px;font-size:13px;color:#6b7280">Check time: ${startedAt}</p>` +
    `<p style="margin:0 0 6px;font-size:13px;color:#6b7280">Service: ${SERVICE}</p>` +
    `<p style="margin:0 0 14px;font-size:13px;color:#6b7280">Mainweb version: ${version}</p>` +
    `<p style="margin:0;font-size:12px;color:#9ca3af;line-height:1.6">The relay accepted this message after STARTTLS; it also keeps the SMTP key active. No credentials, user data or internal addresses are included.</p>` +
    `</div><p style="max-width:480px;margin:12px auto 0;font-size:12px;color:#9ca3af;text-align:center">Hyatin</p></body></html>`;

  let lastError = "unknown";
  for (let attempt = 1; attempt <= MAX_ATTEMPTS; attempt++) {
    try {
      await mail.sendMail({ to: RECIPIENT, subject, text, html, label: "smtp_healthcheck" }, TIMEOUT_MS);
      store.recordMailSend("health", RECIPIENT, "healthcheck");
      log(`smtp_result=accepted_by_relay attempt=${attempt} recipient=${RECIPIENT}`);
      log("smtp_acceptance=success (SMTP 250: relay accepted the message)");
      log("final_delivery=not_confirmed_by_smtp (mailbox delivery is asynchronous; verify in the recipient inbox or provider log)");
      log(`mainweb_version=${version}`);
      return 0;
    } catch (error) {
      lastError = error instanceof Error ? error.message : "smtp_error";
      log(`smtp_attempt=${attempt} result=failed reason=${lastError}`);
      if (attempt < MAX_ATTEMPTS) await new Promise(r => setTimeout(r, 2000));
    }
  }
  log(`smtp_result=failed attempts=${MAX_ATTEMPTS} reason=${lastError}`);
  log("final_delivery=not_sent");
  return 1;
}

run().then(code => { process.exitCode = code; }).catch(error => {
  log(`smtp_result=failed reason=unexpected:${error instanceof Error ? error.message : "error"}`);
  process.exitCode = 1;
});
