import "server-only";

export type MailLocale = "zh" | "en";

export function mailLocale(raw: string | null | undefined): MailLocale {
  return raw === "en" ? "en" : "zh";
}

/** Escape dynamic values before embedding in HTML (template has no other input). */
function esc(value: string): string {
  return value.replace(/[&<>"']/g, (ch) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch] ?? ch
  ));
}

type Template = { subject: string; text: string; html: string };

const BRAND = "Hyatin · CookWhat";
const BLUE = "#2563eb";
const INK = "#111827";
const MUTED = "#6b7280";
const FAINT = "#9ca3af";
const BORDER = "#e5e7eb";
const SURFACE = "#f6f7f9";

function layout(locale: MailLocale, heading: string, lead: string, code: string | null, note: string[]): string {
  const codeBlock = code
    ? `<p style="margin:0 0 20px;font-size:32px;letter-spacing:8px;font-weight:700;color:${BLUE};font-family:'SFMono-Regular',Consolas,'Liberation Mono',monospace">${esc(code)}</p>`
    : "";
  const notes = note.map(line =>
    `<p style="margin:0 0 6px;font-size:13px;color:${MUTED};line-height:1.65">${esc(line)}</p>`).join("");
  return `<!doctype html>
<html lang="${locale === "zh" ? "zh-CN" : "en"}">
<body style="margin:0;padding:24px 12px;background:${SURFACE};font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,'PingFang SC','Microsoft YaHei',sans-serif">
<div style="max-width:480px;margin:0 auto;background:#ffffff;border:1px solid ${BORDER};border-radius:12px;padding:28px 26px">
<p style="margin:0 0 10px;font-size:13px;letter-spacing:.04em;color:${FAINT}">CookWhat</p>
<h1 style="margin:0 0 14px;font-size:19px;font-weight:700;color:${INK}">${esc(heading)}</h1>
<p style="margin:0 0 18px;font-size:15px;color:${INK};line-height:1.6">${esc(lead)}</p>
${codeBlock}${notes}
</div>
<p style="max-width:480px;margin:14px auto 0;font-size:12px;color:${FAINT};text-align:center">${esc(BRAND)}</p>
</body></html>`;
}

export function registerCodeMail(locale: MailLocale, code: string): Template {
  if (locale === "en") {
    const subject = "CookWhat registration code";
    const text = [
      "CookWhat registration",
      "",
      `Your verification code is: ${code}`,
      "",
      "• Valid for 10 minutes and can be used once",
      "• Verifying the code activates your account",
      "• If you did not request this, ignore this email",
      "",
      `— ${BRAND}`,
    ].join("\n");
    const html = layout(locale, "Verify your email", "Use this code to finish creating your CookWhat account:",
      code, [
        "The code is valid for 10 minutes and can be used once.",
        "If you did not request a CookWhat account, you can ignore this email.",
      ]);
    return { subject, text, html };
  }
  const subject = "CookWhat 注册验证码";
  const text = [
    "CookWhat 注册验证",
    "",
    `你的验证码是：${code}`,
    "",
    "• 10 分钟内有效，仅可使用一次",
    "• 验证通过后即可激活账户并登录",
    "• 如果这不是你本人的操作，请忽略本邮件",
    "",
    `— ${BRAND}`,
  ].join("\n");
  const html = layout(locale, "验证你的邮箱", "请使用以下验证码完成 CookWhat 注册：", code, [
    "验证码 10 分钟内有效，仅可使用一次。",
    "如果你没有注册 CookWhat，请忽略这封邮件。",
  ]);
  return { subject, text, html };
}

export function resetCodeMail(locale: MailLocale, code: string): Template {
  if (locale === "en") {
    const subject = "CookWhat password reset code";
    const text = [
      "CookWhat password reset",
      "",
      `Your verification code is: ${code}`,
      "",
      "• Valid for 10 minutes and can be used once",
      "• After resetting, existing sessions are signed out",
      "• If you did not request this, ignore this email; your password will not change",
      "",
      `— ${BRAND}`,
    ].join("\n");
    const html = layout(locale, "Reset your password", "Use this code to set a new CookWhat password:", code, [
      "The code is valid for 10 minutes and can be used once.",
      "If you did not request a password reset, your password will not change.",
    ]);
    return { subject, text, html };
  }
  const subject = "CookWhat 密码重置验证码";
  const text = [
    "CookWhat 密码重置",
    "",
    `你的验证码是：${code}`,
    "",
    "• 10 分钟内有效，仅可使用一次",
    "• 重置成功后，旧的登录会话将失效",
    "• 如果不是你本人请求，请忽略本邮件，你的密码不会被更改",
    "",
    `— ${BRAND}`,
  ].join("\n");
  const html = layout(locale, "重置你的密码", "请使用以下验证码设置新的 CookWhat 密码：", code, [
    "验证码 10 分钟内有效，仅可使用一次。",
    "如果不是你本人请求，你的密码不会被更改。",
  ]);
  return { subject, text, html };
}

export function accountExistsMail(locale: MailLocale): Template {
  if (locale === "en") {
    const subject = "You already have a CookWhat account";
    const text = [
      "CookWhat",
      "",
      "This email address is already registered to a CookWhat account.",
      "Sign in directly, or use \"Forgot password\" on the sign-in page if you do not remember the password.",
      "If you did not request this, ignore this email.",
      "",
      `— ${BRAND}`,
    ].join("\n");
    const html = layout(locale, "You already have an account",
      "This email address is already registered to a CookWhat account.", null, [
        "Sign in directly, or use \u201cForgot password\u201d on the sign-in page if you do not remember the password.",
        "If you did not request this, you can ignore this email.",
      ]);
    return { subject, text, html };
  }
  const subject = "你已注册过 CookWhat";
  const text = [
    "CookWhat",
    "",
    "此邮箱已注册 CookWhat 账户。",
    "可以直接登录；如果忘记密码，请在登录页使用「忘记密码」重置。",
    "如果这不是你本人的操作，请忽略本邮件。",
    "",
    `— ${BRAND}`,
  ].join("\n");
  const html = layout(locale, "你已拥有 CookWhat 账户",
    "此邮箱已注册 CookWhat 账户。", null, [
      "可以直接登录；如果忘记密码，请在登录页使用「忘记密码」重置。",
      "如果这不是你本人的操作，请忽略本邮件。",
    ]);
  return { subject, text, html };
}
