# CookWhat — Product Delivery Sprint 01

> 本文是原完整开发任务的整合版，保留产品、推荐、视觉、训练和验收范围，并加入最新的低额度执行约束。不是原聊天指令的逐字副本。它是路线图，不是要求每次会话从头执行的任务清单。

## 0. 当前执行范围（优先于本文其他阶段）

**ACTIVE_PHASE: A — 推荐正确性 + 手动 Web MVP**

- 用户已将 Codex 切换到 GPT-6.2 Sol Low。优先单代理、短上下文、实际实现；不启动新的 subagents/forks。若旧代理仍在运行，先检查状态，停止非必要工作并保留已有成果。
- 从当前工作树和已有源码 checkpoint 继续，不重新做恢复审计，不重复已经完成的修改、备份、依赖安装或测试。
- 先查看 `git status --short`、`git log -5 --oneline` 及与当前阶段有关的 diff；不要输出大量未跟踪图片列表。使用 `rg` 和精准行范围，按需查阅相关项目约定，不反复读取高度重复的完整历史文档。
- 原任务的视觉数据修复、先进模型研究、GPU 训练交接均暂缓；已完成的子代理成果保留，未经验证不直接合并。不因视觉工作阻塞手动 Web MVP。
- 当前阶段依次完成推荐正确性、候选 SQLite 库、API、手动网页和端到端验收。先运行相关测试，收尾时完整测试一次。遇到测试失败先定位根因，不把真实缺陷隐藏为通过。
- 每次结束仅更新简洁进度记录 `docs/recovery/SPRINT_01_PROGRESS.md`：已完成事项、证据/测试、当前阻塞、下一条可执行任务、相关 commit、候选 DB 路径和启动命令。文件存在则续写或更新，不重新生成长报告。
- 当前阶段结束后停止，不自动启动视觉阶段。真正需要用户操作的外部依赖、不可逆操作或许可决策才询问。

## 1. 项目背景、真实基线及安全边界

CookWhat 是部署在 Raspberry Pi 5 上的 local-first 食材识别与菜谱推荐小应用，最终拟接入 `hyatin.com/cook`。用户拍照或手动输入食材，确认、增删后查询「现有条件可以完成」及「补一点就可以完成」，查看实际菜谱步骤。中文优先，匿名核心流程可用，正常运行零付费 LLM token，不长期保存临时照片或当次食材。

历史恢复依据：`docs/recovery/PROJECT_RECOVERY_AUDIT.md`、`docs/recovery/NEXT_IMPLEMENTATION_PLAN.md`、`AGENTS.md`、`CLAUDE.md`。它们是参考，不要每次重读。当前真实状态以代码、Git、数据库及测试为准。

历史审计基线（不是当前工作树最新计数）：Pi 5 / Debian aarch64 / Python 3.13；分支 m2-local-vision、当时 HEAD 9ab622f；675/675 测试通过；282 Dish、292 active RecipeVariant、424 ingredient、272 HowToCook 变体，原始文档 368 份（96 隔离）。已有 OWL-ViT 离线原型，单图约 14.43 秒；没有已核实的固定检测器 Pi 导出件。当前执行日志显示已创建部分源码 checkpoint、FastAPI/Uvicorn 已安装，推荐相关 32 个测试通过，具体完成范围仍需按 diff 确认。FiftyOne 与 Starlette 出现依赖冲突。

允许修复业务代码、导入器、推荐算法，构建版本化候选 DB，添加必要轻量 Web 依赖、API、前端、测试，经过验证后选择性本地提交。后续视觉阶段可在授权范围内清理发布数据、评估模型、制作 GPU 交接。

禁止：丢弃未提交成果、reset --hard、git clean、整目录 git add、覆盖原数据库/V1/历史模型结果、提交未知授权图像或大数据、盲目升级 Torch/CUDA、Pi 大模型训练、无界下载、付费 LLM API、擅自公网开放或修改反代、push/merge main。

