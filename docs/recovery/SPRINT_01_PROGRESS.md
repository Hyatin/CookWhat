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


## Phase B · 照片流程与视觉数据

- 基线 `788736c`。实验启动命令如下。保持单个 Uvicorn worker，确保仅加载一个模型且一次处理一张照片。绑定回环地址，异机可用 SSH 转发。

  ```bash
  COOKWHAT_VISION=owlvit OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 .venv/bin/python -m uvicorn backend.app.web.app:app --host 127.0.0.1 --port 8088
  ```

- **PHOTO_FLOW_INTEGRATION_GATE = PASS（实验集成）**。Chromium 390 px 用真实番茄和鸡蛋 JPEG 走多选、识别合并、逐项确认、推荐及番茄炒蛋详情（variant 1）。服务为 Pi 5 本机同一个进程，首张含首次加载 15.724 秒，续张 14.388 秒。峰值 RSS 1,546,608 KiB。鸡蛋图另有 tofu 候选，保持未确认。移动拍照入口使用后置相机 capture，实机相机权限弹窗未测。
- VisionService 由工厂注入，复用同一模型对象。接收上限 8 MiB、解码上限 2000 万像素，仅 JPEG/PNG/WebP，校正 EXIF，尺寸缩到 1024，临时文件退出即清理。无效上传实测 415，超限 413。请求 60 秒超时后可继续手动输入；后台推理执行结束前保持独占，从而防止并发累积，并在完成后清理。照片或当次食材不入库。
- 生成 22 页带框 contact sheet，见 `data/vision/fixed_detector_v2/review-output/`。逐张复核前三页中的全部 66 张 chicken，没有符合厨房鸡肉语义的图。复核已有 ACCEPT 缩略图并下调了 3 个不确定项。合并既有审核记录的最终分布为 22 ACCEPT、344 QUARANTINE、162 REVIEW_REQUIRED。剩余候选和细小漏框需要人工复核，未将模型推断作为真值。
- **VISION_DATA_INTEGRITY_GATE = PASS（18 张发布子集）**。新版本 `data/vision/fixed_detector_v2/releases/sprint01-b-r1/` 有 14 train、4 dev，实际文件与 manifest 双向一致，跨 split SHA、已记录组、阈值内 dHash 泄漏均为 0。原目录的历史残留文件保留为旧版证据。校准、评估 negatives 分流至独立集合，train_negative 禁用。V1 annotations/splits 哈希等于冻结值。
- 528 条均匹配本机 Open Images 逐图元数据，445 条字节匹配 OriginalMD5 并具有作者、页和许可证 URL，83 条字节关系无法证实而未获资格。账本按 227 V1 锁定、27 回收、274 新公网资产区分来源。原图取得时间无法恢复时为 null。191 条新增资产字节与原图一致，另 83 条新增资产进入隔离。物理发布 18 条，最终账本另有 370 条隔离和 140 条待复核。
- **VISION_EXPERIMENTAL_TRAIN_GATE = FAIL**。有效 train/dev，括号为剩余缺口。甜椒 7/1（33/11），西兰花 2/1（38/11），胡萝卜 1/2（39/10），鸡肉 0/0（40/12），鸡蛋 2/0（38/12），蘑菇 0/0（50/15），土豆 1/0（39/12），番茄 1/0（44/12）。V2_DATASET_RELEASE_GATE = FAIL，REAL_DOMAIN_VALIDATION_PENDING = true。
- 构建命令为 `.venv/bin/python -m backend.app.vision.fixed_detector_v2.cli build --version <new-version>`。可用 `report --version sprint01-b-r1` 查看该构建的实际门禁。Phase C 在另行授权后开始，实验训练需要先补齐经人工确认、可追溯的类别覆盖，尤需正确的食用鸡肉，并保留独立真实厨房测试集。

- 完整离线回归由本机虚拟环境执行。682 passed, 12 warnings in 119.87s (0:01:59)。Phase B 的本地交付提交以 “Deliver Phase B photo flow and reviewed dataset tooling” 为标题。

## Phase C · 预训练开放词汇识别

