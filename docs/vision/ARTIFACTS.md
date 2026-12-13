# CookWhat Vision 产物与恢复索引

大型文件保存在现有受控暂存目录。SHA256 与状态在对应的 progress.json 中维护。

| 产物 | 项目内位置 |
| --- | --- |
| 8,502 张与 30,200 框输入包 | data/staging/hybrid-scale/CookWhat-1.3-detection-review.tar |
| 全量 FP32 完整证据 | data/staging/hybrid-scale/pseudolabels/windows-full-review.final.jsonl，SHA256 cebea2c7abac611c98d0e3777454266783afec0eb6053ee325ce136fd9930180 |
| 图片、来源组和近重复划分 | data/staging/hybrid-scale/training/provisional-split.jsonl |
| 当前阶段检查点 | data/staging/vision-reevaluation/progress.json |
| 统一逐图基准、输入和得分 | data/staging/vision-reevaluation/{roster.jsonl,*.metrics.json,windows/} |
| 全量食材能力清单和数据缺口 | data/staging/vision-reevaluation/capability-inventory.jsonl 与 capability-inventory.summary.json |
| 新增类别照片、原始标签与许可 | data/staging/vision-reevaluation/acquisition-gap-v1/ |
| 18 张本地人审界面与分层索引 | data/staging/vision-reevaluation/wp3-review-batch/index.html 与 roster.jsonl |
| 31 张诊断真值人工签核入口 | data/staging/vision-reevaluation/diagnostic-human-review.html |
| 综合分级清单 | data/staging/vision-reevaluation/quality-grade-v1.jsonl |
| 历史审核观察与风险交集 | data/staging/vision-reevaluation/wp3-review-batch.summary.json |

Windows 工作目录为 /home/jiang_weiyan/CookWhatHybrid-1.3-e195801/reevaluation。计划任务分别为 CookWhat-Vision-Diagnostic、CookWhat-Vision-Diagnostic-Extra、CookWhat-Vision-Diagnostic-Precision、CookWhat-Vision-WP3-Semantic。恢复脚本分别是 run.sh、extra.sh 、precision.sh 和 wp3.sh，共享 GPU 独占锁并按图片哈希去重续写。各命令把错误、退出结果和逐图预测写入目录内日志及 JSONL。启动前查询 Task Scheduler 的状态与 LastTaskResult，避免重复执行已完成作业。

## 审核与新增教师任务

- 离线审核包为 data/staging/vision-reevaluation/CookWhat-Vision-Review-v1.zip。Windows 端在 Downloads 中同名。Gold 和 Silver 独立页面分别需要审核 18 张和 26 张。
- 回传结果可用 scripts/build_vision_gold_packet.py apply 与 scripts/build_vision_silver_pilot.py apply 校验。Gold 命令接收 packet.jsonl、审核 JSONL、capability-inventory.jsonl、输出路径。Silver 命令接收 silver-pilot-v1 数据目录与审核 JSONL。两者不修改生产数据。
- 8B 与 InternVL 逐图原输出在 data/staging/vision-reevaluation/windows-job-snapshot/。旧框融合数据和核验输出在 wp3-completed/。新候选来源与哈希在 acquisition-gap-v2/assets.jsonl。
- 新任务 CookWhat-Vision-GapV2-Bronze 在同一 WSL 工作目录通过 gap-v2.sh 启动，证据为 gap-v2/dino.jsonl、gap-v2/4B.jsonl，融合输出为 gap-v2/bronze-proposals.jsonl。使用同一 GPU 锁和图片哈希续跑。

## 学生内测及人工回传

- 人工原始 JSONL、Gold 输出及校准统计位于 data/staging/vision-reevaluation/human-return/。部分 Silver 与独立人工正框校准在 silver-pilot-v1/。
- RTX 实验输入与产物位于 data/staging/vision-reevaluation/student-crop-v1/。Windows 独立训练任务为 CookWhat-Vision-CropStudent-V1。训练入口为 scripts/train_vision_crop_student.py。
- Windows 回环内测独立任务为 CookWhat-Vision-CropStudent-Demo-V1，运行 scripts/run_vision_student_demo.py。页面入口为 http://127.0.0.1:18297/，通过计划任务按需启动。用户图像在内存处理，支持确认、删除和手动补充。

## 第一代 100 类

