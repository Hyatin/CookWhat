# Sprint 01 · Phase A

- 源码恢复 checkpoint `d31d524`。备份、初始补丁和清单哈希位于 `data/staging/sprint01-checkpoints/20261203-224227/`。正式库 SHA-256 仍为 `b16cd8036d6aebd7d86ee7d850e7c6ceec6d0b0d00f094ab77a4252ca713487d`。
- 已实现确切及歧义食材查询、定向稳定替代、排除约束、可做性与确定性排序、未知时长保留。候选导入器识别原文角色及厨具分组，三个配方人工修正记录了原文依据。
- Web 启动命令 `.venv/bin/python -m uvicorn backend.app.web.app:app --host 127.0.0.1 --port 8087`。默认库 `data/candidates/sprint01-r2/cookwhat.db`，由 `.venv/bin/python scripts/build_candidate_db.py` 生成。显式选择库用 `COOKWHAT_RECIPE_DB`。访问 http://127.0.0.1:8087/，异机可 SSH 转发 8087。
- Chromium 390 px 实测搜索、添加、删除、查询、详情、错误回退及无横向溢出。API 实测 health、详情 404、坏输入 422、超限 413、歧义和未知别名、视觉 503 及 8 个并发推荐请求。已在最终候选库重启后复核。
- FiftyOne 1.20.1 要求 Starlette <1.4，Web 环境实际为 1.10.0。当前手动入口不导入 FiftyOne；未来恢复视觉研究时应使用隔离环境。
- 候选库实际计数：291 个 active Dish、302 active RecipeVariant、450 食材，另有 3 个保留 ID 的隔离旧变体。368 份源码全部有终态，282 可发布、86 隔离。新建 13、更新 269、3 个原 active 隔离，复跑 282 unchanged、0 新建/更新。SQLite integrity_check=ok，foreign_key_check=0。报告位于候选目录 cookwhat.report.json，含 149 条未解必要项错误、58 条未解可选项告警。
- 105 个原始多义别名中，54 个在候选本体仍有多个 ID，30 个仅一个现有 ID，21 个没有现有 ID。逐项状态见候选目录 alias-review.json。API 的稳定 ID 与本语言精确主名按优先级解析。
- 全库 invariant 验证 302 个 active 变体，检查配料满足、逐个移除及可选项缺省。真实柠檬水、稳定替代和番茄同义回归通过。完整离线 pytest 678 passed、12 warnings、无失败/跳过，151.15 秒。
- Pi 5 回环 HTTP，预热 5 次后各 30 次。p50/p95 毫秒为 search 8.12/15.14，recommendations 111.22/369.23，detail 21.66/98.25。并发 8 请求全部 200。进程启动延迟未单独测量。
- RECOMMENDATION_CORRECTNESS_GATE、RECIPE_DATA_MIGRATION_GATE、MANUAL_WEB_MVP_GATE 均 PASS。覆盖范围为现有本体、候选库和匿名手动流程。源文档仍有 86 份隔离；没有完整逐字人工复核所有配方。
- Phase A 到此结束。下一条可执行任务为用户授权后单独开始 Phase B。已有视觉改动保留在工作树。