复用已有 checkpoint；确认正式 SQLite 备份、源码 diff、未跟踪源码和关键 manifest/SHA 有可恢复副本。缺失才补，不重复备份大型数据。精确 ignore 数据生成目录而不是掩盖源码。项目文档仅更新存在冲突的阶段状态与生产模型称谓。

## 2. Phase A1 — 通用推荐正确性与菜谱数据

### 2.1 配方语境与导入

解决柠檬水案例的通用根因，而非写特殊判断。原文中的配方级必需性、可选性和分组优先于通用食材 role hint；人工确认的 recipe-specific override 可以显式纠正原文解析，必须有来源依据。区分 CORE、REQUIRED、SEASONING、OPTIONAL、GARNISH，未知语义保留警告或隔离。全局属性不能无条件覆盖配方角色。无 CORE 的饮品、糖浆按真实配方判断，不机械删除。必需设备及 OR 设备组正确解析，未解必需食材不得发布，可选/装饰未解有记录，未解必需调味保持占位或阻止错误可做性。

对全部 368 份本地 HowToCook 原文检查主料降级、可选项升级、设备遗漏、重复配料、未解食材、角色冲突、层级/替代错误。对隔离记录只做有证据的恢复，不追求全部强制发布，不联网扩大菜谱库。保存原始 source revision、hash、path、许可与归属。

未知 prep/cook time 不得变为 0 或获得最快菜谱奖励。部分已知时长不虚构总时长。

### 2.2 实体解析、约束与排序

- Stable ID、locale-specific exact primary name、exact alias、Unicode normalized exact match、明确同义映射、fuzzy suggestion。模糊匹配不得静默确认，歧义返回候选/要求选择；番茄/西红柿/tomato 对应同一 ID。用已有别名表检查已知多义项（历史 105），不大规模改名现有 ID。
- Ontology graph: child satisfies parent，不反向匹配。定向替代考虑方向、角色、质量、上下文及已有饮食约束；多个替代质量优先、稳定 ID tie-break，不依赖 set 遍历。
- Feasibility 与 ranking 解耦。Can Cook Now 必须满足全部必要食材、必要调味、设备、明确排除约束；可接受替代必须符合语境。Add a Few Ingredients 按缺失重要性/成本判断，明确缺主料、食材、调料、设备和替代关系。排名不能把不满足硬约束的菜提升为可做。
- 使用清晰确定性的分层或 lexicographic ranking，考虑缺失成本、主料、替代质量、利用率、调料复杂度偏好、设备、难度、已知耗时及稳定 ID。复用现有合理权重，不为了算法新颖而重写。292 个变体不需要向量数据库、图数据库或搜索集群；有性能证据才优化检索。

### 2.3 候选 DB

使用新版本候选 SQLite DB，不覆盖原库。保留手工 seed、必要 ID、原始来源；有限归并有明确证据的同义 Dish（番茄炒蛋/西红柿炒鸡蛋），保留每个 RecipeVariant 的独立来源。不可凭相似名称全库激进合并。重建/迁移需幂等，保留变更账本，检查 SQLite integrity_check、foreign_key_check。候选库可供本地 Web 测试，正式 DB 切换独立授权、可回退。

## 3. Phase A2 — 可用的手动 Web MVP

技术栈优先 FastAPI、Pydantic、SQLAlchemy、SQLite、Jinja2 或简单 HTML、原生 JS、CSS。复用当前已安装的 FastAPI/Uvicorn，不重装；执行 pip check，针对 FiftyOne/Starlette 冲突做最小处理，必要时隔离研究环境与 Web 环境。固定实际验证版本，不重装 Torch。手动路径启动不应依赖视觉运行时。

API 至少覆盖 health、ingredient search、equipment、seasoning profiles、recommendations、recipe details；vision/status 可报告 unavailable。建议 `/api/v1/...`，允许沿用现有接口命名。类型化输入输出、一致错误响应、合理输入限制、locale、request-scoped DB session；详情必须对应推荐所选 recipe_id；unknown 保持真实，不泄露内部异常、路径及秘密。