- 目标及来源映射位于 data/vision/hybrid/vision100-targets-v1.json 和 vision100-source-profiles-v1.json。
- 续跑状态与 SHA256 位于 data/staging/vision-100/progress.json。该目录下保留逐类覆盖、旧证据链接、图像来源清单及四个采集恢复脚本。
- Windows 计划任务 CookWhat-Vision100-Teachers-Wave001 在 WSL 的 ~/CookWhatHybrid-1.3-e195801/reevaluation/vision100/run-wave-001.sh 运行。teacher-wave-001/reference.jsonl 固定输入 ID 和哈希，dino.jsonl 与 internvl.jsonl 为持久化输出。全波次齐备后可用 scripts/fuse_vision100_teacher_wave.py 生成逐框证据。Pi 侧保留当前融合快照。
- 两个全图预训练学生架构的 CPU 实测摘要与权重 revision 位于 data/staging/vision-100/architectures/。

### 来源扩展与全图学生实验

- 逐类矩阵为 data/staging/vision-100/coverage-v2.json，包含来源配置、已下载候选、已核实训练/开发框及学生结果。用 scripts/report_vision100_coverage.py 的 --profiles 参数更新。
- Commons 及 Open Images 新增任务恢复入口分别为 resume-commons-v2.sh、resume-openimages-v3.sh。教师两路原始输出、完整融合及分层抽检页面保存在同一暂存目录。
- 学生模型和预测保存在 detector-results/。Windows 独立任务 CookWhat-Vision100-Student-E0E1 和 CookWhat-Vision100-Student-Balanced 使用 WSL 的 vision100/detector-exp/run.sh 和 run-balanced.sh。last.pt 包含模型、优化器和 epoch。Pi 诊断入口为 run-pi-diagnostics.sh。
- 带作者、许可与感知哈希的可复现训练清单由 scripts/build_vision100_detector_fixture.py 构建。逆频率对照也已完成 GPU 测试并回收模型。Pi 补充诊断入口为 run-pi-balanced.sh，模型分数用 scripts/score_vision100_detector_experiment.py 汇总。
- 长尾续跑目录为 data/staging/vision-100/deficits-v1/，79 类冻结目录、逐类发现清单和下载清单可重用。resume-deficit-v1.sh 持有任务锁并共享 commons-pacing.state。新版矩阵为 coverage-v3.json。
- 第二波 GPU 独立任务 CookWhat-Vision100-Teachers-Wave002 使用 teacher-wave-002/run.sh，逐图融合快照由 scripts/fuse_vision100_deficit_teachers.py 生成。
- 84 张审核回传使用 scripts/apply_vision100_wave_review.py。脚本校验身份、哈希和明示确认框，仅输出观测层校准结果。阈值前沿位于 rejection-frontier.json。

## 300 Beta

- data/vision/hybrid/vision300-targets-v1.json 保存 300 类候选。外部训练权重、标签和独立评估能力单独记数。
- data/staging/vision-100/beta-fixture-v1/ 保存训练清单、审核台账、分级统计和独立 Windows 启动脚本。CookWhat-Vision300-Beta-Student01 写 results/job.log、last.pt、exit-code 和导出权重。
- data/staging/vision-100/beta-production/ 保存自动模型回收、Pi 纯推理与私有上传验收脚本。新来源任务入口为 resume-beta-acquisition.sh、resume-beta-grocery.sh。新教师入口为 beta-production/queue-teachers.sh 和 CookWhat-Vision300-Teachers-Wave003。融合脚本按 ID 和输入哈希核对。
- Student01 完整权重已回收，路径为 beta-production/results/dfine-beta-v1/model/model.safetensors。指标和阈值扫描为 beta-production/metrics.json 与 rejection-frontier.json。私有验收日志保留原始上传拒绝及静态副本复测。生产开关未切换。
- Beta 第三波准备、成果自动收集、背景监督续跑分别使用 beta-production/{stage-teachers,collect-teachers,verified-absence,queue-verified-absence}.sh。损坏的来源 JPEG 记录在 teacher-wave-003/rejected-decode.jsonl。正框或明确缺席均依原始标签或人工证据，未标记项仍忽略。

## 自治调度器

Pi 用户服务 cookwhat-vision-supervisor.service 已启用，用户已设置 linger。服务日志用 systemd 用户日志查询。检查点为 data/staging/vision-100/supervisor/state.json；同目录有各任务的 .heartbeat.json、.result.json、.log 和锁。退出码 2 表示等待输入或已有作业，3 表示禁止继续的门禁。Windows 仍用各批次独立计划任务和共享 GPU 锁。状态使用短 SSH 轮询，远端计算与 SSH 生命周期独立。

