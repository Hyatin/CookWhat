# 归档边界

- 生产 worker 在独立的 1.3.9-752085c-4ee7d2b680bc 发布目录。权重、原始图像、用户反馈和实验缓存不进入 Web 发布或 Git。
- [依赖风险表](worker-143.csv)与[对照实验](EXPERIMENTS.md)是本轮新增记录。预处理工具只读本地代码，测试图片为合成数据。
- fixed_detector_v2/cli.py 和 scripts/cookwhat_yolox_nano.py 为历史工具，修正变量与导入，未启动采集或训练。原版由 53c3b33 保留。旧实验、基准、说明文档及其来源保持原位，既有私有封存清单继续有效。