网页：中文默认、移动端优先、简洁美观；语言切换基础、搜索/autocomplete、食材 chips 增删、常备主食、调料 availability profile、厨具、已有少调料偏好、两档推荐、缺项与替代解释、菜谱详情、数量/步骤/设备/时长/难度/来源归属、空/loading/error 状态。不伪造菜谱图片或时长。照片入口可预留，并如实标识未启用；当前阶段不阻塞手动交付。

本地服务仅 bind 127.0.0.1；不修改公网代理。提供实际启动命令、数据库路径、访问方式，远程浏览器可使用 SSH 端口转发。确认实际 HTTP smoke 和可用时的浏览器验证，不能测试则明确说明。

### 3.1 当前阶段验收

- 冰+果蜜不得直接做柠檬水；缺 lemon 必须明确；原文必要食材与设备满足时可做，去掉仅可选冰仍可做。另一个无 CORE/REQUIRED 配方有语义复核结论。
- 番茄/西红柿/tomato 同 ID，同义 Dish 仅显示一次但保留原变体；多义词无静默误选。缺必要主料/调料/设备不得进入 now；定向替代稳定且按质量选择；未知时间不变 0。
- 对每个 active recipe variant 使用全库 invariant：满足必要条件时能做；移除任意未被替代/层级/常备项补足的必需项后不得仍可做；去除可选项不应无故阻塞。测试必须在 variant 层验证，不让其他变体掩盖失败。结合真实原文的回归，避免仅用 DB 自证语义正确。
- 368 份源文档有明确终态，发布/隔离变化有依据，原手工记录不受意外影响，幂等复跑无重复。
- API 测试 health/search/recommendations/details、坏输入、歧义、数据库会话、vision unavailable。浏览器测试移动端、增删食材、查询、详情、错误/加载状态。没有浏览器工具时如实记录，不假称通过。
- Pi 性能建议目标（待实测）：search p95≤150ms、recommendations p95≤500ms、detail p95≤150ms；记录合理负载下的 p50/p95、内存、启动，只有实测不达标才优化。
- 最终跑一次完整测试（历史 675 不是硬编码目标），报告失败/跳过/告警和实际证据。选择性本地提交通过验收的源码，不提交数据库或图像模型。当前阶段输出 RECOMMENDATION_CORRECTNESS_GATE、RECIPE_DATA_MIGRATION_GATE、MANUAL_WEB_MVP_GATE 独立判定。

## 4. Phase B — 照片流程与视觉数据（暂缓，待授权）

### 4.1 照片产品流程

实现拍照/上传→候选→确认/增删/编辑→推荐；多图合并、置信度区分、可纠正。现有 OWL-ViT 可作为明确 experimental 的本地联调 provider，不宣称生产可用。视觉异常/超时/缺模型，手动流程仍正常。API 提供 vision/status、vision/recognize。文件及解码像素限制、真实格式校验、EXIF、临时文件安全清理、文件名不可信、并发控制、超时/回退、离线加载、无第三方图片发送、不持久化当次照片/食材。输出 PHOTO_FLOW_INTEGRATION_GATE。

### 4.2 数据语义与物理完整性

历史审计：528 logical assets（432 train/96 dev）；实际目录 445/114 JPEG，31 个跨 split SHA 重复；274 新增公网资产误记 legacy；66 chicken 中抽检 12/12 为禽鸟场景，非厨房鸡肉。不能直接依据 experimental PASS 开训。

