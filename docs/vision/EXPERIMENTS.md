# CookWhat Vision 实验记录

## CWV-DIAG-2026-12-08

统一数据见 data/staging/vision-reevaluation/roster.jsonl。31 张有来源记录和固定哈希的公开照片，18 张多食材、3 张负例和 26 个真值实体。图像按 EXIF 方向转 RGB，长边上限 768 像素，各模型使用原生处理器。严格指标按标准 ID 匹配，额外保留宽泛真值与合法下位实体的二级评分。旧 Beta 证据重合 15 张。精确哈希与来源 URL 检查未发现与 Open Images 复核语料重合。独立人工签核待完成。

| 模型与设备 | Precision | Recall | F1 | 多食材完整命中 | P50 / P95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Qwen3-VL-2B BF16，RTX 3070 Ti | 43.9% | 59.0% | 50.3% | 1/18 | 22.51 / 31.17 秒 |
| SigLIP 2 Beta，Windows CPU | 87.5% | 34.4% | 49.4% | 1/18 | 1.16 / 1.41 秒 |
| SigLIP 2 Beta，Pi 5 | 87.5% | 34.4% | 49.4% | 1/18 | 3.38 / 3.61 秒 |
| Grounding DINO Tiny FP32，RTX 3070 Ti | 16.7% | 41.0% | 23.7% | 0/18 | 0.54 / 0.93 秒 |
| SmolVLM2-256M Q4，Pi 5 | 无结构化预测 | 0% | 0% | 0/18 | 17.53 / 18.03 秒 |

- Qwen3-VL-2B 固定 revision 89644892e4d85e24eaac8bacfd4f463576704203，命中 19/26 类，PyTorch 峰值显存预留 4,316 MiB，进程峰值 RSS 5,027 MiB。4B 固定 revision ebb281ec70b05090aa6165b016eac8ec08e71b17，NF4 同集运行中。
- DINO 固定 revision a2bb814dd30d776dcf7e30523b00659f4f141c71，FP32 权重 SHA256 1a2412ef99bd74bcd3c2a246fa1e48581f8889a1300c9051974741314fc042f3。Pi 同权重完整对照运行中。首批相同 6 张的 F1 均为 0.273，P50 为 Pi 28.25 秒、RTX 0.58 秒。小样本用于硬件诊断。
- 两台设备的 SigLIP Beta 输出逐图一致。Beta 词表覆盖真值的 33/61 项。与 2B 候选取交集得到精确率 92.9%、召回 21.3%。取并集得到精确率 47.8%、召回 72.1%。这两组数据仅用于衡量审核取舍。
- 包装实测使用 Pi 本地 Tesseract 5.5.0 和条码模块。单张牛奶包装正面及两种裁剪均没有可确认的 OCR、GTIN 证据。
- Qwen 推理、打分及融合脚本分别是 scripts/benchmark_ingredient_lists.py、scripts/score_ingredient_list_benchmark.py 和 scripts/compare_ingredient_list_fusion.py。逐图识别结果、规范化映射错误、格式失败、机器配置和耗时在暂存产物中。