- 保留 Phase B 提交 `b60c5f1`。V2 固定八类 **VISION_EXPERIMENTAL_TRAIN_GATE = FAIL**，完整发布也 FAIL。新路线使用预训练模型，不以 V2 H1/H2 补齐为前置。
- 选定官方 YOLO‑World v2-S 640 FP32 ONNX。代码与作者所选权重版本均标记 GPL-3.0，精确修订、权重 SHA-256、WSL 导出和 Pi 验证命令见 [实验导出交接](YOLOWORLD_EXPORT_HANDOFF.md)。现有 Pi 没有官方导出所需的旧版 GPU/OpenMMLab 环境，真实候选导出转交 WSL。没有安装 YOLOE-26n，也没有改动生产虚拟环境。
- 冻结清单 50 张（8 calibration、42 frozen），全部为已有本地图片，经人工查看，保留来源、许可、SHA 和 presence 标签。精确 SHA 不重复，感知哈希距离 ≤6 的成对重叠为零。样本包含单食材、多食材、非目标物、活鸡与食用鸡肉。只比较 10 个明确英文提示词，后续根据证据扩展到 50–100 类。最终清单 SHA-256 `06615bf432d86e437e6141a8da7ec7b456b402893e818489bcf81c5a53916ebe`。
- OWL-ViT 官方缓存 `cbc355fb364588351c5d51c7f74465e8e7ec6f72`，权重 612,983,940 B。最终 42 图，阈值 0.35，TP 21、FP 3、FN 16，precision **87.5%**、recall **56.8%**、micro F1 **68.9%**、macro F1 **44.1%**。多食材完整命中 0/3，非目标误识别 0/9。逐图记录位于 `data/handoff/open-vocab/owlvit-frozen-v1.json`。
- 逐类按支持数 / P / R 列出。甜椒 11 / 100% / 73%，西兰花 4 / — / 0%，胡萝卜 5 / 80% / 80%，食用鸡肉 1 / — / 0%，鸡蛋 2 / 100% / 100%，蘑菇 2 / 100% / 100%，土豆 2 / — / 0%，番茄 6 / 71% / 83%，洋葱 3 / — / 0%，豆腐 1 / — / 0%。无预测时 precision 为 —，计算 macro 时按零分。部分支持数很小。
- Pi 5 以两线程运行，OWL-ViT 构建加首图 5.30 秒，warm p50/p95 **2.99/3.30 秒**，进程峰值 RSS **1,510,784 KiB**。这是 provider 路径实测。YOLO-World 未取得自定义 ONNX，真实质量、耗时、RSS 和导出体积均未测。
- **ZERO_SHOT_VISION_QUALITY_GATE = FAIL（OWL-ViT 基线）/ NOT_VERIFIED（YOLO-World）**。基线 recall / Macro F1 低于 75% / 80%。
- **PI_INFERENCE_PERFORMANCE_GATE = FAIL（OWL-ViT 基线）/ NOT_VERIFIED（YOLO-World）**。基线超过 warm p95 ≤2 秒。
- **VISION_PROVIDER_INTEGRATION_GATE = PARTIAL**。Pi 上隔离安装的 ONNX Runtime 1.23.2 已跑通合成图的 CPUExecutionProvider、真实坐标反变换和 HTTP 上传到候选输出。双请求确认同实例复用，公开端 404。合成图不代表真实模型效果，待导出真实权重后补齐照片验收。
- **REAL_DOMAIN_VALIDATION_STATUS = PENDING**。本次是有审核的公开图代理集，鸡肉、豆腐及多食材支持有限，缺独立真实厨房验证。下一步先在 WSL 运行导出交接，再同清单运行真实候选，之后根据少数失败类确定最小补充数据。
- 相关回归 **42 passed**（开放词汇、部署、照片、推荐），导出脚本通过 bash 语法检查。没有进行训练或公网启用。

### Phase C · Pi 实机验收

