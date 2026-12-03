# CookWhat 项目恢复与技术交接审计

2026-12-03 · Raspberry Pi 5 · 工作树快照基于 `9ab622fbe3d51320fea181354106328c3ed2d7d7`。供下一位维护者决定先修什么、哪些产物可以信任。本文中的测试数包含未提交代码。

## 1. 执行摘要

| 判定 | 审计结果 |
|---|---|
| PROJECT_CONSTITUTION_RECOVERED | **PASS**。产品目标可恢复，文档中的阶段与生产模型称谓有冲突，见 §3。 |
| RECIPE_DATA_STATUS | **PARTIAL**。本机有 282 道 Dish、292 个 active RecipeVariant，含 272 个 HowToCook 变体。能从本地原料重建主要计数与配料，但存在角色、别名、去重与来源版本问题。 |
| RECOMMENDATION_ENGINE_STATUS | **PARTIAL**。规则与两档输出已运行，真实菜谱能触发错误的“现在就能做”。 |
| 测试与产品 | **675/675 通过**。种子 CLI 可用，完整库可由 Python 调用。缺少面向用户的 Web/API、确认编辑和详情入口，两个流程都还未形成独立 Web MVP。 |
| 最新工程节点 | 已提交的 M2.5G 受控采集有代码、报告和现存资产佐证。M2.5G.3 双 gate、适配器、分组和计数已落地于本地工作树。训练交接完整性仍有阻塞。 |
| V2 gates | 逻辑清单实验 **PASS**，release **FAIL**，真实域验证 **pending**。发布目录有 **31 个跨 split 相同 SHA-256**。新增公网资产被写成旧 V1 来源。 |
| MODEL_ARTIFACT_INVENTORY | 本机有可运行的官方 OWL-ViT 和历史 GroundingDINO 权重。本机未找到训练过的 CookWhat 固定检测器权重或导出件。 |
| PRIMARY_RECOMMENDED_NEXT_STEP | **修复真实菜谱的可做性和手动查询结果**。只给冰和果蜜即可被推荐柠檬水；此问题同时影响手动和拍照路径。下一步计划见同目录 NEXT_IMPLEMENTATION_PLAN.md。 |

证据标记适用于整行或段落。**VERIFIED_CURRENT** 表示本轮读取了实物、执行了代码或重算；**HISTORICAL_ONLY** 表示仅有当时报告、缓存或用户提供的历史；**INFERRED** 表示由已列证据作出的判断；**NOT_VERIFIED** 表示条件不足；**NOT_FOUND** 表示在说明的范围内查无该项。除特别标记外，本文的现存文件、代码行为和计数均为 VERIFIED_CURRENT。

## 2. 仓库和环境

| 项目 | 实测 |
|---|---|
| pwd / Git 根 / remote | 均为 `/home/hyatin/CookWhat`；origin fetch/push 均为 `git@github.com:Hyatin/CookWhat.git`。未联系远端。 |
| CURRENT_HOST | `HyatinRaspberryPi5`，设备树 Raspberry Pi 5 Model B Rev 1.1，Debian GNU/Linux 13.8 trixie，Linux 6.18.65+rpt-rpi-2712，aarch64。 |
| 容量快照 | RAM 7.9 GiB，可用约 5.7 GiB；swap 2 GiB。工作分区 235 GiB，已用 42 GiB，可用 184 GiB。临时文件系统 4 GiB。仓库连同依赖约 8.7 GiB，其中 data/vision 5.1 GiB、.venv 2.1 GiB、models 662 MiB、.git 约 490 MiB。 |
| Python | 系统及项目 .venv 均为 3.13.5；项目要求 >=3.11。另见用户目录的 oled-env、tts/piper-venv，未用于项目。 |
| 项目 .venv 已有依赖 | SQLAlchemy 2.0.52、Pydantic 2.13.4、pytest 9.1.1、Pillow 12.3.0、torch 2.13.0+cpu、torchvision 0.28.0+cpu、transformers 4.39.3、huggingface-hub 0.36.2、groundingdino 0.1.0、NumPy 2.5.2、SciPy 1.18.0。FastAPI、uvicorn、onnx 和 onnxruntime 在该环境 NOT_FOUND。 |
| REMOTE_TRAINING_HOST | HISTORICAL_ONLY：Windows/WSL Ubuntu-24.04，RTX 3070 Ti Laptop GPU 8 GB，路径 ~/CookWhatTraining/TRAINING_READY_V2。本机 ~/CookWhatTraining 为 NOT_FOUND，远端 NOT_ACCESSIBLE / NOT_VERIFIED。Pi 上有同名系列交接压缩包。 |
| 服务 | 宿主机只读查询 `systemctl show cookwhat.service` 得到 LoadState=not-found、ActiveState=inactive、SubState=dead。无仓库部署单元。其他名字的服务、外部代理和线上域名路由 NOT_VERIFIED。 |

## 3. 恢复的产品约定

AGENTS.md 和 CLAUDE.md 均为 1,679 行。两者差异限于文件名、代理称呼和相应引用。第 1–18、20、29 节支持以下产品契约。第 19/19a 节包含较晚的视觉及数据约束。.claude/settings.local.json 为历史工具权限设置。

- 独立服务，预期入口 hyatin.com/cook。在 Pi 5 本地推理、查询本地 SQLite、做确定性推荐。开发期可离线辅助整理数据，正常请求零付费 token。
- 输入可来自多张临时照片或手动输入。识别后允许确认、删除、换词、补录，低置信度需要复核。当前食材随会话结束，上传应临时处理后丢弃。登录用于主食常备项、调味、设备、份数和长期偏好；可在会话排除常备项。核心体验对匿名用户开放。
- 中文菜谱优先，支持地域菜系与国际菜；Dish 聚合多个 RecipeVariant。食材有稳定 ID、层级、按语言命名及别名；匹配方向是持有子类可满足宽泛要求。替代有方向、质量和上下文。CORE、REQUIRED、SEASONING 参与可用性，OPTIONAL、GARNISH 通常可略。
- “现在就能做”要求食材/可接受替代、调味和必要设备满足。“补一点”按缺少项的重要性衡量。数量先做提示；难度、耗时、调味复杂度等偏好影响排序。BASIC/WELL_STOCKED/CUSTOM 描述可用调味料，MINIMAL 的意图用少调味偏好表达。设备允许必要、偏好和同组替选。
- 入库先解析、映射、匹配、校验，再发布；未知字段保留 NULL。必需项未解要隔离，调味未解需保留占位，可选项丢弃应告警。保存来源、路径、哈希、许可与归属，保护手工数据。i18n 默认 zh-CN，名称与结构分开；英文回退及扩展语言均有位置。
- 账号设计为可复用的站点能力。生产预期服务端会话、Secure HttpOnly cookie、Argon2id、HTTPS、滥用防护与适用的 CSRF 保护。当前没有账户服务或持久会话。