- 明确八类语义（食用鸡肉 vs 活禽、原材料 vs 成品、相似非目标），生成 asset ID/类别/bbox contact sheets，尽可能审核全部 528 张及全部 66 chicken；检查错标、错框和漏标，明确错误隔离、未核实 REVIEW_REQUIRED；自动模型仅辅助，不能伪造人工真值。
- 使用本地 `~/fiftyone/open-images-v7/` 元数据对账 creator、URL/landing page、license、ID、时间证据与哈希。区分 227 locked V1、27 recovered、274 new；445 MD5 匹配证据及 83 未匹配需分别核实。未知新资产按政策隔离，不套 legacy 豁免，不虚构许可或时间。
- 不改 V1 frozen baseline；使用空的版本化 staging 输出精确选择的图像与 COCO/YOLO 标注，核验实际目录与清单双向一致、无缺/多文件、跨 split SHA/group/perceptual leakage 为 0、标注引用/尺寸/bbox 合格。现有 dHash 不误称 DCT pHash；算法变化需要版本化及全量重算。失败版本不得冒充可训练数据。
- calibration_only/evaluation_negative 不得进入 train；train_negative 未验证仍禁用，测试真实文件最终去向。
- 修复训练实物门禁、语义、来源与使用资格；重算有效 H1/H2。H3 可以仅为实验训练豁免，完整 release 仍要求每类 ≥3 独立真实 CookWhat-domain dev groups；不得把网络图伪装成自拍。没达标就报告实际缺口，不要求用户立即自拍，不无界下载。
- 输出 VISION_DATA_INTEGRITY_GATE、VISION_EXPERIMENTAL_TRAIN_GATE、V2_DATASET_RELEASE_GATE 及 REAL_DOMAIN_VALIDATION_PENDING。

## 5. Phase C — 轻量视觉选型、GPU 训练和 Pi 验证（暂缓）

旧 YOLOX-Nano、NanoDet-Plus 只作历史 baseline，不盲目恢复两套训练环境。重新核实当时最新官方资料、代码和具体权重许可。候选方向包括 YOLO26n（AGPL/企业许可需确认）、RF-DETR-Nano、DEIMv2-Pico、RTMDet-Tiny，以及轻量 multi-label presence classifier（如 MobileNetV3 骨干）。候选列表是研究范围，不是必须全安装训练的要求。最多选两个主要候选；比较 Pi CPU、RTX 3070 Ti 8GB、迁移学习、ARM64 导出、许可、成本和可维护性。不得只看官方 benchmark 代替实测。

CookWhat 核心目标为 ingredient presence，可比较 object detection 与 sigmoid multi-label classification；后者不能用单标签 softmax，未标注目标不得默认作负类。完整标签确认后才从 bbox 派生图像级标签。最终尽量只维护一种生产模型。

使用可信数据、预训练迁移、受控增强、类别不平衡处理、validation-based best checkpoint、early stopping、seed、固定 split。独立 final test/challenge set 不参与模型选择和阈值优化。记录 presence precision/recall/macro & micro F1、per-class 指标、误识别、多食材、未知/非目标、校准；检测器额外报告 COCO mAP。Pi 实测端到端延迟、RSS、模型大小与导出一致性。建议目标（非保证）：precision≥0.85、recall≥0.75、macro F1≥0.80、warm p95≤2s。报告样本量和不确定性，不能为指标调整 final test。

外部 GPU 不可访问则生成可复现训练交接：可信 dataset manifest + SHA、干净 train/dev/test、八类映射、模型及许可、固定依赖/预训练身份、config、sanity/tiny-overfit smoke、训练/评估/导出/回传与 Pi 验证命令。核实 GPU 上历史 checkpoint/log/config/哈希，避免重复训练。无实际证据不宣称训练成功。输出 GPU_TRAINING_HANDOFF_GATE。

## 6. 后续产品完成范围（暂缓）

核心稳定后再实现账户与长期偏好（服务端 session、Secure HttpOnly cookie、Argon2id、CSRF/HTTPS/滥用防护）、常备项/调料/厨具/语言/偏好。最终 systemd、现有反向代理、HTTPS、资源控制与 `hyatin.com/cook` 集成，需要独立授权。暂不引入大型架构、复杂营养、精确库存、自动生成菜谱、大规模外部抓取、Kubernetes 等。

## 7. 交付与恢复规则

当前以第 0 节和 Phase A 为准。短续接命令只需指定 active phase 与当前进度文件，按需读取相关章节。不要把本路线图每一节都当作本轮强制任务。完成当前阶段后简洁汇报：实际功能、变更、测试、DB 路径、启动/访问方式、性能（若实测）、真正阻塞、Git 状态和独立 gates。后续视觉阶段再补相关独立结果。无需反复生成冗长审计文档或新微型 milestone。
