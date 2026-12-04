# Phase D · 站点账户接入交接

## 本地验收边界

Pi 5 上使用独立回环 Uvicorn、现有只读候选菜谱库和 `/tmp` 临时账户库。没有使用线上账户数据。安装 Web 依赖后可在项目根目录执行以下命令。

```bash
CW_D_DIR=$(mktemp -d /tmp/cw-phase-d.XXXXXX)
COOKWHAT_USER_DB="$CW_D_DIR/users.sqlite" \
COOKWHAT_ACCOUNT_ORIGIN=http://127.0.0.1:8096 COOKWHAT_BASE_PATH=/cook \
.venv/bin/python -m uvicorn backend.app.web.app:app \
  --host 127.0.0.1 --port 8096 --no-proxy-headers --no-server-header --no-access-log
```

本地入口为 `http://127.0.0.1:8096/cook/`。保留相同的用户库路径可验证进程重启后恢复。默认菜谱库为 `data/candidates/sprint01-r2/cookwhat.db`，以只读方式打开。设置与收藏共用独立用户库，按服务端解析的账户主键隔离。账户 schema v1 在事务内初始化，CookWhat 扩展表可重复初始化。用户库文件权限为 0600。发布阶段须为账户库选择独立于 checkout 和菜谱构建目录的持久路径及备份安排。收藏按当前候选库稳定的菜谱 variant ID 保存，菜谱发布前校验 active ID 对应同一 variant。

常备主食和常备食材在会话中参与推荐，临时排除只进入当前推荐请求。菜系与其子类、难度及偏好时长在既有可用性分组内排序，少调料使用原推荐引擎。独立的筛选控件按所展示版本的难度、已知时长和是否现在可做筛选。详情按默认人数换算已知原始人份下的数值用量，其余用量保留来源数据。界面中英双语，菜谱原文按已有译文覆盖回退。

## 外层接口与接入条件

Mainweb 的 admin 使用 Supabase Auth，现有浏览器客户端走密码登录。Supabase 当前以 bcrypt 保存密码。当前 admin 页面基于已有 Supabase 用户判断入口可用，公共注册前还须核实服务端管理员权限及 Journal 的 RLS。Phase D 在本地验证通用 Argon2id 身份及会话实现。公开接入前须先确定唯一站点身份权威和现有管理员的迁移或验证方式。产品偏好和收藏沿用该权威验证所得的稳定账户 ID，角色授权由主站另行验证。此轮未连接生产 Supabase，也未提供跨应用单点登录。[Supabase 密码存储文档](https://supabase.com/docs/guides/auth/password-security)

现行 Mainweb 代理会剥离 Cookie、Origin 和 Set-Cookie。下一轮本地代理联调应遵循以下精确契约。

- 继续剥离外层 `/cook`。允许 GET `/api/v1/account/{session,kitchen,options,favorites}`，允许 POST `/api/v1/account/{register,login,logout,kitchen,favorites}`。静态文件和匿名路由沿用现有白名单。
- 对会话、设置、收藏、推荐、详情路由只转发 `hyatin_session` Cookie，继续丢弃主站其他 Cookie、Authorization 及 Supabase 凭据。账户写入保留浏览器 Origin、X-CookWhat-CSRF、X-CookWhat-Session 和 Content-Type。设定 COOKWHAT_ACCOUNT_ORIGIN 为实际外层 HTTPS origin，由 CookWhat 精确核对。上游可保持 HTTP 回环。
- 仅在登录、注册、退出回传 CookWhat 发出的 `hyatin_session` Set-Cookie，保持 Path=/cook、HttpOnly、Secure、SameSite=Lax。账户及个性化结果保持 Cache-Control: no-store。会话凭据仅发给浏览器 Cookie 容器，前端仅在内存保存 CSRF 值。后台库只存会话摘要，到期 7 天，退出销毁，登录轮换当前令牌。
- 代理继续限制 JSON 至 32 KiB，账户限流与 Argon2 并发限制由服务处理。当前限流使用连接方及登录用户名，回环代理后连接方共享额度。若最终部署要按访客分桶，先约定由可信代理覆盖的来源标识。禁记账户请求体、Cookie、CSRF 和完整食材搜索查询。视觉 API 继续关闭公网，生产代码部署待另行授权。
