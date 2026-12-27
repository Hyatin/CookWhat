# 1.4.3 · Worker 依赖风险

2026-12-26。以线上 1.3.9 工作目录、runtime 叠加路径及共享 venv 的 27 个包为准。pip-audit 对固定版本只查公告，用 OSV 的 GitHub severity 和 GHSA 主键合并 PYSEC、CVE 别名。[清单](worker-143.csv)逐项列出修复版本和链接。50 个独立公告不等于 50 个可远程利用问题。分析限防御性代码路径审查，未发送异常上传。未扫描系统库或证实线上受到攻击。

| 组件 | 公告等级 | 当前暴露与处置 |
|---|---|---|
| Pillow 12.3.0 | 严重 5、高 24、中 14 | 上传实际调用 Image.open、exif_transpose、RGB、thumbnail。下列资源消耗风险阻断发布 |
| certifi 2026.7.22 | 严重 1 | [信任链公告](https://github.com/advisories/GHSA-6q48-6c7w-9gw2)影响依赖该 CA 包的出站 TLS。当前推理使用本地模型及 Unix socket，未见请求路径出站 TLS。独立环境验证 2026.11.20，修复下限 2026.10.18 |
| pip 25.1.1 | 中 5、低 1 | 安装阶段风险，上传路径不执行安装。独立构建环境使用 26.2 或更新的已复核版本，锁定离线 wheel 和散列 |
| NumPy 2.5.2、ONNX Runtime 1.26.0 等 | 本轮未报 | 保持不动。pyproject 中的研究可选依赖不能作为线上 worker 锁文件 |

**优先修复**　上传允许 JPEG、PNG、WebP。PNG 解析和 EXIF 方向纠正实际可达。[CVE-2026-96643](https://github.com/advisories/GHSA-g4qv-2jxx-769h) 为高危 CPU 消耗，[CVE-2026-128066](https://github.com/advisories/GHSA-wqgw-9xfh-qf2g) 涉及元数据内存消耗，[APNG 公告](https://github.com/advisories/GHSA-5xm2-6676-qcp9) 涉及图像打开期间资源分配。后两项保守按潜在暴露处理。单图 8 MiB、批次 16 MiB、2500 万像素及 systemd 1500M 内存和 200% CPU 限制能控制部分影响，不能保证解析前即生效。缺少修补时优先通过现有独立开关暂停上传并保留手动录入，须经所有者同意。

**条件受限**　严重项包括 [JPEG 缩放解码](https://github.com/advisories/GHSA-8g5g-8vmr-9782)、[多帧加载](https://github.com/advisories/GHSA-v9pv-5gc8-w2m6)、FlashPix、EPS、TIFF 写入。当前先完整转 RGB，再缩略，不显式调用 JPEG draft 或切到后续帧，其他三种格式未作为输入或输出。没有据此认定远程代码执行。Pillow 13.0.0 仍报 [ImageMath](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9)，当前链路未用该 API。不要仅凭升级后总数下降放行。

**决策**　不原地升级共享 venv。候选 Worker 应保留原 encoder、头、阈值、裁剪、类别顺序、NumPy 和 ONNX Runtime，在独立目录只替换复核过的依赖。先跑 [预处理对照](EXPERIMENTS.md)，再由授权环境用固定验证样本比较预处理、输出 ID、候选顺序、阈值跨越、时延和峰值内存。要求 52+185 映射不变且无未经解释的输出漂移。单独验证上传拒绝、超时、取消、手动降级及恢复原 worker。未经上述验证，Web RC 不携带 Worker 升级。

## RC2 决策

重新请求 OSV 的 50 条公告，全部未撤回，已安装版本均在受影响版本列表，等级一致。Pillow 公告 CVE-2026-96643、CVE-2026-128066、CVE-2026-112399 的修复版本均为 13.0.0，certifi 修复版本为 2026.10.18。隔离验证的 13.0.0 已出现模型候选跨阈值差异。相关证据见 [真实推理结果](EXPERIMENTS.md)。在同一模型输入受控的修补方案或批准暂停视觉上传前，继续阻断 Worker 升级与最终上线。

RC3 采用旧版横向优先的显式编码缩放，保留 Pillow 13 的解码修复。采用独立 Worker 环境，生产验收依据见 [RC3 维护报告](RC3.md)。