- 回传 ONNX 51,127,173 B，SHA-256 `80ceb012441f12bddcea7f51222fcf4b75c5bfb89f0ae378e55be6a87ebf261e`，sidecar SHA-256 `916368a6f2a72d26849182e8ee3796c2b8f88fe99a00b7445f9a91555ab1b238`。SHA256SUMS 四项均通过，词汇哈希和顺序一致。Pi ONNX checker 和 ARM64 ORT 1.23.2 确认 RGB FP32 NCHW `1×3×640×640`、四个输出及标准 opset 12 NMS。8 张校准图逐图检查计数、填充、ID、顺序及 XYXY 反变换，结果一致。WSL 的 49 图 / 101 框是导出等价性证据。
- 按 8 张 calibration 比较 2/4 线程。warm p50/p95 为 0.944/1.045 s 与 0.746/0.839 s，选择 4 线程。固定阈值 0.35，calibration Micro F1 为 42.9%，高于 0.25/0.45/0.55/0.70 的 40.0/33.3/33.3/0%。图内按类 NMS 底线 0.25、IoU 0.65、最多 100 框，应用不能从现有导出恢复低于 0.25 的框。冻结清单及真值哈希不变。
- 42 图冻结对比（OWL‑ViT / YOLO‑World）。Precision **87.5/51.7%**，Recall **56.8/40.5%**，Micro F1 **68.9/45.5%**，Macro F1 **44.1/17.5%**。多食材完整命中 0/3 与 1/3，非目标误检 0/9 与 1/9。YOLO‑World 15 TP、14 FP、22 FN，全部 FP 为甜椒（8）和番茄（6），鸡胸肉误报甜椒，鸡蛋照片无合格候选。

| 类别 | 支持 | OWL‑ViT P/R | YOLO‑World P/R |
|---|---:|---:|---:|
| 甜椒 | 11 | 100/73% | 50/73% |
| 西兰花 | 4 | —/0% | —/0% |
| 胡萝卜 | 5 | 80/80% | 100/40% |
| 食用鸡肉 | 1 | —/0% | —/0% |
| 鸡蛋 | 2 | 100/100% | —/0% |
| 蘑菇 | 2 | 100/100% | —/0% |
| 土豆 | 2 | —/0% | —/0% |
| 番茄 | 6 | 71/83% | 45/83% |
| 洋葱 | 3 | —/0% | —/0% |
| 豆腐 | 1 | —/0% | —/0% |

- Chromium 390 px 真实双图上传，首张混合食材 **2.21 秒**，续张鸡蛋 **1.70 秒**。确认照片中的番茄，手填模型漏检的鸡蛋，推荐并打开 variant 1 番茄炒蛋详情。线上公开模式保持关闭。
- **ZERO_SHOT_VISION_QUALITY_GATE = FAIL**。保留 OWL‑ViT 为较准确的实验选项，YOLO‑World 仅显式本地实验，不替换默认路径。最小改善方案是单独补少量食用鸡肉、鸡蛋、甜椒与番茄易混图用于校准，先测试高风险混淆的候选标记或抑制，再以新的独立测试集确认。当前误检与漏检一起出现，全局提阈值在校准集已降低召回。
- **PI_INFERENCE_PERFORMANCE_GATE = PASS（YOLO‑World 的 provider warm p95）**。**VISION_PROVIDER_INTEGRATION_GATE = PASS（实验集成，含手动补录）**。**REAL_DOMAIN_VALIDATION_STATUS = PENDING**。原 V2 训练和发布 gate 仍为 FAIL。
- 关掉浏览器与测试服务后，用同一锁定配置重复测量，42/42 图的 presence 输出完全一致。YOLO‑World 冷启动含首图 **0.894 s**、warm p50/p95 **0.688/0.968 s**、峰值 RSS **352,704 KiB**。OWL‑ViT 对照 **5.30 / 2.99 / 3.30 s** 和 **1,510,784 KiB**。原始逐图输出和校准对照保存在 `data/handoff/open-vocab/`。
- 实机验收提交标题为 `Validate YOLO-World v2-S on Raspberry Pi`。针对性开放词汇、部署、照片及推荐回归 42 passed（1.79 秒）。

### Phase C · 有限视觉质量优化结案

