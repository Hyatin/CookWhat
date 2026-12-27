# Vision Worker 安全维护 · 1.4.3 RC3

## 依赖和路径

Worker 独立版本锁定 Pillow 13.0.0、certifi 2026.11.20 和 pip 26.3.1。NumPy 与 ONNX Runtime 保持原版。补齐独立环境所需 flatbuffers、packaging 和 protobuf。锁文件含 aarch64 CPython 3.13 对应 wheel 的 SHA-256。离线安装及 pip check 通过。原生产运行环境继续由 systemd 启动。

50 项独立公告及等级以 [公告表](worker-143.csv) 为基线。Pillow 图片上传链路使用 JPEG、PNG 和 WebP、EXIF 方向纠正、RGB 转换、LANCZOS 缩略、BICUBIC 编码输入。公开 PNG/EXIF 风险在 13.0.0 修复，证书信任包风险在 2026.10.18 起修复，pip 风险影响安装而非图片请求。CVE-2026-137940 涉及 ImageMath 对整数图像执行除法或取模，Worker 当前处理路径没有 ImageMath 调用。系统库和未审计的操作系统依赖不在 PyPI 公告扫描范围内。 [PNG EXIF](https://github.com/advisories/GHSA-g4qv-2jxx-769h) · [EXIF 内存](https://github.com/advisories/GHSA-wqgw-9xfh-qf2g) · [APNG](https://github.com/advisories/GHSA-5xm2-6676-qcp9) · [certifi](https://github.com/advisories/GHSA-6q48-6c7w-9gw2) · [剩余 ImageMath 公告](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9)

## 像素差异归因

同一个冰箱样例中，原解码、缩略、RGB 和裁剪保持一致。Pillow 13 的 C 实现新增重采样次序优化。当纵向缩小量为正，且大于横向缩小量的两倍时，先纵向再横向。8 位 RGB 的中间像素会量化和截断，故顺序改变影响输出。固定编码为横向 BICUBIC 后纵向 BICUBIC，核函数、224×224、归一化和色彩转换保持部署配置。修补后，63 张冻结图片和 2 张冰箱图片共 1495 组 224×224 视图均逐字节一致。63 张冻结样本只有 10 个有标注的食材类别，评估时仍启用全部 237 类。 [Pillow 12.3.0 Resample.c](https://github.com/python-pillow/Pillow/blob/12.3.0/src/libImaging/Resample.c) · [Pillow 13.0.0 Resample.c](https://github.com/python-pillow/Pillow/blob/13.0.0/src/libImaging/Resample.c)

## 运维验收

独立进程中首次 Web 联合检查揭示 FastAPI 原生日志调用和旧 OpenTelemetry API 不兼容。生产 unit 已提供兼容的 logger provider 配置。候选 Worker 显式关闭原生遥测，与 CookWhat Web 的本地运行方式一致。旧版回滚验收保留生产 logger provider。

沿用 RC2 的真实账号流程，在批准的独立同源入口使用受控账号核对登录、设置、收藏及退出，再上传已授权测试图片，确认结果需用户手动确认。基线和候选的 SQLite 及实际生产备份恢复由项目所有者确认通过。Worker 回滚脚本只撤下 RC3 专用覆盖，恢复原 Worker 工作目录并从 Web 核实 52+185 状态。