已校准的新训练输入放入 supervisor/training-inputs/ 的独立目录，保留图片、manifest.json 和 quality-receipt.json。质量收据使用 cookwhat-source-calibrated-partial-v1，绑定 manifest_sha256 和 audit_sha256。仅源范围吻合的 Gold/Silver 可写入收据。教师输出和待审核分层队列保留在对应批次目录，未校准结果不得转作收据。

检查运行服务使用 `systemctl --user status cookwhat-vision-supervisor`，日志使用 `journalctl --user -u cookwhat-vision-supervisor`。计划任务处于运行状态时，重启 Pi Supervisor 后仍从远端持久化记录接管。恢复单个失败任务优先保留其 .log、.result.json 及检查点，由自动退避重试。连续五次异常才转入阻塞。生产发布路径独立。
- Windows 重启审计存于 data/staging/vision-100/supervisor/reboot-audit.json。2026-12-09 起，新注册 Windows GPU 任务启用启动及用户登录触发器；Pi 仍会重连并补调度。调度器根据持久化退出结果、输入哈希和任务锁恢复，勿删除活动锁文件。
- 弱监督批次及收据由 scripts/build_vision300_weak_fixture.py 生成，清单位于 supervisor/training-inputs/weak-*/。Pi 任务覆盖见 supervisor/state.json，单批模型产物落于 supervisor/student-<清单 SHA 前缀>/。
- Open Images 弱出现证据位于 oi-presence/。分批下载由 resume-oi-presence.sh 及 supervisor 的 presence-acquisition 接管；同一批共享锁。来源清单及审计地图见 data/vision/hybrid/vision300-source-profiles-v1.json。

## 300 类特征检索诊断

- `scripts/audit_vision300_student.py` 可复核实际模型映射、训练监督和原始候选输出。`data/staging/vision-100/retrieval-v1/student-implementation-audit.json` 保存背景版审计。
- `scripts/benchmark_vision300_retrieval.py` 使用现有 SigLIP 2 ONNX、300 个标准 ID 的文本原型和经训练划分校验的图片原型。实际运行参数及回收入口见 `data/staging/vision-100/retrieval-v1/{run.sh,heldout.sh}`。该目录保存原型、逐图结果、汇总指标和进程退出状态。
- 匹配 query 修订版位于 `data/staging/vision-100/supervisor/student-62be2e7fc2eba101/`。权重 SHA256 为 `be3518b295d148d1671e340be129e6a7038f5adcf8b979c1dcd3b6bef914eb34`。同目录保留原始输出、私有上传回归和开发结果。
- 损失修复由 Pi 常驻任务 `loss-repair-cycle` 管理，比较状态及基线见 `data/staging/vision-100/supervisor/loss-repair-comparison.json`。GPU 任务名由固定清单和修复策略确定，从同目录的批准收据、heartbeat、log、result 文件核对。权重和两种整图输出位于相同 job ID 的目录。
- 旧模型定位和固定采样审计见 `data/staging/vision-100/supervisor/loss-repair-{dev-geometry-control,sampling-audit}.json`。覆盖快照为同目录 `coverage.loss-repair.json`。
- 第一轮独立诊断见 `data/staging/vision-100/supervisor/student-5e1cbdacdbdec55a/epoch-1/comparison.json`。优化器检查点 SHA256 为 `bbd3b0198af77650ba1993eee415201a46c463fc2ff7bc73ec262ed3fc34a942`，私有推理权重 SHA256 为 `a18341437c8fa61564a76b3335c18a0ddded62174b5d8e7020e77ae16b4aac59`。上位类修订保留同目录上级的 `hierarchy-audit-62be2e7fc2eba101-1c3b071670e320c6.json`，候选清单 SHA256 为 `dcb79455d36d9716ce1ef7579bc4954dc4a46cfbc44419a36277bcefb977e09b`。
- 两轮归一化对照权重 `student-5e1cbdacdbdec55a/model/model.safetensors` 的 SHA256 为 `3ba4de4ac71d9504f8780293bbe5c05fba04d53e6819ee1d7964acff3e714204`。自动选择的后续任务为 `student-9b5c23f09d2e5e50`，进度和基线对比仍由 `loss-repair-comparison.json` 维护。

## 1.3.0 MVP

- 隔离构建、发布包、逐步验收结果位于 `data/staging/vision-mvp/`。浏览器回归入口 `scripts/verify_vision_mvp_browser.mjs`。`deploy/vision_beta/install_mvp.sh` 对已验收包校验哈希、安装版本、探测服务并支持 `rollback`。
- 单独关闭视觉可执行 `sudo systemctl disable --now cookwhat-vision-mvp.service`。模型随版本目录管理。恢复上线则启用相同单元。工作目录、应用与代理的旧生产配置保留。