- 以 `7021c64` 为基线。新校准 18 图、独立测试 21 图，均覆盖 10 类，包含多食材和非目标场景。31 图复用可信本地素材，11 张新增许可图中使用 8 张。场景及资产在两组之间分离，历史 42 张冻结验收集保留。诊断、逐类支持、逐图结果和复现命令见 [视觉质量报告](PHASE_C_QUALITY.md)。
- 固定配置后的独立集 Precision / Recall / Micro F1 / Macro F1。OWL‑ViT 原提示词 **87.5 / 31.8 / 46.7 / 35.7%**，聚合＋类别阈值 **77.8 / 31.8 / 45.2 / 30.4%**。YOLO‑World 原阈值 **26.7 / 18.2 / 21.6 / 12.1%**，类别阈值 **100.0 / 4.5 / 8.7 / 6.7%**，仅接受一个正确候选。两套校准配置均为多食材完整命中 0/4、非目标误检 0/4，候选拒识率 **69.0% / 95.8%**。
- 六张校准图的 NMS 前探针定位到低类别分数。官方输入路径拾回一项甜椒候选，重点漏检类别仍低于图内 0.25。保持已有 ONNX，未触发 WSL 重新导出。Pi warm p95 **4.06 s / 1.16 s**，YOLO‑World 性能继续 PASS。
- **ZERO_SHOT_VISION_QUALITY_GATE = FAIL**，保持原门槛。**REAL_DOMAIN_VALIDATION_STATUS = PENDING**。两模型保留本地 experimental，视觉研发标为非阻塞并结束本轮实验。生产集成 `ee05e1d` 保留。下一阶段为用户设置和产品完善。
- 开放词汇、OWL‑ViT、预处理和 VisionService 回归 **28 passed**。

## Phase D · 用户账户、厨设与产品完善

- 基线 `858c4c8`。启用可复用的站点身份存储与 CookWhat 厨设、收藏 API。用户库在独立路径采用事务初始化和可重复迁移。临时验收使用 `/tmp/cw-phase-d.f905Pt/users.sqlite`，候选菜谱库 `data/candidates/sprint01-r2/cookwhat.db` 保持只读，SHA‑256 `6456c0c12ca90e753ce26a9d63d2c3bc6a3b4982db0ea9c6711b613888944be4`。
- **ACCOUNT_AUTH_GATE = PASS（本地）**。Argon2id、注册登录退出、服务端会话、Cookie 安全属性、登录轮换及账号/连接方限流。HTTPS Origin 的 Secure Cookie 由定向测试验证。
- **USER_PREFERENCES_GATE = PASS**。保存常备主食、食材、调料配置和自选调料、厨具、人数、菜系、难度、耗时、少调料、语言及主题。验证建议排序保持可用性分组、常备项参与推荐、临时排除及重启恢复。份量换算要求已知原始人份与数值用量。
- **SESSION_PRIVACY_GATE = PASS（本地）**。匿名拒绝私有读写，两个账户隔离，伪造用户 ID、跨源请求、缺陷 CSRF 值及过期或已注销会话无法读取/写入。客户端凭据未进入 localStorage，浏览器禁读会话 Cookie。临时食材和照片不写入用户库。
- **FAVORITES_GATE = PASS**。菜谱详情收藏、收藏列表、取消收藏，验证跨账户隔离和重新登录恢复。
- **PRODUCT_UI_GATE = PASS**。Pi 5 Chromium 在 390 px 和 1280 px 重验注册、登录、退出、厨房设置、推荐、收藏、语言、深浅色、手动匿名流程及无横向溢出。公网视觉入口隐藏。
- **SUBPATH_COMPATIBILITY_GATE = PASS（应用侧）**。Pi 浏览器访问 `http://127.0.0.1:8096/cook/`，定向测试覆盖根路径、`/cook`、`/cook/` 和剥前缀后的上游路由。启动命令及剩余外层接入契约见 [Phase D 交接](PHASE_D_ACCOUNT_HANDOFF.md)。
- Mainweb 当前 Supabase admin 身份及 Cookie 剥离代理需要在最终部署验收前统一身份权威、核实管理员授权，并在本地代理联调转发规则。线上服务、代理与正式用户数据未参与本轮。本轮未部署、推送或继续视觉研发。
- **FULL_REGRESSION_GATE = PASS**。Pi 主机完整离线 pytest 为 **692 passed、12 warnings、124.25 秒**。开发期定向账户及部署回归 6 passed。Phase D 本地开发验收完成，进入最终部署验收准备。

## Phase E · 统一站点身份与发布准备

