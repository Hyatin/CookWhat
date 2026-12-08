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
