import "server-only";
import { randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import net from "node:net";
import tls from "node:tls";

/**
 * Minimal transactional SMTP relay client for the CookWhat account flows.
 * Fixed to an explicit STARTTLS upgrade with certificate verification; there
 * is no plaintext fallback and no downgrade path.
 *
 * Credentials come only from server-side environment variables and are never
 * logged or returned in API responses.
 *
 * Sending runs through one bounded in-process queue (concurrency 1, bounded
 * length) with per-attempt timeouts and a single retry, so the public web
 * service is not blocked by a slow or unreachable mail server. A queued code
 * mail is skipped if its verification code has already expired.
 */

export type MailPayload = {
  to: string;
  subject: string;
  text: string;
  html: string;
  /** Epoch ms after which the message is no longer worth sending. */
  notAfter?: number;
  /** Short non-sensitive label for logs. */
  label: string;
};

export type MailOutcome = "sent" | "failed" | "queued";

type SmtpConfig = {
  host: string;
  port: number;
  user: string;
  pass: string;
  from: string;
  fromName: string;
};

export function mailConfigured(): boolean {
  return Boolean(
    process.env.SMTP_USERNAME && process.env.SMTP_PASSWORD &&
    process.env.SMTP_HOST && process.env.SMTP_PORT
  );
}

function config(): SmtpConfig {
  const host = process.env.SMTP_HOST || "smtp-relay.brevo.com";
  const port = Number(process.env.SMTP_PORT || "587");
  const user = process.env.SMTP_USERNAME;
  const pass = process.env.SMTP_PASSWORD;
  if (!host || !Number.isInteger(port) || port <= 0 || port > 65535 || !user || !pass) {
    throw new Error("smtp_not_configured");
  }
  return {
    host,
    port,
    user,
    pass,
    from: process.env.MAIL_FROM || "noreply@hyatin.com",
    fromName: process.env.MAIL_FROM_NAME || "Hyatin · CookWhat",
  };
}

/* ------------------------------------------------------------------ */
/* RFC 5322 / MIME message assembly                                    */
/* ------------------------------------------------------------------ */

function encodeHeader(value: string): string {
  if (/^[\x20-\x7e]*$/.test(value)) return value;
  return `=?UTF-8?B?${Buffer.from(value, "utf8").toString("base64")}?=`;
}

function base64Lines(value: string): string {
  const encoded = Buffer.from(value, "utf8").toString("base64");
  const lines: string[] = [];
  for (let i = 0; i < encoded.length; i += 76) lines.push(encoded.slice(i, i + 76));
  return lines.join("\r\n");
}

export function buildMimeMessage(payload: {
  from: string; fromName: string; to: string; subject: string; text: string; html: string;
}): { raw: string; messageId: string } {
  const boundary = `cw-${randomUUID()}`;
  const domain = payload.from.split("@")[1] || "hyatin.com";
  const messageId = `<${randomUUID()}@${domain}>`;
  const headers = [
    `From: ${encodeHeader(payload.fromName)} <${payload.from}>`,
    `To: <${payload.to}>`,
    `Subject: ${encodeHeader(payload.subject)}`,
    `Date: ${new Date().toUTCString()}`,
    `Message-ID: ${messageId}`,
    "MIME-Version: 1.0",
    "Auto-Submitted: auto-generated",
    "X-Auto-Response-Suppress: OOF",
    `Content-Type: multipart/alternative; boundary="${boundary}"`,
  ];
  const body = [
    `--${boundary}`,
    "Content-Type: text/plain; charset=UTF-8",
    "Content-Transfer-Encoding: base64",
    "",
    base64Lines(payload.text),
    `--${boundary}`,
    "Content-Type: text/html; charset=UTF-8",
    "Content-Transfer-Encoding: base64",
    "",
    base64Lines(payload.html),
    `--${boundary}--`,
    "",
  ];
  const raw = headers.join("\r\n") + "\r\n\r\n" + body.join("\r\n");
  return { raw, messageId };
}

/* ------------------------------------------------------------------ */
/* STARTTLS SMTP transport                                             */
/* ------------------------------------------------------------------ */

type SmtpResult = { code: number; text: string };

class SmtpConnection {
  private socket: net.Socket | tls.TLSSocket;
  private buffer = "";
  private lines: string[] = [];
  private waiter: { resolve: (line: string) => void; reject: (error: Error) => void } | null = null;
  private failure: Error | null = null;
  private deadline: number;

  constructor(socket: net.Socket | tls.TLSSocket, deadline: number) {
    this.socket = socket;
    this.deadline = deadline;
    this.attach(socket);
  }

  private attach(socket: net.Socket | tls.TLSSocket) {
    // Keep the socket in raw Buffer mode: a string encoding set here would
    // corrupt the binary TLS handshake after the STARTTLS upgrade.
    socket.on("data", (chunk: Buffer | string) => this.onData(typeof chunk === "string" ? chunk : chunk.toString("utf8")));
    socket.on("error", (error: Error) => this.fail(error));
    socket.on("close", () => this.fail(new Error("smtp_connection_closed")));
    socket.on("timeout", () => this.fail(new Error("smtp_timeout")));
    socket.on("end", () => this.fail(new Error("smtp_connection_closed")));
  }

  detach(socket: net.Socket | tls.TLSSocket) {
    socket.removeAllListeners("data");
    socket.removeAllListeners("error");
    socket.removeAllListeners("close");
    socket.removeAllListeners("timeout");
    socket.removeAllListeners("end");
  }

  private fail(error: Error) {
    if (this.failure) return;
    this.failure = error;
    this.waiter?.reject(error);
    this.waiter = null;
    try { this.socket.destroy(); } catch { /* already closed */ }
  }

  private onData(chunk: string) {
    this.buffer += chunk;
    if (this.buffer.length > 65_536) { this.fail(new Error("smtp_response_too_large")); return; }
    for (;;) {
      const index = this.buffer.indexOf("\r\n");
      if (index < 0) break;
      const line = this.buffer.slice(0, index);
      this.buffer = this.buffer.slice(index + 2);
      if (this.waiter) {
        const waiter = this.waiter;
        this.waiter = null;
        waiter.resolve(line);
      } else {
        this.lines.push(line);
      }
    }
  }

  private nextLine(): Promise<string> {
    if (this.lines.length) return Promise.resolve(this.lines.shift()!);
    if (this.failure) return Promise.reject(this.failure);
    const remaining = this.deadline - Date.now();
    if (remaining <= 0) {
      const error = new Error("smtp_timeout");
      this.fail(error);
      return Promise.reject(error);
    }
    return new Promise<string>((resolve, reject) => {
      const timer = setTimeout(() => this.fail(new Error("smtp_timeout")), remaining);
      this.waiter = {
        resolve: (line) => { clearTimeout(timer); resolve(line); },
        reject: (error) => { clearTimeout(timer); reject(error); },
      };
    });
  }

  async readResponse(): Promise<SmtpResult> {
    const lines: string[] = [];
    for (;;) {
      const line = await this.nextLine();
      lines.push(line);
      if (!/^\d{3}-/.test(line)) break;
      if (lines.length > 200) throw new Error("smtp_response_too_many_lines");
    }
    const code = Number(lines[lines.length - 1].slice(0, 3));
    return { code, text: lines.join("\n") };
  }

  write(data: string): Promise<void> {
    return new Promise((resolve, reject) => {
      const onError = (error: Error) => reject(error);
      this.socket.once("error", onError);
      this.socket.write(data, "utf8", () => {
        this.socket.removeListener("error", onError);
        resolve();
      });
    });
  }

  async command(line: string, expected: number[]): Promise<SmtpResult> {
    await this.write(line + "\r\n");
    const response = await this.readResponse();
    if (!expected.includes(response.code)) {
      throw new Error(`smtp_unexpected_${response.code}`);
    }
    return response;
  }

  async upgradeToTls(host: string): Promise<SmtpConnection> {
    const plain = this.socket as net.Socket;
    this.detach(plain);
    plain.pause(); // raw byte stream for tls.connect; no string encoding is set
    const caFile = process.env.SMTP_TLS_CA_FILE;
    const options: tls.ConnectionOptions = {
      socket: plain,
      servername: net.isIP(host) ? undefined : host,
      rejectUnauthorized: true,
      minVersion: "TLSv1.2",
      ...(caFile ? { ca: [...tls.rootCertificates, readFileSync(caFile)] } : {}),
    };
    const secured = tls.connect(options);
    await new Promise<void>((resolve, reject) => {
      const onError = (error: Error) => reject(error);
      const timer = setTimeout(() => reject(new Error("smtp_tls_timeout")), Math.max(1, this.deadline - Date.now()));
      secured.once("error", onError);
      secured.once("secureConnect", () => {
        clearTimeout(timer);
        secured.removeListener("error", onError);
        if (!secured.authorized) { reject(new Error("smtp_tls_unverified")); return; }
        resolve();
      });
    });
    plain.removeAllListeners("close");
    plain.removeAllListeners("timeout");
    return new SmtpConnection(secured, this.deadline);
  }

  destroy() {
    try { this.socket.destroy(); } catch { /* already closed */ }
  }
}

function connectPlain(host: string, port: number, deadline: number): Promise<net.Socket> {
  return new Promise((resolve, reject) => {
    const socket = net.createConnection({ host, port });
    const timer = setTimeout(() => { socket.destroy(); reject(new Error("smtp_connect_timeout")); }, Math.max(1, deadline - Date.now()));
    socket.once("connect", () => { clearTimeout(timer); resolve(socket); });
    socket.once("error", (error) => { clearTimeout(timer); reject(error); });
  });
}

async function sendOverSmtpTls(conf: SmtpConfig, rawMessage: string, to: string, timeoutMs: number) {
  const deadline = Date.now() + timeoutMs;
  const plain = await connectPlain(conf.host, conf.port, deadline);
  plain.setTimeout(Math.max(1, deadline - Date.now()));
  let session = new SmtpConnection(plain, deadline);
  try {
    const greeting = await session.readResponse();
    if (greeting.code !== 220) throw new Error(`smtp_greeting_${greeting.code}`);
    const ehlo = await session.command("EHLO hyatin.com", [250]);
    if (!/(^|\n)250[ -]STARTTLS(\n|$)/i.test(ehlo.text)) throw new Error("smtp_starttls_unavailable");
    await session.command("STARTTLS", [220]);
    session = await session.upgradeToTls(conf.host);
    const securedEhlo = await session.command("EHLO hyatin.com", [250]);
    const authLine = securedEhlo.text.split("\n").find(line => /^250[ -]AUTH[ =]/i.test(line)) || "";
    if (/PLAIN/i.test(authLine) && !/LOGIN/i.test(authLine)) {
      const token = Buffer.from(`\u0000${conf.user}\u0000${conf.pass}`, "utf8").toString("base64");
      await session.command(`AUTH PLAIN ${token}`, [235]);
    } else {
      await session.command("AUTH LOGIN", [334]);
      await session.command(Buffer.from(conf.user, "utf8").toString("base64"), [334]);
      await session.command(Buffer.from(conf.pass, "utf8").toString("base64"), [235]);
    }
    await session.command(`MAIL FROM:<${conf.from}>`, [250]);
    await session.command(`RCPT TO:<${to}>`, [250, 251]);
    await session.command("DATA", [354]);
    const stuffed = rawMessage.split("\r\n").map(line => (line.startsWith(".") ? "." + line : line)).join("\r\n");
    await session.write(stuffed + "\r\n.\r\n");
    const accepted = await session.readResponse();
    if (accepted.code !== 250) throw new Error(`smtp_data_${accepted.code}`);
    try { await session.command("QUIT", [221]); } catch { /* message already accepted */ }
    return;
  } finally {
    session.destroy();
  }
}

export async function sendMail(payload: MailPayload, timeoutMs = 12_000): Promise<void> {
  if (!mailConfigured()) throw new Error("smtp_not_configured");
  const conf = config();
  const { raw } = buildMimeMessage({
    from: conf.from, fromName: conf.fromName, to: payload.to,
    subject: payload.subject, text: payload.text, html: payload.html,
  });
  await sendOverSmtpTls(conf, raw, payload.to, timeoutMs);
}

/* ------------------------------------------------------------------ */
/* Bounded async queue                                                 */
/* ------------------------------------------------------------------ */

const MAX_QUEUE = 40;
const MAX_RETRIES = 1;
const RETRY_DELAY_MS = 1_000;
const SEND_TIMEOUT_MS = 12_000;

type QueueEntry = MailPayload & { resolve: (outcome: "sent" | "failed") => void };

const queue: QueueEntry[] = [];
let active = 0;

function sleep(ms: number) { return new Promise<void>(resolve => setTimeout(resolve, ms)); }

async function pump() {
  if (active >= 1) return;
  active += 1;
  try {
    while (queue.length) {
      const job = queue.shift()!;
      let outcome: "sent" | "failed" = "failed";
      for (let attempt = 0; attempt <= MAX_RETRIES; attempt++) {
        if (job.notAfter && Date.now() >= job.notAfter) break; // expired: do not send
        try {
          await sendMail(job, SEND_TIMEOUT_MS);
          outcome = "sent";
          break;
        } catch (error) {
          const reason = error instanceof Error ? error.message : "smtp_error";
          console.error(`[site-mail] ${job.label} attempt ${attempt + 1} failed: ${reason}`);
          if (attempt < MAX_RETRIES) {
            if (job.notAfter && Date.now() + RETRY_DELAY_MS >= job.notAfter) break;
            await sleep(RETRY_DELAY_MS);
          }
        }
      }
      job.resolve(outcome);
    }
  } finally {
    active -= 1;
    if (queue.length) void pump();
  }
}

/**
 * Enqueue a message. Returns a promise that settles once the bounded worker
 * has sent or definitively failed it (never rejects).
 */
export function enqueueMail(payload: MailPayload): { accepted: boolean; outcome: Promise<"sent" | "failed"> } {
  if (!mailConfigured()) return { accepted: false, outcome: Promise.resolve("failed") };
  if (queue.length >= MAX_QUEUE) return { accepted: false, outcome: Promise.resolve("failed") };
  const outcome = new Promise<"sent" | "failed">(resolve => {
    queue.push({ ...payload, resolve });
    void pump();
  });
  return { accepted: true, outcome };
}

/**
 * Wait briefly for an enqueue outcome so immediate failures surface to the
 * caller; if the SMTP exchange is still running, return "queued" without
 * blocking the request on the mail server.
 */
export async function awaitMailOutcome(outcome: Promise<"sent" | "failed">, waitMs = 1_500): Promise<MailOutcome> {
  return Promise.race<MailOutcome>([
    outcome,
    new Promise<MailOutcome>(resolve => setTimeout(() => resolve("queued"), waitMs)),
  ]);
}
