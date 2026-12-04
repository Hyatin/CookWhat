# Phase E · 发布与回滚交接

**部署门槛阻塞。** Phase E 只在回环环境验收。现网 Mainweb 构建源为 `3d3f88f`，CookWhat 发布版本为 `ee05e1d`，监听 8087。候选 CookWhat 按提交从本地历史选取，Mainweb 候选为 `480e451（本地分支 phase-e-cookwhat）`。双方保持独立发布。

## 身份与上线前置

- Mainweb 用 Supabase SDK 核验用户，PostgreSQL `site_access()` 校验会话仍有效并从私有管理员表读取授权。Cookie 中的访问与刷新 token 只由 Mainweb 处理，服务间用 20 秒 HMAC 断言。CookWhat 按 UUID 保存业务数据。Phase D Argon2id 继续供开发与自托管使用，公开模式仅接受站点桥接。现有管理员需要用同一 Supabase 账户重新登录。按运维流程清理旧浏览器会话并核实 SDK 遗留存储。两边账户无自动合并。[Supabase 会话与撤销语义](https://supabase.com/docs/guides/auth/sessions)
- 由有权限的操作者对真实目标项目执行 Mainweb 的只读 `hyatin-home/sql/phase-e-permissions-inventory.sql`。核实现有 RLS、grants、暴露视图和函数及 storage bucket。确认受信管理员 UUID 和目标项目的 `auth.sessions.not_after` 等兼容字段。保存策略快照，再另行批准 `phase-e-journal-authorization.sql` 与管理员 UUID 写入。隔离 PostgreSQL 已验证迁移，真实 Supabase 策略目前没有验收证据。
- 保持 Mainweb `SITE_AUTH_ALLOW_SIGNUP=0`，同时核实 Supabase 项目本身也关闭公共 signup，前端开关无法限制 Supabase 自己的 API。用隔离身份与现有合法管理员在真实目标项目验收权限，并复测 Journal 的公共、非公开链接、私有和草稿。只有直接 Supabase API 越权否决和 HTTPS 验收通过后才另行申请开放公共注册。

## 候选服务与存储

CookWhat 专用账户 `cookwhat`，目录 `/opt/cookwhat/current` 指向固定候选，Web venv 位于 `/opt/cookwhat/venv`。候选单位文件为 `deploy/systemd/cookwhat-v1.service`，监听 `127.0.0.1:8187`，单 worker、384M 硬限、150% CPU、15 秒优雅停止。StateDirectory 创建 `/var/lib/cookwhat`（0700），用户 SQLite 为 `/var/lib/cookwhat/users.sqlite`（0600），只读菜谱复制至 `/srv/cookwhat/recipes/sprint01-r2.sqlite`。当前通过 SHA‑256 为 `6456c0c12ca90e753ce26a9d63d2c3bc6a3b4982db0ea9c6711b613888944be4`。替换菜谱前运行以下兼容检查，302 个当前 active 变体 ID 已比对。

```bash
/opt/cookwhat/venv/bin/python /opt/cookwhat/current/scripts/check_recipe_ids.py \
  /srv/cookwhat/recipes/sprint01-r2.sqlite /path/to/next-candidate.sqlite
```

`/etc/cookwhat/cookwhat.env` 设 `COOKWHAT_ACCOUNT_ORIGIN=https://hyatin.com` 和 `COOKWHAT_SITE_KEY`。Mainweb 对应设 `SITE_AUTH_ORIGIN=https://hyatin.com`、`SITE_AUTH_ALLOW_SIGNUP=0`、`COOKWHAT_UPSTREAM=http://127.0.0.1:8187`，并在服务端注入同一 `COOKWHAT_SITE_KEY`。延续现有 `NEXT_PUBLIC_SUPABASE_URL`、`NEXT_PUBLIC_SUPABASE_ANON_KEY` 和仅供原站点服务端使用的 `SUPABASE_SERVICE_ROLE_KEY`。双方环境文件仅由运维读取，桥接密钥至少 32 字节高熵，不进入浏览器、Git 或日志。

本地模拟使用端口 8187、8190、8198 和隔离 PostgreSQL socket。先用 Mainweb `hyatin-home/tests/phase-e-postgres.sql` 初始化空 PostgreSQL 库并运行断言，启动 `node tests/phase-e-identity-fixture.mjs`。对两端设置一致的一次性桥接密钥，CookWhat 配置 `COOKWHAT_PUBLIC=1 COOKWHAT_BASE_PATH=/cook COOKWHAT_ACCOUNT_ORIGIN=http://127.0.0.1:8190 COOKWHAT_USER_DB=<隔离路径>`，运行：

```bash
.venv/bin/python -m uvicorn backend.app.web.app:app --host 127.0.0.1 --port 8187 --no-proxy-headers --no-access-log
```

Mainweb 隔离配置将 Supabase URL 指向 `http://127.0.0.1:8198`，使用测试 key，设置 `SITE_AUTH_ORIGIN=http://127.0.0.1:8190`、`COOKWHAT_UPSTREAM=http://127.0.0.1:8187`，仅合约测试环境设 `SITE_AUTH_ALLOW_SIGNUP=1`。运行 `./node_modules/.bin/next dev --webpack --hostname 127.0.0.1 --port 8190`，再执行 `node tests/phase-e-http.mjs`。

## 待批准切换顺序

1. 保全当前 Mainweb 实际 `.next` 及服务配置，记录 SHA `3d3f88f`，保留 8087 旧 CookWhat 和原菜谱。准备上述固定路径、专用账户、仅 Web 依赖及正确权限。
2. 真实权限前置通过后，以候选源码和环境在独立 checkout 构建 Mainweb，先使用独立回环端口（如 8186）运行 `next start --hostname 127.0.0.1 --port 8186`。经授权安装候选 CookWhat units，再运行 `sudo systemctl daemon-reload`、`sudo systemctl enable --now cookwhat-v1.service cookwhat-v1-backup.timer`。确认 8087 仍响应，8187 通过匿名与站点身份验证。
3. 单次切换 Mainweb 候选构建及 upstream，保持注册关闭。实测 HTTPS `/cook`、尾斜杠、静态文件、Secure/HttpOnly/SameSite/Path、no-store、会话刷新和撤销、管理员页面和直接 Supabase 访问、Journal 公共与私有边界、视觉 404、匿名推荐与退出。核对日志及备份服务，注册另有验收开关。
4. 回滚时先恢复 Mainweb 已记录构建和原 upstream，继续使用原 8087 和 `ee05e1d`。保留用户 SQLite 与备份，最后停用候选单位。若失败来自数据库权限，更严的管理员限制在恢复旧站点时继续保留。需撤销策略应使用事前快照并另行授权，同时确认项目禁止公共 signup。回滚后冒烟主页、`/cook`、Journal、health。
5. 备份 timer 以 SQLite Online Backup API 捕获一致快照，保留最近 7 日与最近 4 周副本。恢复命令 `scripts/user_database.py restore <snapshot> <new.sqlite>` 校验数据库并拒绝覆盖。正式恢复先验证待替换文件，在停机后归档当前库及其关联 WAL/SHM，再切换并重启。隔离测试已从真实本地业务快照恢复设置及收藏。