**冲突的裁决依据。** 第 24、32 节仍写 M0 only，第 27 节把 Web、认证、部署列为未来 M3/M4/M5。README 宣称 M2 与早期 101 个导入变体；历史与当前库不同。§19 将 OWL-ViT 称为生产模型，model_manifest.json 的 selected_candidate 实为 null，较晚的 M2.3/M2.4 实验又拒绝其作为默认生产路线。§19a/M25E 设计要求全部 H gate 与用户许可，G.3 后续决定仅在实验计数中豁免 H3。完整发布标准与真实域要求仍有效。未发现取消 local-first、匿名手动流程、照片短期处理或 Pi 目标的修订。上述阶段标题都不能单独决定已交付范围。

## 4. Git 历史、工作树与恢复点

本地所有可达提交（请求的 40 条窗口实际只有 5 条）如下。

| 日期 | Commit | 能证明的范围 |
|---|---|---|
| 08-14 | c6e3bf2 / m0-complete | 领域模型、seed、规则推荐；今天仍可执行。 |
| 08-15 | 2996c71 / m1-complete | 真实导入器及持久化；main 和本地 origin/main 均在此。 |
| 08-21 | 02c102f | M2.5E 设计、配置与设计测试。 |
| 08-21 | b25a866 | M2.5F 数据管线、基于 V1 的锁定/门禁测试。 |
| 08-24 | 9ab622f / m2-local-vision | M2.5G 的 acquisition、self_capture、排除项清查和报告。阶段报告为 249/73，227 锁定、27 回收、68 新增。该提交中的单批 acquisition_report 另记录 100 次尝试、0 成功，不宜用单批文件推定累计下载。 |

**最新可确认已完成的已提交工作**为 M2.5G 的受控采集阶段；精确的当时 322 张发布目录是 HISTORICAL_ONLY。现存逻辑集验证了全部锁定项、27 本地回收项和更多外部项。**最新部分完成**为 M2.5G.3：两级 gate 的本地实现和覆盖量已验证，真实发布目录完整性、来源及模型交付尚未收口。M2.5G.1/.2 没有独立可达提交、tag 或明确命名的正式报告；389=316+73 是历史交接数，本机未发现可重放的对应 split。不能把每次采集或改动准确归属到 .1/.2。HEAD 后没有可达的新提交。分支无 upstream，本地只有这两个分支、一个远端跟踪引用及上列两个 tag。

**Last known clean checkpoint**：最新可定位的提交树为 9ab622f，最近有 tag 且与本地远端跟踪引用相同的是 2996c71。旧时整个目录曾经 clean 的最后时刻 NOT_VERIFIED。reflog 记录移动历史，无法证明未跟踪文件当时为空。仅按 HEAD 重建会遗漏当前能通过测试的视觉代码和数据。

审计前 `git status --porcelain -uall` 为 9 项已跟踪修改、1,735 个未跟踪文件、暂存 0。下面按实际路径归属分类；成批生成的同类文件按目录收录。A 指交付单元有实现与测试证据，B 指仍有实现缺口，C 为实验工具，D 为数据/生成件，E 为无关，F 为证据不足。文件保留原处。末尾附逐路径索引。

| 路径（在同一路径下的残留另注） | 类别与证据 |
|---|---|
| README.md；pyproject.toml | B／F。前者混用早期性能、计数；后者已加 vision 依赖及 slow 标记，可用现有环境运行，干净安装未验证。 |
| backend/app/vision/fixed_detector_v2/gates.py、cli.py；tests/vision/test_m25f_pipeline.py | A（双 gate 行为）／B（实物校验边界）。cli 的 build 输出、pipeline 序列化两级判定，report 读取保存文本；当前文件 141 项测试通过。 |
| 同目录 splitter.py、pipeline.py、acquisition.py | splitter 的按类 dev 目标重算一致（A）；pipeline 的残留文件、来源字段和 negative 发布路径有缺口（B）；Flickr 适配已实现，在线重试效果 NOT_VERIFIED（B）。 |
| data/vision/fixed_detector_v2/acquisition_report.json | D，工作树为一次 12 次尝试/4 成功的批次结果。 |
| 未跟踪 AGENTS.md；docs/SELF_CAPTURE_PLAN.md；docs/vision/；G.3 完成报告 | 分别为 F（交接说明）、C（采集规划/历史研究）与 D（历史完成报告）。与新证据冲突处见 §8–10。 |
| 未跟踪 backend/app/vision 下的 schemas、recognizer、vocabulary、preprocessing、postprocessing、service、providers | A：协议、服务、OWL/mock 与 CLI 有测试和实测。GroundingDINO 为 C，只有候选研究和历史评估。 |
| data/vision 根部本体快照、词表、标签映射、标注 schema、模型及 benchmark manifest；network_benchmark/ | 配置/快照及实验结果；D/C。网络 benchmark 中未跟踪 12 个元数据/评估文件，图像忽略。 |
| data/vision/fixed_detector/ | 1,653 个未跟踪件。254 张原图，4 份根 JSON，training/ 457、TRAINING_READY_SUPERSEDED/ 458、TRAINING_READY_V2/ 472、TRAINING_READY_V2_PATCH/ 8。D；旧 bundle 已被替代，脚本与 patch 属历史实验交接。 |
| 未跟踪 scripts/；tests/vision/ | 30 个脚本/配置，识别 CLI 为 A，其余训练、采集、评估及标注辅助以 C 为主；13 个测试文件/包标记属于 A（本轮已执行测试），不证明训练实际发生。 |

E 未找到可确认的无关工作树编辑。候选废弃项包括 TRAINING_READY_SUPERSEDED、多个平行下载脚本、已拒绝的开放词表生产路线。不能据此删除。Git 当前索引无图像或模型二进制；V2 正式图、清单、split、quality、V1 CSV cache、数据库、模型权重都受忽略规则影响。V1 图与 bundle 则大量处于 **未跟踪且未忽略** 状态（未跟踪 JPG 共 935 个）。整目录加入 Git 有大文件及再分发风险。

## 5. 当前架构

