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
