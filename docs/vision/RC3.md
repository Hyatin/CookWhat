# Vision Worker 安全维护 · 1.4.3 RC3

## 依赖和路径

Worker 独立版本锁定 Pillow 13.0.0、certifi 2026.11.20 和 pip 26.3.1。NumPy 与 ONNX Runtime 保持原版。补齐独立环境所需 flatbuffers、packaging 和 protobuf。锁文件含 aarch64 CPython 3.13 对应 wheel 的 SHA-256。离线安装及 pip check 通过。原生产运行环境继续由 systemd 启动。

50 项独立公告及等级以 [公告表](worker-143.csv) 为基线。Pillow 图片上传链路使用 JPEG、PNG 和 WebP、EXIF 方向纠正、RGB 转换、LANCZOS 缩略、BICUBIC 编码输入。公开 PNG/EXIF 风险在 13.0.0 修复，证书信任包风险在 2026.10.18 起修复，pip 风险影响安装而非图片请求。CVE-2026-137940 涉及 ImageMath 对整数图像执行除法或取模，Worker 当前处理路径没有 ImageMath 调用。系统库和未审计的操作系统依赖不在 PyPI 公告扫描范围内。 [PNG EXIF](https://github.com/advisories/GHSA-g4qv-2jxx-769h) · [EXIF 内存](https://github.com/advisories/GHSA-wqgw-9xfh-qf2g) · [APNG](https://github.com/advisories/GHSA-5xm2-6676-qcp9) · [certifi](https://github.com/advisories/GHSA-6q48-6c7w-9gw2) · [剩余 ImageMath 公告](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9)

## 像素差异归因

同一个冰箱样例中，原解码、缩略、RGB 和裁剪保持一致。Pillow 13 的 C 实现新增重采样次序优化。当纵向缩小量为正，且大于横向缩小量的两倍时，先纵向再横向。8 位 RGB 的中间像素会量化和截断，故顺序改变影响输出。固定编码为横向 BICUBIC 后纵向 BICUBIC，核函数、224×224、归一化和色彩转换保持部署配置。修补后，63 张冻结图片和 2 张冰箱图片共 1495 组 224×224 视图均逐字节一致。63 张冻结照片共标注了 10 个食材类别，其中 9 类属于评估时启用的 237 类。下表的精确率和召回率按启用范围内的标签计算。 [Pillow 12.3.0 Resample.c](https://github.com/python-pillow/Pillow/blob/12.3.0/src/libImaging/Resample.c) · [Pillow 13.0.0 Resample.c](https://github.com/python-pillow/Pillow/blob/13.0.0/src/libImaging/Resample.c)

## 运维验收

独立进程中首次 Web 联合检查揭示 FastAPI 原生日志调用和旧 OpenTelemetry API 不兼容。生产 unit 已提供兼容的 logger provider 配置。候选 Worker 显式关闭原生遥测，与 CookWhat Web 的本地运行方式一致。旧版回滚验收保留生产 logger provider。

沿用 RC2 的真实账号流程，在批准的独立同源入口使用受控账号核对登录、设置、收藏及退出，再上传已授权测试图片，确认结果需用户手动确认。基线和候选的 SQLite 及实际生产备份恢复由项目所有者确认通过。Worker 回滚脚本只撤下 RC3 专用覆盖，恢复原 Worker 工作目录并从 Web 核实 52+185 状态。

## 真实配对结果

旧 12.3.0 与固定缩放的 13.0.0 两轮顺序运行，各载入 237 类同一模型配置，并逐张校验输入 SHA-256。候选的配对推理在独立依赖叠加环境运行。另用完整 wheel 锁独立 venv 通过真实联合流程和冰箱复测。冰箱 JPG 重新输出与旧版完全相同，包含牛奶。50 个 GHSA 全部经 OSV 再核对，受影响版本、严重度及修复边界与既有记录一致。

| 冻结集指标 | 旧版 | RC3 |
|---|---:|---:|
| 样本 | 63 | 63 |
| 启用类内有标签的类别 | 9 | 9 |
| 按冻结标签计算的微平均精确率 | 14.74% | 14.74% |
| 微平均召回率 | 82.14% | 82.14% |
| 完全命中标签集 | 4/63 | 4/63 |
| 在空目标样本有候选 | 13/16 | 13/16 |
| P50 / P95 | 15.699 / 17.459 s | 15.525 / 16.030 s |
| 进程峰值 RSS | 929488 KiB | 947952 KiB |

候选 ID、顺序、层级、替代项和结果状态 63/63 一致。旧冻结清单只列有限食材，未标注候选按统计口径计入 266 项标签外预测。因此精确率用于同清单兼容性比较，不能作为全部 237 类总体准确率。空目标指过滤到 237 类后为空，不能等同于纯非食物样本。峰值增加约 18 MiB，低于线上 1500M 限额。

联合验收使用真实 237 类 Worker 和 RC2 Web，通过 Unix socket 验证状态、上传、鸡蛋候选、菜谱推荐。候选验收和隔离切回旧版后复验分别为 18.99 s、18.58 s。冒烟用 35 秒请求处理上限，实测均小于现网 22 秒。未在 systemd 上执行实际切换。发布仍待真实账号和所有者批准。