实际入口为 Python 包和 CLI。推荐路径为 `scripts/demo_recommend.py → resolve_input_names_to_ids → RecommendationRequest → RecommendationEngine(session).recommend → classify_variant / score_variant → DishRecommendation`。demo 的 build_session 每次建立内存 seed 库。完整 DB 需要自己构造 Session。数据入口为 `scripts/recipe_ingest.py → HowToCookImporter → run_pipeline → validate_recipe → _publish_recipes`。source_sync 是外部源同步工具，本轮没有调用。

视觉路径为 `scripts/recognize_ingredients.py → VisionService → VisionRecognizer → RecognitionResult.confident_ids`。服务构造函数注入 provider 和词表；推荐只依赖 canonical IDs 和 SQLAlchemy Session，两者没有硬依赖。训练、采集、单图推理分属不同入口。

## 6. 功能实现矩阵

| 子系统 | 状态 | 源码、执行证据及边界 |
|---|---|---|
| 后端领域与服务 | IMPLEMENTED_AND_TESTED | backend/app/domain/{models,enums,schemas,localization}.py；dataclass 请求/结果，SQLAlchemy ORM；engine.py 的 Session 注入，CLI argparse 处理参数。tests/test_models.py、test_localization.py 和两条 CLI smoke 通过。 |
| HTTP 服务 | NOT_STARTED | 仓库无 ASGI app、FastAPI 路由、HTTP DI、统一异常响应、健康检查或服务端 upload 限制。CLI 能对格式错误、缺文件给出错误。 |
| 产品前端 | NOT_STARTED | frontend/、package.json、页面/路由与前端测试配置 NOT_FOUND。上传/相机、多图合并、确认/替换/删除、手动输入表单、结果/详情页、loading/error、响应式移动端和 UI 本地化均无交付。scripts/annotate_captures.html 是数据标注辅助。 |
| 持久化与导入 | IMPLEMENTED_AND_TESTED（SQLite/主流程）；PARTIAL（数据质量） | backend/app/database/{engine,seed}.py 的 create_db/init_db/seed_all、ingestion/{mapping,dish_matching,validation,pipeline}.py 和 sources/howtocook.py；18 张实际表，create_all、外键；无版本迁移工具。真实源临时重建以及 tests/ingestion/ 通过。见 §7。 |
| 推荐 | PARTIAL | recommendation/{classifier,scorer,engine,config}.py；tests/test_recommendation.py 的 availability/substitution/seasoning/equipment/hierarchy/variant/quantity 用例通过。真实导入角色会产生错误可做性，未知时间进入排序。 |
| 视觉协议、开放词表、mock | IMPLEMENTED_AND_TESTED | vision/{recognizer,schemas,vocabulary,service,preprocessing,postprocessing}.py、providers/{owlvit,mock}.py；离线单图和真实加载测试通过。GroundingDinoRecognizer 在 providers/groundingdino.py 为 IMPLEMENTED_NOT_VERIFIED（本轮未重测）。 |
| 八类检测器运行时 | PARTIAL | fixed_detector_v2/{models,hashing,grouper,splitter,gates,pipeline,cli,acquisition,self_capture}.py 做数据工程。训练/评估/导出模板存在；应用无固定模型 provider、权重对应的 decoder 或 ARM 端导出件。 |
| 账户/匿名/隐私 | DESIGN_ONLY（账户及持久偏好）；匿名 CLI 已验证 | domain/schemas.py 的 staple_ingredients、custom_seasonings、user_equipment 是请求参数。无用户表、身份路由、密码哈希实现、cookie/session/token 或登录依赖；暂无每会话排除保存项功能。CLI 读取已有路径，未发现自动持久化照片的服务；HTTP 上传、清理、会话隔离与鉴权均无可执行链路。 |
| 部署 | PARTIAL（本机 CLI）；公共服务 NOT_STARTED | pyproject.toml、scripts/demo_recommend.py、recognize_ingredients.py 可由 .venv/bin/python 启动。无项目 systemd、Docker、反代、生产启动脚本、静态站集成或 CI workflow。Pi 研究脚本 scripts/benchmark_pi_performance.py 存在。线上实际路由 UNKNOWN。 |

## 7. 菜谱库、推荐规则及正确性

只读打开 data/cookwhat.db（immutable=1）。文件 946,176 字节，SHA-256 `b16cd8036d6aebd7d86ee7d850e7c6ceec6d0b0d00f094ab77a4252ca713487d`。integrity_check=ok，foreign_key_check 零异常。

| 实测对象 | 结果 |
|---|---|
| 菜谱及菜系 | Dish 282，Variant 292（全部 active），种子 20、HowToCook 272。按 Dish：chinese 263、chinese_home 12、chinese_sichuan 4、italian 2、japanese 1。菜系本体 10 项。新建导入 Dish 默认 chinese，不能据此判断地域。 |
| 本体与名称 | ingredients 424，含 parent_id 的 20；ingredient_names 506（zh-CN 424，en 82，均 primary）。设备 12，替代 12。导出的 canonical_ingredients.json 与 DB 的 ID 集差 0。221 个食材 ID 含非 ASCII 字符，例“葱”“蚝油”，与文档的稳定英文 ID 目标有偏离。342 条中文主名等于 ID，其中 121 条是小写英文/数字/下划线。 |
| 别名 | data/mappings/ingredient_aliases.json 有 769 个键、1,246 个别名条目。414 个键存在于当前 DB，355 个尚无对应行。105 个别名指向多个键，例“花生油”。source-specific ingredient_map.json 为空。公开 demo 只查 IngredientName 和 ID，实测认“番茄”不认“西红柿”，虽然后者在 alias 文件中。 |
| 内容 | 2,366 条配料（CORE 38、REQUIRED 894、SEASONING 1,318、OPTIONAL 43、GARNISH 73），2,591 步、2,591 个中文步骤文本、325 条设备关系。零无步骤/无配料变体，零空白步骤文本，零非正的已填 quantity；2,264 条 quantity 为 NULL。当前 variant 下重复 ingredient_id 的组合 16 组，需要按用途核实，不能机械删除。 |
| 来源 | 1 个外部 RecipeSource（howtocook，Unlicense，含归属）。data/manifests/howtocook.json 与 data/raw/howtocook/.git 版本同为 0477799945082b72d6ac5c86a9752fddccf086e4；本地 LICENSE 相符。272/272 的 source_path、16 位原文件哈希均匹配；source_recipe_id、URL 俱在。所有 source_revision 却是字面 local，source_url 指向可变 master，未存逐变体 imported_at。20 个 seed 无外部来源，符合其手工性质。 |
| 空值与重复 | 导入时间 prep/cook 各 272 个 NULL，servings 有 189 个 NULL，difficulty 无缺；292 个变体中 active_minutes 有 290 个 NULL。重复外部 (source_path,hash) 组 0；同 locale+精确菜名跨 Dish 重复组 0。语义去重未完成：番茄炒蛋/西红柿炒鸡蛋同时作为独立 Dish 返回。 |
| 重放与未解 | 本地 raw 共发现 368 份；当前代码 dry-run 解析/验证通过 272、隔离 96、解析失败 0。含 166 条必需食材未解错误、1 条无配料错误（同菜可多错）。在新建临时 SQLite 实际 publish 重建 282/292/424，所有已发布源路径的 (配料 ID,角色) 多重集与现库相同。库内未解调味占位 0；可发布记录有 35 个未解 OPTIONAL 分布于 26 个变体，发布跳过且 validation 没有相应告警。旧 data/staging/howtocook_report.json 写 368 valid/0 published；不能作为发布账本。 |

