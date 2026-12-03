# CookWhat → Mainweb 部署交接

对应 Mainweb 的 MAINWEB_INTEGRATION_CONTRACT.md v1.0。CookWhat 是独立 Uvicorn 服务。Mainweb 白名单代理剥离 `/cook` 并向回环上游转发。CookWhat 同时接受带前缀的直接本机验收请求。HTML 和 JS 生成有前缀的根相对 URL。上游 `/cook` 和 `/cook/` 直接 200，外层尾斜杠归一化由 Next.js 负责。

## 固定发布版本

从通过验收的集成提交创建独立 checkout，例如 `/home/hyatin/CookWhat-releases/<commit>`。systemd 指向该 checkout，避免随开发工作树变化。生产采用 Pi 的 Python 3.13.5/aarch64。已验证的项目环境为 `/home/hyatin/CookWhat/.venv/bin/python`，FastAPI 0.165.1、Uvicorn 0.55.0、SQLAlchemy 2.0.52、Pydantic 2.13.4。维护发布时可用具备相同版本的独立 Web 虚拟环境。

使用 `/home/hyatin/CookWhat/data/candidates/sprint01-r2/cookwhat.db`。启动前确认 Git 发布版本、SQLite integrity_check、候选库 SHA-256 和服务用户读权限。运行时 SQLite 以 `mode=ro` 打开。数据库替换与应用发布独立。

```bash
cd /home/hyatin/CookWhat-releases/<verified-commit>
COOKWHAT_BASE_PATH=/cook COOKWHAT_PUBLIC=1 \
COOKWHAT_RECIPE_DB=/home/hyatin/CookWhat/data/candidates/sprint01-r2/cookwhat.db \
/home/hyatin/CookWhat/.venv/bin/python -m uvicorn backend.app.web.app:app \
  --host 127.0.0.1 --port 8087 --workers 1 --no-proxy-headers --no-server-header \
  --timeout-keep-alive 5
```

systemd 采用 `User=hyatin`、`Group=hyatin`、`Type=simple`，WorkingDirectory 为固定发布 checkout，Environment 和 ExecStart 与命令一致。使用 `Restart=on-failure`、`RestartSec=5`、`NoNewPrivileges=true`、`PrivateTmp=true`。生产省略 COOKWHAT_VISION。先确认 8087 的已有进程归属，再协调替换 CookWhat 监听者。回滚时切回上一份已验收 checkout 和对应数据库路径，只操作 CookWhat 服务。

根路径开发模式使用 `COOKWHAT_BASE_PATH=/` 或留空。私有视觉联调在根模式下显式设置 `COOKWHAT_VISION=owlvit`，并仅监听回环。生产模式和子路径模式均拒绝视觉接口。

## 公开 API

| 方法 | 公开路径 |
|---|---|
| GET / HEAD | `/cook/api/v1/health` |
| GET / HEAD | `/cook/api/v1/ingredients/search` |
| GET / HEAD | `/cook/api/v1/equipment` |
| GET / HEAD | `/cook/api/v1/seasoning-profiles` |
| POST | `/cook/api/v1/recommendations` |
| GET / HEAD | `/cook/api/v1/recipes/{numeric_id}` |

另允许页面和 `/cook/static/*` 的 GET / HEAD。应用公开模式默认拒绝未列路径，错误方法返回 405。OpenAPI、Swagger、ReDoc、管理和调试路径均无公开入口。应用独立运行且无 cookie 写入。主页入口使用普通链接，样式使用 Mainweb 灰阶和蓝色 token、共享 theme/locale 设置及本地 Geist Latin 字体。字体按 SIL OFL 1.1 分发。[Geist 官方许可](https://github.com/google/fonts/blob/main/ofl/geist/OFL.txt)

## 应用资源边界

- 每个 Uvicorn worker 的滑动窗口允许 600 次 API 请求 / 60 秒，超额 429。Mainweb 有意移除访客 IP，不按未经验证的转发头区分访客。此全局预算由公开访问者共享，生产保留单 worker。
- 每个 worker 最多 8 个进行中的 API 请求，饱和返回 503。等待应答最多 12 秒，超时 504。已经开始的同步数据库任务仍计入并发，直到任务退出。
- 推荐请求实际流式读取上限 32 KiB，上传读取超时 5 秒。错误使用 JSON code。Mainweb 可能过滤 Retry-After 响应头，其边界无需放宽。
- 公开路径只供手动推荐。现有译文仍按数据库覆盖回退到中文，中文使用系统字体。照片实验保持原有离线与资源边界。

## Claude 上线验收

部署前由 Mainweb 维护者将上面的应用边界记录到契约变更记录。启动固定版本 CookWhat，验证上游 `127.0.0.1:8087/` 和 health，随后在实际 Next.js 代理上按契约 §6 验收 /cook、/cook/、公开清单、凭证剥离与故障隔离。通过后再发布公开入口。本地浏览器验收使用独立回环实例，实际外层代理与公网发布由 Mainweb 侧完成。

## 已验证结果

- 完整离线回归 685 passed，12 warnings，128.17 秒。新增根路径、子路径、数据库字节保持、公开拒绝、限流、并发与超时测试。
- Chromium 实际访问 127.0.0.1:8090/ 与 127.0.0.1:8089/cook。390px 下验证自动补全、食材增删、推荐、详情、请求失败回退、无横向溢出、中英文、深色、字体和主页入口。8089 的 /cook/ 和剥前缀后的 / 均以 HEAD 返回 200，无重定向。
- 当前运行中的 Mainweb 127.0.0.1:8000/cook 返回 404。外层代理、Mainweb 凭证隔离与线上域名未在本轮测试，也未重启 Mainweb。
- 本次候选库 SHA-256 `6456c0c12ca90e753ce26a9d63d2c3bc6a3b4982db0ea9c6711b613888944be4`。公开部署前应针对最终选定的数据库文件再次复核。
