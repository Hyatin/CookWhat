# 预处理兼容性 · 2026-12-26

在同一 Pi 上分别导入生产 jobs.prepare_photo 与相同代码加隔离 Pillow 13.0.0、certifi 2026.11.20。只用 12.3.0 一次性生成的合成图。JPEG、PNG、WebP 各用 85×67、1711×1133 和方向 1、6、8，覆盖缩略及方向变换。两边报告 JPEG 6.2、WebP 1.6.0。18/18 的输出尺寸、模式、像素 SHA-256 相同。输出清单摘要 2d4242f7869d30425039b44b8a2fd2927395d54ab343dadebffddf5c22504b03。

从受控工作目录执行 scripts/check_preprocessing_143.py，PYTHONPATH 优先指向同一 worker 源码和选定依赖，首次传入空目录及 --generate，再使用相同目录去掉该参数。对比标准输出。测试没有加载模型，结果不构成 237 类端到端验收。