**推荐逻辑实际生效。** 食材和常备项取并集，匹配顺序为精确、子类满足父类、定向替代；CORE/REQUIRED 和缺失调味累计 importance，缺失重量阈值为 6。EQUIVALENT/GOOD/ACCEPTABLE 可满足替代，CHANGES_RECIPE 对身份相关要求不作普通满足。调味可用集合 BASIC 4 项、WELL_STOCKED 12 项或 CUSTOM；PREFER_FEWER 是排序偏好。必要设备未满足会阻止“现在能做”，按组任一可用支持备选。设备缺失仍可进入“补一点”，应展示缺设备。每道菜优先选择可行组再按分数挑 variant，组内按缺重、替代质量、少调味、难度、时间、设备满足和利用率排序。食材数量未作硬门槛，quantity_warnings 暂空。饮食排除、用户自定义时间/难度过滤与份数换算尚未接入请求。

**真实反例。** variant 94 的原文 data/raw/howtocook/dishes/drink/柠檬水/柠檬水.md 把柠檬列为主料、冰可选，并列雪克杯。DB 把 lemon 记 GARNISH、ice 记 SEASONING，无设备行。请求仅 `['ice','果蜜']`、无设备，结果 can_cook_now 含“柠檬水”。全库有 2 个变体没有 CORE/REQUIRED（另一个为蔗糖糖浆）；这是一组复核线索，逐配方语境才可判定角色。映射阶段的全局 role hint 会覆盖原文角色。另一个可重现问题是 engine.recommend 将未知 prep/cook 经 or 0 相加；272 个导入变体因此带 0 分钟进入排序。resolve_name 的 locale → zh-CN → 任一主名 → ID 回退已测试，不能弥补名称缺失或同义 ID 分裂。

## 8. 固定检测器 V1

`data/vision/fixed_detector/` 下，manifest.json 描述原始候选清单 748（620/128），annotations.json 有 748 个记录、1,960 个目标，原始 bbox 是归一化的两角坐标。磁盘 images/ 有 **254** 张 JPEG，Pillow 全量解码成功。真正冻结的 splits.json 和 TRAINING_READY_V2/coco_format/annotations 下的两套 COCO 记录对应如下。

| 冻结 split | 唯一 ID | 目标框 | 找不到图像 | V2 同侧锁定且 SHA 与原图相同 |
|---|---:|---:|---:|---:|
| FIXED_TRAIN_V1 | 183 | 490 | 0 | 183 |
| FIXED_DEV_V1 | 44 | 107 | 0 | 44 |

两侧互斥。其余 27 张 V1 目录图像属于冻结 split 外的本地回收池。annotations.json SHA-256 为 `cc16e9469a690f90f28621cf56637afcaf3683c41705969dd679d606654534f2`；splits.json 为 `bb7c37ab81eef25580f2bb2fe8b423f8254262082b20455494e439eefa59c628`。均等于历史权威值。训练用 class ID 来自 TRAINING_READY_V2/yolo_format/dataset.yaml、COCO categories 和 NanoDet 配置，见下表；旧 manifest 的 classes 从 egg 开始，不能按其数组下标解码。TRAINING_READY_V2 名字中的 V2 是**交接包版次**，内含的仍是这套 V1 split。

## 9. 数据集 V2 实物

