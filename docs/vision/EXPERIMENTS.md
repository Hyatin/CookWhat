# CookWhat Vision 实验记录

## CWV-DIAG-2026-12-08

统一数据见 data/staging/vision-reevaluation/roster.jsonl。31 张有来源记录和固定哈希的公开照片，18 张多食材、3 张负例和 26 个真值实体。图像按 EXIF 方向转 RGB，长边上限 768 像素，各模型使用原生处理器。严格指标按标准 ID 匹配，额外保留宽泛真值与合法下位实体的二级评分。旧 Beta 证据重合 15 张。精确哈希与来源 URL 检查未发现与 Open Images 复核语料重合。独立人工签核待完成。

| 模型与设备 | Precision | Recall | F1 | 多食材完整命中 | P50 / P95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Qwen3-VL-2B BF16，RTX 3070 Ti | 43.9% | 59.0% | 50.3% | 1/18 | 22.51 / 31.17 秒 |
| Qwen3-VL-4B NF4，RTX 3070 Ti | 47.1% | 65.6% | 54.8% | 1/18 | 19.93 / 28.90 秒 |
| SigLIP 2 Beta，Windows CPU | 87.5% | 34.4% | 49.4% | 1/18 | 1.16 / 1.41 秒 |
| SigLIP 2 Beta，RTX 3070 Ti | 87.5% | 34.4% | 49.4% | 1/18 | 0.16 / 0.35 秒 |
| SigLIP 2 Beta，Pi 5 | 87.5% | 34.4% | 49.4% | 1/18 | 3.38 / 3.61 秒 |
| Grounding DINO Tiny FP32，RTX 3070 Ti | 16.7% | 41.0% | 23.7% | 0/18 | 0.54 / 0.93 秒 |
| Grounding DINO Tiny FP32，Pi 5 | 16.7% | 41.0% | 23.7% | 0/18 | 28.27 / 31.87 秒 |
| SmolVLM2-256M Q4，Pi 5 | 无结构化预测 | 0% | 0% | 0/18 | 17.53 / 18.03 秒 |

- Qwen3-VL-2B 固定 revision 89644892e4d85e24eaac8bacfd4f463576704203，命中 19/26 类，PyTorch 峰值显存预留 4,316 MiB，进程峰值 RSS 5,027 MiB。4B 固定 revision ebb281ec70b05090aa6165b016eac8ec08e71b17，NF4 已跑完同集，命中 18/26 类，PyTorch 峰值显存预留 3,344 MiB，进程峰值 RSS 5,733 MiB。两个容量的精度设置不同，八图量化对照独立运行。
- DINO 固定 revision a2bb814dd30d776dcf7e30523b00659f4f141c71，FP32 权重 SHA256 1a2412ef99bd74bcd3c2a246fa1e48581f8889a1300c9051974741314fc042f3。两种设备 31 张标准 ID 输出集合逐图一致，Pi RSS 峰值 2,645 MiB，RTX 的 PyTorch 峰值显存预留 2,516 MiB。
- 同权重 SigLIP Beta 在 Pi CPU、Windows CPU 及 RTX CUDA 上的 31 张输出逐图一致。Beta 词表覆盖真值的 33/61 项。与 2B 候选取交集得到精确率 92.9%、召回 21.3%。取并集得到精确率 47.8%、召回 72.1%。与 4B 取交集得到精确率 94.4%、召回 27.9%，取并集得到精确率 48.4%、召回 72.1%。这几组数据仅用于衡量审核取舍。
- 包装实测使用 Pi 本地 Tesseract 5.5.0 和条码模块。单张牛奶包装正面及两种裁剪均没有可确认的 OCR、GTIN 证据。
- Qwen 推理、打分及融合脚本分别是 scripts/benchmark_ingredient_lists.py、scripts/score_ingredient_list_benchmark.py 和 scripts/compare_ingredient_list_fusion.py。逐图识别结果、规范化映射错误、格式失败、机器配置和耗时在暂存产物中。

补充场景用同一提示分析三张独立于主诊断的照片。2B 和 4B 都输出了包装牛奶。2B 对鲑鱼照片同时输出了 grill 和 charcoal。4B 对豆腐状的不确定样本输出 cheese，未拒识。该样本的具体豆制品成分未签核，因此仅记录不确定性行为。主诊断与补充集的逐图输出分别位于暂存目录的 windows 和 windows-extra。

## CWV-WP3-2026-12-08

按场景/状态、漏框、裁剪分类冲突、几何异常、白菜子类和无模型标记六个分层，各抽取三个不同来源组的样本。18 张沿用原始框 ID、DINO 提议、SAM 质量和 SigLIP 裁剪证据。Qwen 4B NF4 仅补充语义，输出 Bronze 合并结果。历史 61 张标注用于解释风险信号，禁止把此非随机样本外推成错误率。Chromium 已验证页面渲染、结构化补框、持久保存和 JSONL 导出。

## CWV-PRECISION-2026-12-08

在预先固定的相同 8 张照片上，2B BF16、2B NF4 与 4B NF4 的严格 F1 分别为 56.0%、43.9% 和 55.0%，P50 分别为 19.78、19.28 和 19.69 秒。PyTorch 峰值显存预留分别为 4,316、2,276 和 3,344 MiB。该小样本提示 2B 量化节省显存但有识别退化，不能用其通替高精度教师。2B NF4 任务退出码 0。8B 固定 revision 0c351dd01ed87e9c1b53cbc748cba10e6187ff3b 已下载，启动前实测空闲显存 6,452 MiB。8B 同图结果仍待收取。
