# 归档边界

- 生产 worker 在独立的 1.3.9-752085c-4ee7d2b680bc 发布目录。权重、原始图像、用户反馈和实验缓存不进入 Web 发布或 Git。
- [依赖风险表](worker-143.csv)与[对照实验](EXPERIMENTS.md)是本轮新增记录。预处理工具只读本地代码，测试图片为合成数据。
- fixed_detector_v2/cli.py 和 scripts/cookwhat_yolox_nano.py 为历史工具，修正变量与导入，未启动采集或训练。原版由 53c3b33 保留。旧实验、基准、说明文档及其来源保持原位，既有私有封存清单继续有效。

RC2 真实对照工具为 scripts/worker_rc2.py。只使用本地获准验收图片及部署模型，特征哈希和确切输出留在私有证据目录。

RC3 的 Wheel 锁、Worker 暂存工具、像素与模型对照、联合验收和回滚脚本位于 deploy/vision-rc3。模型使用原路径的只读资源。