读取 candidate_manifest.json、configs/v2_config.json 和 splits/*_image_ids.json，按每张图中出现的唯一类别计数。逻辑上 **528 张 = 432 train + 96 dev**，1,379 个像素 xywh 框（1,091 + 288）。每张图至少一条注解。528 个 positive 候选与清单一一对应。按原 source_asset_id 对照 V1 images/ 和冻结 split，分解为 **227 锁定 + 27 本地回收 + 274 外部新增**。清单自身将 528 条 origin_dataset 全填作 fixed_detector_v1，不能用该字段推算来源。

| ID / 类别 | train 当前 | 目标 | 缺口 | dev 当前 | 目标 | 缺口 | CookWhat dev 组 / 目标 | 来源（train/dev） |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| 0 bell_pepper | 74 | 40 | 0 | 16 | 12 | 0 | 0/3 | Open Images 74/16 |
| 1 broccoli | 47 | 40 | 0 | 12 | 12 | 0 | 0/3 | Open Images 47/12 |
| 2 carrot | 52 | 40 | 0 | 12 | 12 | 0 | 0/3 | Open Images 52/12 |
| 3 chicken | 54 | 40 | 0 | 12 | 12 | 0 | 0/3 | Open Images 54/12 |
| 4 egg | 42 | 40 | 0 | 12 | 12 | 0 | 0/3 | Open Images 42/12 |
| 5 mushroom | 52 | 50 | 0 | 15 | 15 | 0 | 0/3 | Open Images 52/15 |
| 6 potato | 82 | 40 | 0 | 12 | 12 | 0 | 0/3 | Open Images 82/12 |
| 7 tomato | 48 | 45 | 0 | 15 | 12 | 0 | 0/3 | Open Images 48/15 |

目标来自当前逐类配置，比通用 dev≥10 更严格。每类均为 100% open_images_v7/public。自拍 0、negative 0、quarantine 实物 0，各空目录只有 .gitkeep。没有 .part/.partial/.tmp/.incomplete 候选文件。未发现独立 V2 annotations/instances_{train,dev}.json，框保存在 candidate_manifest 的 annotations 中。8 个 class name 均能映射当前 SQLite ID。

**文件级交叉核对。** 重跑 deterministic_split 与两份发布 ID 清单集合完全一致。528 张候选重算 SHA-256 与项目 64 位感知哈希（实现为相邻像素差值 dHash），均与清单一致。核对尺寸、类集合、框数、有限值、正面积和严格边界，错误均为 0。按指定 split 的发布副本逐图 SHA 相同，缺失 0，锁位置及原图字节错误 0。逻辑两侧 SHA、已记录 source_group 和感知距离 ≤6 的相交数均为 0，528 个分组、最大组 1。source_group_id 每图唯一，未证明现实中不同照片一定来自不同场景。

| 磁盘发布目录 | 当前清单应有 | 实有 JPEG | 多出 | 缺少 |
|---|---:|---:|---:|---:|
| images/train | 432 | 445 | 13 | 0 |
| images/dev | 96 | 114 | 18 | 0 |

**目录间相同内容有 31 份。** pipeline.build_v2 在已有目录仅补拷贝目标文件，重新分配后不会淘汰旧位置；用目录扫描训练会造成实际泄漏。按已校验 ID 清单读取才能复现零逻辑泄漏。31 个精确重复也构成目录级感知/同资产组重叠。正式数据未经整理。

**许可与来源。** 全部 528 条 provenance_status=legacy_unverified、license_status=unknown_legacy、asset_license_id=NULL、redistributable_with_dataset=false。无本批资产被记作 verified。另有全部 usable_for_local_training/redistribution_allowed/derivative_allowed/commercial_use_allowed=true，全部取得/登记时间同为 2026-08-21T00:00:00Z，所有 301 条未锁定项的 notes 都称从 V1 回收。pipeline.import_candidates 的固定日期、来源、许可及 URL 模板与实际 Flickr 路径脱节。对 274 条新外部资产套用历史豁免违背“新未知许可应隔离”。H12 的状态通过无法证明逐图权利已核实。acquisition 的单资产注册路径还有依赖 Provenance 默认 verified 的风险。

**可用的离线修复证据。** 用 source_asset_id 查主机已有 ~/fiftyone/open-images-v7/{train,validation}/metadata/image_ids.csv，528/528 找到逐图条目，都有作者、落地页和 CC BY 2.0 许可 URL；445 份候选字节 MD5 与该记录 OriginalMD5 相符。余下 83 份需区分缩略图/重编码等来源并建立对应关系，字节差异原因 NOT_VERIFIED。索引匹配未改变正式许可状态。不要要求用户为这步先自拍或再次下载。

**标签语义。** 本地 Open Images class-descriptions.csv 的 /m/09b5t 为 Chicken。对含类 3 的 66 张按清单顺序每 5 张取 1 张、取前 12 张看图，12 张均显示禽鸟/饲养场景，未见厨房鸡肉。样本包括 asset_id 前缀 759e547777、22d2764b11、c4ecd86b13。此样本足以否定“计数合格即鸡肉标注合格”；其余图的逐框语义和漏框率 NOT_VERIFIED。每图至少一框不能代替完整标注审核。

## 10. 两级质量门禁

实际执行只读 CLI report，并单独以候选实物、现有 split、config 和明确 v1_dir 调用 gates.run_all_gates、run_experimental_train_gate。下表为**当前代码返回值**，与 quality/QUALITY_REPORT.txt 一致。右栏列出门禁覆盖边界。

| Gate | 重算 | 实际含义 |
|---|---|---|
| H1 train / H2 dev | PASS / PASS | 八类缺口均 0，见 §9。 |
| H3 domain | FAIL | 各类独立 CookWhat dev group 都是 0，均需 ≥3。 |
| H4 exact overlap | PASS | 代码查 ID；额外按清单哈希亦为 0，实际目录为 31。 |
| H5 group | PASS | 两个逻辑 split 组交集 0。 |
| H6 perceptual | PASS | 清单跨侧距离 ≤6 为 0。 |
| H7 bbox | PASS | 1,379 框。独立检查取消实现中的 1 像素容差仍全部通过。 |
| H8 image reference | PASS | 代码检查 candidate 路径。独立核对指定 published_path 全在，但多出的目录文件不在门禁输入内。 |
| H9 class contract | PASS | 八类顺序正确，ID 越界 0。语义见 chicken 抽样。 |
| H10 role | PASS | 当前无 negatives。另用纯内存构造无框 calibration_only negative，splitter 把它分进 train，H10 仍 PASS。配置禁止 calibration_only/evaluation_negative 训练，train_negative_enabled=false；未来负样本的发布隔离尚未落实。 |
| H11 provenance | PASS | 实现检查九个非空字段，未验证实际作者、时间、URL 来源。 |
| H12 license | PASS | 528 个 explicit unknown_legacy，无逐图 verified。未限制哪些资产有资格套用 legacy。 |
| H13 positive coverage | PASS | 432/432、96/96 有框。 |
| H14 baseline | PASS | 本轮传入 V1 路径并复算两份权威 SHA。 |
| S1 balance | PASS | 82/42，报告四舍五入 2.0。 |
| S2 size | PASS | 按相对面积小/中/大 245/648/486。 |
| S3 domain | WARNING | 0/528 CookWhat。 |
| S4 hard negative | WARNING | 0，门槛 50。 |
| S5 source | WARNING | 同一来源 100%。 |
| S6 within-split duplicates | PASS | 逻辑 split 内距离 ≤6 为 0。 |

**V2_EXPERIMENTAL_TRAIN_GATE = PASS；V2_DATASET_RELEASE_GATE = FAIL；REAL_DOMAIN_VALIDATION_PENDING = true。** 只有 H3 阻断了当前程序的 release 汇总。实际交接还受目录泄漏、来源与鸡肉标签阻断。此 PASS 不能作为本轮开训授权。

G.3 的 QualityReport、双 gate 汇总、cli.cmd_build、落盘/读取报告和 TestExperimentalTrainGate 均已存在。acquisition._load_targeted_flickr_index、download_image_with_fallback 已接到 acquire_from_open_images（Flickr 原图、缩略图、GCS；退避与等待），scripts/acquire_remaining_gaps.py 是针对剩余类别的独立脚本。计数目标已达到，单批报告 4 成功/8 失败，历史 429、403/404 有记录，实时限流 NOT_VERIFIED。下载脚本并不构成完整恢复账本；未发现需要续传的已登记半文件或当前必须联网填补的数量缺口。

## 11. 模型、训练与导出

| 类别 / 本机工件 | 身份与证据 |
|---|---|
| 官方预训练 OWL-ViT | ~/.cache/huggingface/hub/models--google--owlvit-base-patch32/snapshots/cbc355fb364588351c5d51c7f74465e8e7ec6f72/；配置、processor、词表和权重齐。model.safetensors 612,983,940 B，SHA-256 `4dbe0399f0b7d7c8dddf1535a98769cc30743bebc877aea681998c8d984ce52b` 匹配 manifest；备选 pytorch_model.bin 613,049,157 B，`02437334ba11db56a312a6c3f0f351f610a1075751bfe36b689636a826d5b531`。已于 Pi 离线实推。 |
| 官方预训练 GroundingDINO | models/groundingdino/groundingdino_swint_ogc.pth，SHA-256 `3b3ca2563c77c69f651d7bd133e97139c186df06231157a64c507099c52bc799` 匹配 manifest。实际 693,997,677 B，manifest 写 694,190,443 B，大小字段有误。另有模型缓存 bert-base-uncased 的 safetensors（440,449,768 B），属于文本骨干资源。 |
| V1 模型 / TRAINING_BASELINE_STATUS | **HISTORICAL_ONLY**。用户交接的 YOLOX-Nano final mAP@[.50:.95] 10.9%、AP50 19.0%、best mAP 约 12.95%；NanoDet-Plus best epoch 80，mAP 13.36%、AP50 23.28%、AP75 11.91%；final epoch 300，mAP 10.97%、AP50 19.71%。M25E_DESIGN.md 可佐证部分指标。nanodet_model_best.pth 历史 SHA-256 `e8f55609f4f9e56344fe283c8865a33927d8d0348f154fe455ab3c2416f7b363`，本机文件、原始训练日志、逐 epoch 评估和可复验权重 NOT_FOUND。 |
| V2 模型 / V2_TRAINING_STATUS | **NOT_FOUND（当前主机）/ NOT_VERIFIED（远端）**。无能绑定 528 图 V2 清单的训练日志、训练配置快照或模型输出。 |
| MODEL_EXPORT_STATUS | scripts/export_yolox_nano.sh、export_nanodet_plus.sh 为调用外部框架并校验 ONNX、做 dummy inference/输出 checksum 的脚本。项目 .onnx、.tflite、.ncnn/.param、固定检测器 .pt/.pth/.ckpt/量化成品 NOT_FOUND。可见的其他 ONNX 属 Piper 语音模型。没有可确认的 CookWhat 权重测试 fixture 或未识别的项目候选工件。mock provider 不含学习权重。 |

训练源码、类别文件、评测入口在 scripts/{cookwhat_yolox_nano.py,cookwhat_nanodet_plus.yml,train_*_v2.sh,eval_*sh} 与 V1 的 TRAINING_READY_V2/、TRAINING_READY_V2_PATCH/。patch 的 EXECUTION_MANIFEST.json 和 v3 脚本区分 YOLOX/NanoDet 的 CUDA 环境；上层旧 requirements 与 patch 版本不同，有上游权重哈希待首下填充的字段。查看 ~/TRAINING_READY.tar.gz、~/TRAINING_READY_V2.tar.gz、~/TRAINING_READY_V2_PATCH.tar.gz 的成员（458、470、8 个文件），未含训练 checkpoint、模型导出或训练日志。未运行解包安装、导出、训练、GPU 评估。

## 12. Pi 5 本地推理与部署准备度

真实单图 smoke 取已有 network_benchmark/images/tomato_00.jpg，输入 1600×1067，OWL processor 配置 768×768，PyTorch CPU、默认词表与 0.70/0.35/0.10 策略，以缓存 revision 强制离线加载。两个框均为 CONFIDENT tomato（0.8531、0.7877），去重后的 accepted IDs 为 [tomato]。CLI 报 inference_ms **14,428.8 ms**（包含服务预处理），total_ms **14,443.2 ms**（不含模型构造）；进程总耗时 **17.78 s**、峰值 RSS **1,505,504 KiB**。这是一次冷进程 smoke，稳态中位、p95、并发容量 NOT_MEASURED。

- Open-vocabulary 路线能在 ARM64 上运行。OWL 用 HF processor 解码 boxes、按图像宽高归一化，借 prompts 映射 ID；postprocessing.assign_status 和按同 ID 的 NMS（IoU 0.5）运行。只有 CONFIDENT 进入自动接受；无候选 detection 在 NMS 中会被丢弃。默认 98 个 visual + 7 个 ambiguous 类，比 README 的早期词表大。HF from_pretrained 固定 revision，但代码未强制 local_files_only，部署需要明确离线配置和完整缓存。
- preprocessing 支持 JPEG/PNG/WebP、EXIF 旋转、RGB 与最长边 1024；VisionService 只用该结果做校验，provider 又打开原文件。HTTP 体积/像素/并发限制与临时文件生命周期未实现。
- HISTORICAL_ONLY：README 约 1.9 s；network_benchmark/results/pi_performance.json 的 105 类、292 prompts 配置 warm median 10.12 s。holdout_frozen.json（20 图）presence recall 0.0556、F1 0.1053、multi_recall 0；groundingdino_pilot.json（36 图）raw recall 0.3333、multi_food_recall 0。单张 tomato 成功不能推翻这些失败样例或证明当前真实厨房准确率。
- 固定检测器的训练历史、导出成功、可部署、实际在 Pi 可用是四个独立验收点。V1 仅有训练历史；V2 本机无训练证据；二者都无可验证的导出/Pi 推理。通用 NMS、Pi benchmark 工具均已有，但未找到适配固定头的解码、端到端 canonical 输出、INT8 校准/量化或已验证的 ARM64 固定模型运行时。两者大小、输入输出实测、延迟、RSS、检测类均 **NOT_MEASURED**。现有模板输入 416 不代表已成功导出。

## 13. 测试与运行健康

项目根 pyproject.toml 配置 pytest、testpaths=tests、slow 标记；训练 requirements 分开。项目依赖没有可复现整个 Pi 视觉环境的锁文件。仓库前端测试配置、CI workflow 均 NOT_FOUND。

| 运行 | collected | passed | failed | skipped | deselected | errors | 时间 |
|---|---:|---:|---:|---:|---:|---:|---|
| .venv 的 pytest 9.1.1，完整套件含 slow | **675** | **675** | **0** | **0** | **0** | **0** | **152.26 s** |

在 /tmp 独立工作副本运行 pytest -ra --continue-on-collection-errors --tb=short -p no:cacheprovider --basetemp=临时目录。代码/SQLite/manifest 复制，小测试 fixture 和发布 DB 写入临时目录，体积大的图像、CSV、预训练权重作为只读输入使用。HF_HUB_OFFLINE=1、TRANSFORMERS_OFFLINE=1、关闭第三方 pytest 插件自动加载和 bytecode 写入。真实 provider 与其 CLI slow case 均成功。12 个告警来自 pytest fixture 类方法、Pillow getdata、HF resume_download 的弃用提醒。旧 .pytest_cache 留有 25 个 lastfailed 键（含 owlvit 模块），没有对应 traceback 可恢复旧根因。**本次无 failure 需要归类**，没有把历史 torch 错误算作本轮失败、跳过或已由某次代码变更修复。

其他 smoke 包括 recipe_ingest（实际 raw → 临时 SQLite）、内存 seed demo、全库只读推荐、V2 report 及内存重算、真实单图推理、手动组合下述桥接。前端 smoke 为 NOT_AVAILABLE（无入口）。

## 14. 产品级端到端判定

| 目标流程 | 已走通的真实步骤 | 中断点 / MVP 判定 |
|---|---|---|
| A 照片 | 现成 JPEG → 真实 OWL → 两个番茄框 → 一个 canonical tomato。审计在调用方补入 egg，把 accepted IDs 交给全库引擎，得到 4 道现在可做、43 道补一点；可从所选 seed variant 1 读到 5 步。 | 无浏览器拍摄/上传、交互确认/增删、多图合并、推荐到详情的产品入口。这个桥接是审计调用，不是应用自带操作。照片 Web MVP **PARTIAL**。 |
| B 手动 | `demo_recommend.py 番茄 鸡蛋` 输出番茄炒蛋（10 分钟）和蛋炒饭（缺米）。完整 SQLite 用相同 IDs、BASIC 和 wok/saucepan/frying_pan，4/43/235 道分入 now/near/unavailable。 | 独立可用的是种子命令行原型。完整库目前要在代码中注入 Session；CLI 不展示食谱步骤，未提供 Web 表单、确认/编辑或详情。手动 Web MVP **PARTIAL**，最接近可交付路径。 |

手动入口无需加载 torch、识别器或账户。构造 VisionService 可以更换 provider；识别异常不影响另起的手动查询。尚无同一界面内的“识别失败 → 改为手填”。可先把推荐结果做正确，再用一个匿名手动会话把已有模块串起来。

## 15. 技术债与阻塞登记

“阻塞”指影响的交付阶段，不代表全部需要本阶段处理。

| 严重度 | 模块 / 已有证据 | 阻塞范围 | 建议处置 |
|---|---|---|---|
| 高 | 推荐正确性。variant 94 无 lemon 仍可做；原文可选的 ice 成了必需调味，设备遗漏。role hint 跨菜谱生效。 | 手动/照片全库 MVP | 优先修复菜谱语境和受影响的导入变体；用真实原文、真实推荐请求验收。 |
| 中高 | 时间及本地化。272 个未知耗时按 0 排序，常用“西红柿”查不到，105 个多义映射。 | 可信手动输出 | 保存 unknown 到展示端，对有歧义的名字要求选择；限制自动替换到现有 canonical ID。 |
| 中 | 导入和去重。35 条 OPTIONAL 未解未警告，source_revision=local，部分中文主名是英文 ID；重复番茄炒蛋。 | 继续规模化导入；不妨碍验证已有规则 | 补告警/版本标记，在已知同菜上做 variant 匹配；记录人工决策，避免全库盲目归并。 |
| 高 | V2 发布目录 31 个跨侧字节级重复；builder 只补拷贝且在失败 gate 下也产出开发数据。 | 使用目录的训练、评估与分发 | 从已验证清单输出到新的空版本目录，逐图检查双向集合和 SHA；真实目录级门禁通过后再交接。 |
| 高 | 数据许可。274 个新增公网资产走 legacy 路径；528 个 asset_license_id 为空；默认 verified/CC 授权路径与证据脱节。 | 固定模型训练交接、再分发 | 从本地逐图元数据按 ID 对账，记录作者、原 URL、许可、来源与字节对应关系；未证实的新资产按原约定隔离。 |
| 高 | 标签与域移。chicken 样本 12/12 为禽鸟场景，预期输入是食用鸡肉。每类 dev 真实域 0/3。H13 只查有框。 | 训练指标解释、生产选择 | 先复核全部 66 张 chicken 及框，区分活禽和厨房原料，保留 V1 原版；其后重新计算有效覆盖。不把公网图伪装成自拍。 |
| 中 | 负样本。当前 0 张；内存 calibration_only 会进 train 且 H10 放行。 | 首次实际使用 negatives | 在分配和发布前按角色分流，并测三种角色在文件系统的最终去向。 |
| 高 | 恢复可复现性。HEAD 缺工作树的大量实现，忽略了正式数据/模型与部分关键 manifest；另有 935 张 JPG 尚未忽略。 | 换机复现、G.3 移交 | 后续经授权分别保存源码改动和有权保存的清单/校验和，版本化资产索引；不整目录加入 Git。 |
| 中高 | 固定模型。Pi 无 V1/V2 训练权重、ONNX runtime 或导出物，远端未经核实。OWL 单图慢且历史 holdout 表现不足。 | 视觉 MVP、Pi 生产选型 | 日后核验 GPU 端配置/日志/SHA，再执行选定模型的导出一致性和目标设备测试。 |
| 中 | 运行环境。工具依赖范围较宽；Pi CPU 版本与 patch CUDA 环境不同；12 项弃用告警；模板使用外部框架目录和 ~/fiftyone 缓存。 | 干净机重建；当前测试不阻塞 | 保留已测运行组合，分开记录训练/Pi 环境，清晰配置离线 cache 和资源路径。 |
| 中 | 确定性与扩展性。classifier.find_substitution 遍历可用 ID 集合取首个替代，遇多个质量不同的选择未规定最优次序。engine 按全库变体循环并按 Dish 汇总。 | 多替代复现/大库规模，非当前单一反例必要前提 | 增加多替代边界用例，按质量和稳定 ID 选项；扩大库后实测再优化。 |
| 中 | Web、隐私、安全。无 HTTP 限流、传入图像字节上限、上传清理、鉴权会话；VisionService 校验后 provider 重开原图。 | 公网开放/上传；不阻塞匿名离线规则修正 | 推迟开放 HTTP 上传；届时验证图像大小、并发、删除行为、错误回退。账户阶段实现密码/会话/CSRF。 |
| 低 | 设备及偏好。quantity_warnings、饮食排除等接口不完整，无会话排除保存项或详情展示。 | 对应功能项，非数据恢复阻塞 | 后续以产品入口和用户请求驱动补齐。 |

## 16. 证据索引、复核方法与限制

- Git 只读命令包括 status --short --branch / -uall、log --oneline --decorate -40、branch -avv、tag --list、reflog、ls-files、diff、ls-tree。fsck --full --no-reflogs --no-progress --unreachable 显示 581 个不可达 blob、0 个不可达 commit。其中小于 2.5 MB 的文本候选也没有 G.1/G.2 名称或 389 total、316 train 等交接标记。无法从这些对象确认 .1/.2 的独立里程碑。
- 产品与历史资料涵盖 AGENTS.md、CLAUDE.md、README.md、docs/m25g_acquisition_report.md、docs/SELF_CAPTURE_PLAN.md、docs/vision/ 下候选模型、benchmark/capture 设计、M2.2–2.5 各报告及 fixed_vocabulary_route.md。V2 设计、G.3 报告、V1 原/修订/patch bundle 的 README 与执行 manifest 均与现存工件交叉核对。没有独立正式生产 release manifest 或 M2 release tag。
- 可复核的 SQLite 查询形如 `SELECT source_id,status,count(*) FROM recipe_variants GROUP BY 1,2`；校验 `PRAGMA integrity_check` 和 `PRAGMA foreign_key_check`。以 `file:data/cookwhat.db?mode=ro&immutable=1` 打开。完整库 smoke 可向 RecommendationEngine 注入只读 Session；导入重建应显式指定空的临时 --db-path。
- 门禁复核由 cli report 读取现存文本，再以 models.load_asset_manifest、splits/{train,dev}_image_ids.json、configs/v2_config.json 和 V1 实际目录调用 gates.run_all_gates。必须另外取两侧**目录中所有 JPEG 的 SHA 集合**求交；比较 candidate/published、source_asset_id/V1 原图、class_ids/annotations 以及 source_group 与 dHash。用 builder 在原目录重跑会改变证据。
- 本次固定的 V2 输入哈希如下。计数变化时应先核对输入版本。

| 文件（相对 data/vision/fixed_detector_v2/） | SHA-256 |
|---|---|
| candidate_manifest.json | 1680d8d8570a216220428ac359c3c6da6458757fcb9c3fc42486951b12d019b5 |
| splits/train_image_ids.json | 8d1192e55b42cecced93ac4d43a8c43980554a40f2e104b8af24b45e12435abe |
| splits/dev_image_ids.json | 9d31187286772045f7b78f74ee879a206787f352c52cec2f85bcc37d6a163028 |
| configs/v2_config.json | 9e1903f96e991e3d941407ddfaca58086ac9a8ae08dd8f149e8ef372862081bc |

- 当前主机检查范围为项目、已有模型缓存、用户目录中可定位的模型与训练交接包。GPU 机器、远程 Git 实时状态、提供方当前限流、网站实际入口及所有图片逐框人工真值均 NOT_VERIFIED。一次 Pi 真实图像运行不是基准分布。无证据时未补造产物。
- 审计完成状态 **COMPLETE**，下一阶段计划 **READY**。本轮没有修改业务代码、训练代码、V1、V2 或真实数据库，没有训练、公开下载、安装包、提交或发布。结束时与开始快照逐行比对 status -uall，差集仅为本目录两份报告；原有 tracked diff 的二进制补丁 SHA-256 前后一致，正式库、V1 两份基线和 V2 候选清单哈希复核一致。

### 工作树路径索引（审计开始时）

下列为 §4 分组的补充。斜线前缀内列出的文件共享分类依据；大规模生成集合用叶目录计数列示，便于与同一快照的 git ls-files --others --exclude-standard 复核。

- `./`（1） `AGENTS.md`。
- `backend/app/vision/`（6） `postprocessing.py`、`preprocessing.py`、`recognizer.py`、`schemas.py`、`service.py`、`vocabulary.py`。
- `backend/app/vision/providers/`（4） `__init__.py`、`groundingdino.py`、`mock.py`、`owlvit.py`。
- `data/vision/`（6） `annotation_schema.json`、`benchmark_manifest.json`、`canonical_ingredients.json`、`label_mappings.json`、`model_manifest.json`、`vocabulary.json`。
- `data/vision/fixed_detector_v2/`（1） `M25G3_COMPLETION_REPORT.md`。
- `data/vision/network_benchmark/`（5） `annotations.json`、`frozen_benchmark_config.json`、`manifest.json`、`pilot_split.json`、`splits.json`。
- `data/vision/network_benchmark/results/`（7） `dev_baseline.json`、`dev_baseline_v2.json`、`dev_low_threshold.json`、`dev_raw_diagnostic.json`、`groundingdino_pilot.json`、`holdout_frozen.json`、`pi_performance.json`。
- `docs/`（1） `SELF_CAPTURE_PLAN.md`。
- `docs/vision/`（8） `benchmark_capture_plan.md`、`fixed_vocabulary_route.md`、`m2.2_network_benchmark_report.md`、`m2.3_route_correction_report.md`、`m2.4_groundingdino_report.md`、`m2.5_fixed_detector_pilot_report.md`、`model_candidates.md`、`network_benchmark.md`。
- `scripts/`（30） `acquire_remaining_gaps.py`、`annotate_benchmark.py`、`annotate_captures.html`、`benchmark_pi_performance.py`、`build_fixed_detector_dataset.py`、`build_network_benchmark.py`、`build_training_bundle_v2.py`、`convert_yolo_to_coco.py`、`cookwhat_nanodet_plus.yml`、`cookwhat_yolox_nano.py`、`dataset_qa.py`、`diagnostic_raw_recall.py`、`download_openimages_fiftyone.py`、`download_openimages_flickr.py`、`download_openimages_parallel.py`、`eval_nanodet_plus.sh`、`eval_yolox_nano.sh`、`evaluate_benchmark.py`、`evaluate_groundingdino.py`、`export_canonical_ingredients.py`、`export_nanodet_plus.sh`、`export_yolox_nano.sh`、`extend_benchmark.py`、`recognize_ingredients.py`、`requirements-nanodet.txt`、`requirements-yolox.txt`、`setup_training_env.sh`、`train_fixed_detector.py`、`train_nanodet_plus_v2.sh`、`train_yolox_nano_v2.sh`。
- `tests/vision/`（13） `__init__.py`、`test_cli.py`、`test_m23_route_correction.py`、`test_m25_fixed_detector.py`、`test_m25b_training_bundle_v2.py`、`test_m25c_gpu_patch.py`、`test_model_integrity.py`、`test_network_benchmark.py`、`test_owlvit_provider.py`、`test_preprocessing.py`、`test_schemas.py`、`test_service.py`、`test_vocabulary_integrity.py`。
