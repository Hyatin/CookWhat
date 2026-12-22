# Design System Integration

CookWhat's public web UI uses **Hyatin Design System v1.0.0** as its visual baseline.

## Vendored tokens

- Source: Mainweb `hyatin-design-tokens.css` at commit `1a82a43`
  (Hyatin Design System v1.0.0, extracted from `https://hyatin.com`
  production on 22 December 2026).
- CookWhat copy: `backend/app/web/static/hyatin-design-tokens.css`.
- The tokens are copied into the CookWhat build. CookWhat has no runtime
  dependency on the Mainweb repository or its CSS.

## Fonts

Geist (sans) and Geist Mono are vendored under
`backend/app/web/static/fonts/` (`geist-latin.woff2`,
`geist-mono-latin.woff2`, SIL Open Font License in `OFL.txt`) and loaded by
`style.css` via `@font-face`. The token font stack adds the CJK/system
fallbacks (`PingFang SC`, `Microsoft YaHei`, `Noto Sans CJK SC`,
`ui-sans-serif`, `system-ui`, `sans-serif`).

## Scope and isolation

- `<html>` carries `class="hy-cookwhat"`; the shared alias scope keeps
  CookWhat's app-level aliases isolated. App CSS references the public
  semantic tokens directly (`--background`, `--foreground`, `--card`,
  `--primary`, `--muted-foreground`, `--border`, `--ring`, etc.) so the
  public `--muted` / `--accent` surface tokens are never mixed with
  CookWhat's text/accent meaning.
- The alias block maps `--card` to `--surface` for legacy consumers; CookWhat
  points its `--card` alias at the public `--popover` token so dark cards
  keep the v1.0.0 `#0f1216` surface (`--background` is `#05070b`).
- Shared scales: 10px controls, 14px cards/panels, 4px spacing base, 56px
  navigation bar, 150ms transitions, Lucide inline icons.

## Theme and locale compatibility

- `localStorage["theme"]`: `light` / `dark` / `system`; `<html>` gets
  `light` or `dark` classes and follows `prefers-color-scheme` when the
  value is unset or `system`. Logged-in kitchen settings remain
  authoritative when present.
- `localStorage["locale"]`: `en` / `zh`; `<html lang>` is `en` or `zh-CN`.
- Existing user preferences are never overwritten on load.

## Boundary

This integration changes presentation assets only
(`index.html`, `static/style.css`, vendored tokens/fonts, and the theme
class toggle). Recommendation logic, ingredient matching, filters, APIs,
database schemas/data and background jobs are unchanged.