- 基线 CookWhat `3b1d5f8`，Mainweb `2dbc758`。Mainweb 候选 `480e451` 保存在本地 `phase-e-cookwhat`。线上 Mainweb 构建源 `3d3f88f` 和 CookWhat `ee05e1d` 保留。无推送、部署、线上策略修改或注册开放。
- **UNIFIED_IDENTITY_GATE = PASS（本地合约）／待真实 Supabase 验证**。Mainweb 服务端验证稳定 UUID、刷新、退出与撤销后拒绝旧 token；两个应用共用一个站点会话。CookWhat 只接收短效签名断言。公开模式拒绝启用本地 Argon2id 密码服务，开发备用保留。暂停身份替身后，匿名推荐实测仍可从 Next 代理访问。
- **ADMIN_AUTHORIZATION_GATE = BLOCKED（生产）**。仓库现有策略曾授予 authenticated Journal 图片存储权限，旧签名入口缺少管理员校验。候选修复在隔离 PostgreSQL 17 验证了匿名、普通、自我提权、撤销、管理员合法访问，SQL 重复执行通过。真实 Supabase RLS、grants、管理员映射和项目注册状态未取证。生产注册不得开放。
- **PROXY_SECURITY_GATE = PASS（本地）**。Pi 上实际 Mainweb Next 代理通过 HTTP 测试及 Chromium 390 px/1280 px。验证匿名、普通用户注册和登录、两账户隔离、临时排除、收藏、语言/主题、错误 Origin、CSRF、伪造头及视觉 404。个性化 no-store。隔离生产构建经回环 HTTPS 复验 Secure、HttpOnly、SameSite=Lax、Path=/ 和 __Host- Cookie。真实公网入口仍待验收。
- **PERSISTENT_STORAGE_GATE = PASS（候选布局）**。生产计划使用专用服务账户、`/var/lib/cookwhat/users.sqlite`（0600）及独立只读候选菜谱。已核对 302 个 active variant ID。真实账号目录尚未创建。
- **BACKUP_RESTORE_GATE = PASS（本地）**。SQLite 快照、完整性与外键校验、7 日/4 周保留及防覆盖恢复。真实本地业务快照恢复后，两次独立生产模式启动均读取到既有设置和收藏。
- **SERVICE_READINESS_GATE = PASS（本地配置与运行）**。systemd 候选语法通过。8187 回环隔离运行，无 Torch 或 ONNX Runtime 映射。开机启动、自恢复及实际资源限额待安装后验收。
- **PRODUCTION_REGRESSION_GATE = PASS（Pi 本地）**。完整离线 pytest **694 passed、12 warnings、135.77 秒**；定向 9 passed；Mainweb TypeScript 和隔离 Next.js 生产构建通过。匿名推荐同输入结果逐字节一致，每路径 30 次。Phase D 直连 p50/p95 **116.45/188.77 ms**，Phase E 直连 **116.52/212.62 ms**，经本地 Next 代理 **148.03/226.73 ms**。
- **DEPLOYMENT_READY_GATE = BLOCKED**。等待目标 Supabase 权限证据与真实 HTTPS 验收。候选服务、数据路径、环境变量、启动、切换及回滚顺序见 [Phase E 交接](PHASE_E_DEPLOYMENT.md)。

### Phase E · 真实 Supabase 只读取证

- CookWhat `a92ac2a` 与 Mainweb `480e451`。生产 Mainweb 构建和候选发布配置对应项目 `afzallwkbdoqzadkewdz`。真实 Auth settings 为 `disable_signup=true`。Mainweb 当前开关未设置，候选默认关闭，计划保持 `SITE_AUTH_ALLOW_SIGNUP=0`。
- **PRODUCTION_SUPABASE_INVENTORY_GATE = BLOCKED**。未找到受授权 PostgreSQL 连接；原库存脚本已核实仅只读。匿名 HEAD 在所有所测类别均为零，无法据此确认 RLS 或权限。
- **ADMIN_MAPPING_STATUS = UNVERIFIED**。生产映射、grant、函数/视图及 `auth.sessions` 待真实快照。**PUBLIC_SIGNUP_STATUS = CLOSED**（真实 Auth 配置）。
- **REQUIRED_POLICY_CHANGES = 待核定**。生产源码的服务端签名调用面缺管理员授权，历史 SQL 给 authenticated 广泛的 Journal 图片存储访问。保持注册关闭，候选修复的实际差异等待目录证据。未执行任何变更 SQL。
- **ROLLBACK_READINESS = PREPARED / SNAPSHOT PENDING**。已补充只读快照、Dashboard 步骤、回滚顺序及普通 JWT 直接 API 验收方案。[真实权限取证交接](PHASE_E_SUPABASE_INVENTORY.md)

