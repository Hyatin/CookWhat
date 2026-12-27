# Vision · 1.4.3 Web 候选关联状态

2026-12-26 只读核对。1.3.9 worker 活动，研发监督 inactive。运行状态模型 siglip2-presence-bulk-v10，标准 52、实验 185。没有训练、重算缓存、替换模型、启动研究任务或更改生产依赖。Windows 仍沿用封存记录，未联网复核。

[安全分析与决策](DECISIONS.md) · [隔离实验](EXPERIMENTS.md) · [产物](ARTIFACTS.md)

2026-12-27 RC2 实测部署的 237 类模型，发现 Pillow 升级引起图像缩放与候选输出差异。发布保留 Worker 安全门禁。

RC3 已定位 Pillow 的纵向优先优化并固定编码缩放顺序。独立环境验证通过，真实账号验收待完成，证据见 [RC3 维护报告](RC3.md)。
