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

const BRAND = "Hyatin";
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
<p style="margin:0 0 10px;font-size:13px;letter-spacing:.04em;color:${FAINT}">Hyatin</p>
<h1 style="margin:0 0 14px;font-size:19px;font-weight:700;color:${INK}">${esc(heading)}</h1>
<p style="margin:0 0 18px;font-size:15px;color:${INK};line-height:1.6">${esc(lead)}</p>
${codeBlock}${notes}
</div>
<p style="max-width:480px;margin:14px auto 0;font-size:12px;color:${FAINT};text-align:center">${esc(BRAND)}</p>
</body></html>`;
}

export function registerCodeMail(locale: MailLocale, code: string): Template {
  if (locale === "en") {
    const subject = "Hyatin account verification code";
    const text = [
      "Hyatin account verification",
      "",
      `Your verification code is: ${code}`,
      "",
      "• Valid for 10 minutes and can be used once",
      "• Verifying the code activates your account",
      "• If you did not request this, ignore this email",
      "",
      `— ${BRAND}`,
    ].join("\n");
    const html = layout(locale, "Verify your email", "Use this code to finish creating your Hyatin account:",
      code, [
        "The code is valid for 10 minutes and can be used once.",
        "If you did not request a Hyatin account, you can ignore this email.",
      ]);
    return { subject, text, html };
  }
  const subject = "Hyatin 账户验证码";
  const text = [
    "Hyatin 账户验证",
    "",
    `你的验证码是：${code}`,
    "",
    "• 10 分钟内有效，仅可使用一次",
    "• 验证通过后即可激活账户并登录",
    "• 如果这不是你本人的操作，请忽略本邮件",
    "",
    `— ${BRAND}`,
  ].join("\n");
  const html = layout(locale, "验证你的邮箱", "请使用以下验证码完成 Hyatin 账户注册：", code, [
    "验证码 10 分钟内有效，仅可使用一次。",
    "如果你没有注册 Hyatin，请忽略这封邮件。",
  ]);
  return { subject, text, html };
}

export function resetCodeMail(locale: MailLocale, code: string): Template {
  if (locale === "en") {
    const subject = "Hyatin password reset code";
    const text = [
      "Hyatin password reset",
      "",
      `Your verification code is: ${code}`,
      "",
      "• Valid for 10 minutes and can be used once",
      "• After resetting, existing sessions are signed out",
      "• If you did not request this, ignore this email; your password will not change",
      "",
      `— ${BRAND}`,
    ].join("\n");
    const html = layout(locale, "Reset your password", "Use this code to reset your Hyatin account password:", code, [
      "The code is valid for 10 minutes and can be used once.",
      "If you did not request a password reset, your password will not change.",
    ]);
    return { subject, text, html };
  }
  const subject = "Hyatin 密码重置验证码";
  const text = [
    "Hyatin 密码重置",
    "",
    `你的验证码是：${code}`,
    "",
    "• 10 分钟内有效，仅可使用一次",
    "• 重置成功后，旧的登录会话将失效",
    "• 如果不是你本人请求，请忽略本邮件，你的密码不会被更改",
    "",
    `— ${BRAND}`,
  ].join("\n");
  const html = layout(locale, "重置你的密码", "请使用以下验证码重置你的 Hyatin 账户密码：", code, [
    "验证码 10 分钟内有效，仅可使用一次。",
    "如果不是你本人请求，你的密码不会被更改。",
  ]);
  return { subject, text, html };
}

export function accountExistsMail(locale: MailLocale): Template {
  if (locale === "en") {
    const subject = "You already have a Hyatin account";
    const text = [
      "Hyatin",
      "",
      "This email address is already registered to a Hyatin account.",
      "Sign in directly, or use \"Forgot password\" on the sign-in page if you do not remember the password.",
      "If you did not request this, ignore this email.",
      "",
      `— ${BRAND}`,
    ].join("\n");
    const html = layout(locale, "You already have a Hyatin account",
      "This email address is already registered to a Hyatin account.", null, [
        "Sign in directly, or use \u201cForgot password\u201d on the sign-in page if you do not remember the password.",
        "If you did not request this, you can ignore this email.",
      ]);
    return { subject, text, html };
  }
  const subject = "你已拥有 Hyatin 账户";
  const text = [
    "Hyatin",
    "",
    "此邮箱已注册 Hyatin 账户。",
    "可以直接登录；如果忘记密码，请在登录页使用「忘记密码」重置。",
    "如果这不是你本人的操作，请忽略本邮件。",
    "",
    `— ${BRAND}`,
  ].join("\n");
  const html = layout(locale, "你已拥有 Hyatin 账户",
    "此邮箱已注册 Hyatin 账户。", null, [
      "可以直接登录；如果忘记密码，请在登录页使用「忘记密码」重置。",
      "如果这不是你本人的操作，请忽略本邮件。",
    ]);
  return { subject, text, html };
}