### Phase E · 生产权限快照对照

- 已解析 Dashboard CSV 内嵌 JSON（2026-12-04 17:11 UTC）。确认生产 Journal 的 authenticated 管理策略和私有 `journal-images` 的四条对象策略允许任意登录账户操作。两张 Journal 表的 anon/authenticated ACL 过宽。生产尚无管理员映射或 `site_access()`，`auth.sessions` 三列兼容。公共注册保持关闭。
- 已准备精确迁移、对应回滚和统一只读补查。真实 `rls_auto_enable()` 已确认 SECURITY DEFINER 与宽 EXECUTE，返回类型及触发器绑定尚待补查，同时核对 Storage bucket 策略、操作者权限及暴露 schema。未运行变更 SQL，发布仍待权限修复和验收。[生产修复操作顺序](phase-e-permissions/ORDER.md)

- 最终补查确认 `rls_auto_enable()` 为受限的 `event_trigger`，由启用的 `ensure_rls` 在建表 DDL 后调用。Journal entries 实际为零，Storage 对象计数为零但需从 Dashboard 核实可见性。已收到一个有效格式的本地管理员 UUID 候选，未写入映射。
- **正式切换待授权**。Exposed schemas 需从 Dashboard 核实，postgres 的 Storage owner USAGE 为 false，实际策略 DDL 支持需经授权探针确认。旧服务端签名入口必须先隔离。默认回滚保留收紧后的权限。[最终维护窗口顺序](phase-e-permissions/ORDER.md)

### Phase E · 正式切换执行准备

- 用户确认生产 Exposed schemas 仅 public/graphql_public，目标桶为空，Storage ALTER POLICY 事务探针成功，管理员归属已核实，公共注册继续关闭。按已核实快照生成了带原子预检的私有最终 SQL，未执行。
- Mainweb `480e451` 已用真实 Supabase 项目配置独立构建，原线上构建与 unit 已保全。CookWhat `a92ac2a` 与实际 Next 候选已在 8187/8186 回环确认代理 health、注册关闭、匿名推荐、私有接口 401 和视觉 404。回环烟测已停，使用的是临时数据库。
- **SERVICE_READINESS_GATE = 回环候选 PASS，生产安装 BLOCKED**。主机当前账号执行安装与维护需要交互式 sudo。已准备主机安装、维护隔离和切换命令。真实 Supabase 没有受授权的直接数据库连接，正式事务由 Dashboard 执行。生产权限、管理员、普通用户直连、备份、重启及公网业务仍待验收。未创建测试数据，线上未切换。**DEPLOYMENT_READY_GATE = BLOCKED**。

- 维护首次执行在 `8186/cook/api/v1/health` 预检停止。8187 同样返回 500。已从生产 unit 日志与同 venv ASGI 探针确认 FastAPI 0.165.1 与安装的 OpenTelemetry API 1.46.0 日志调用签名不兼容。单独指定内置 NoOp 日志提供器后探针 200。已准备仅修复 CookWhat 候选的 systemd 环境并复验后进入维护的主机脚本，无须重建或安装依赖。
- 现场核对旧 Mainweb 仍监听 `*:8000`，未出现维护 drop-in。cloudflared 为 token 管理的 Tunnel，未发现独立 80/443 反向代理监听。旧公网仍为主页 200、`/cook/` 308。正式 SQL 必须等维护脚本确认公网 503 与 8000 仅回环后再在 Dashboard 执行。生产门禁仍 BLOCKED。

- 公网已进入维护，8000 仅回环（用户实测）。首轮正式 SQL 在 DDL 前的 ACL 预检抛出 P0001，事务无法提交。最新 Dashboard 导出与冻结基线逐字段比对，唯一变化为 Storage 的 buckets、objects 上 anon/authenticated 四项 ACL 从 `arwdDxtm` 收窄至 `arwd`。所有者、RLS/FORCE、grantor、其余 ACL 及 Journal ACL 均一致。新私有迁移保留全部预检，使用双向 JSON 集合比较并采用已核实的更窄权限。反向脚本继续保留现行 Storage ACL，无权恢复旧宽 grants。正式迁移及验收仍待 Dashboard 执行。

### Phase E · 公网切换与验收

- 用户确认生产 Supabase v2 已提交，六项只读核验为 true。维护状态及候选健康复核后，切换 Mainweb `480e451` 与 CookWhat `a92ac2a`。公网主页及健康为 200，`/cook/` 308 至 `/cook`，视觉 API 404。8000、8187 和保留的 8087 都只监听回环。旧构建的 7 个服务端动作引用均不在候选的清单中。公共注册保持关闭。
- **DIRECT_API_RLS_GATE = PASS（生产普通用户）**。真实普通 JWT 与公开 API key 经正样本对照验证公开、非公开链接、私有和草稿读取，普通用户 PATCH/DELETE 不生效，未获授权的图片元数据和对象读取、签名、更新被拒绝。公网公开与非公开详情和签名图片可用，私有/草稿返回 404。
- **PROXY_SECURITY_GATE、SERVICE_READINESS_GATE、BACKUP_RESTORE_GATE = PASS（生产覆盖项）**。公网 HTTPS 核对 Cookie、Origin、CSRF、未登录与普通用户管理员拒绝。Chromium 390px/1280px 验证推荐、普通账号、语言、深浅色、设置及收藏。CookWhat 重启后界面读取原有设置和收藏。实际备份恢复到隔离文件并读取同一测试数据。主机服务 active，无 failed unit，定时器 enabled/active，清理后备份成功。快速在主题写入期间点退出曾出现过期提示，等待主题保存完成后退出通过。
- 清理完成。仅删除本轮临时普通账号、4 篇测试文章、2 张图片及关联记录、CookWhat 用户数据，复查 Supabase 对象与记录已不存在，刷新清理后备份。
- **DEPLOYMENT_READY_GATE = PENDING**。候选已恢复公网服务，真实已授权管理员的正向登录/管理和与普通用户的双账户隔离尚待操作者回报。未使用管理员凭据或模拟管理员。 [生产部署记录](PHASE_E_DEPLOYMENT.md)

### CookWhat 1.0.1 · 双语与厨具修复

- 本地版本化候选保留 302 个 active RecipeVariant ID，103 个旧厨具 ID 均有映射。新增六组厨房设置，推荐仍检查独立规格和数量。无生产变更。
- 某些离线初稿错译食材、时长和烹饪操作。候选只写入可核对译文及规则可转换的数量。英文尚缺 271 个 active Dish、280 个 active RecipeVariant 名称、354 种食材和 2618 条制作步骤，发布阻塞。
- Chromium 390px/1280px 本地流程通过，定向 11 项和完整回归 696 项通过。厨具规范化、旧用户设置兼容和推荐回归通过。UI 静态扫描及主要浏览器流程通过，菜谱覆盖与本体覆盖未过。 [覆盖报告和增量部署准备](COOKWHAT_1_0_1.md)

- **1.0.1 RC2 翻译断点**。Codex 直接翻译并保存前 22 个 active 变体，续做从 ID 23 开始。食材名称 450/450、菜名 22/291、变体名 24/302、制作步骤 146/2641、原文数量 1223/1698、步骤提示 2/2、备注 19/19。源文哈希、数字和菜谱结构检查通过。仍缺英文内容，完整 API、回归、浏览器及部署验收待译文完成。 [RC2 断点和重建命令](COOKWHAT_1_0_1.md#rc2-翻译断点)

## 1.0.1 正式交付

全量中英文目录、稳定菜谱 ID、旧厨具 ID、回归以及 Chromium 桌面和移动端验收已通过。2026-12-05 00:19 UTC 已发布源码提交 `c69874c`，真实公网登录、推荐、厨具、双语详情、设置与收藏验收通过。 [1.0.1 验收记录](COOKWHAT_1_0_1.md)
