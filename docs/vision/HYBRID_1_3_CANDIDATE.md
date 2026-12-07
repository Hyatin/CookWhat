# CookWhat 1.3.0 私有视觉候选

生产配方和推荐服务继续运行 1.2.1。混合候选仅通过私有 Unix 套接字运行，本轮不安装生产服务或修改 Mainweb 代理。

## 已验收资产

- 冻结 SigLIP 2 FP32 编码器、线性及 MLP 头、检索向量、阈值锁定文件与历史失败日志仍可用。8 张真实历史公开厨房图在 Pi 5 上复测，中位 669ms，最慢 3,215ms。第一张图返回胡萝卜，漏掉同画面的土豆；这些数据属于真实场景诊断，未作为新模型独立测试。历史 Beta 分类指标沿用原证据，不转作检测指标。
- 100 个视觉标签全部对应当前配方库的稳定食材 ID。57 个可尝试视觉识别，17 个优先依赖文字或条码，26 个图像候选必须确认。历史 Beta `leek` 与现有标准食材语义存在歧义，候选不自动将该历史标签映射到韭葱。
- 私有 worker 复用队列、隔离、像素和上传限制、内存照片生命周期及超时。图像模型候选保持待确认。复核通过真实历史照片与合成 OCR 控制图的双照片任务、无效文件拒绝和任务身份隔离。通过实际产品记录验证了离线条码数据库查找，条码解码器使用 OpenCV，当前还没有真实包装照片的端到端识别质量数据。
- OCR 使用独立目录解出的 Tesseract 5.5 和中英荷模型，Pi 实测 OCR 控制图识别并映射至现有可口可乐 ID。商品索引包含一条经核对的公开原味可口可乐记录，和 CookWhat 配方数据库物理隔离。没有把 Nutella 强行归为通用巧克力食材。 [Open Food Facts API 许可](https://support.openfoodfacts.org/help/en-gb/12-api-data-reuse/94-are-there-conditions-to-use-the-api)

## 数据盘点与许可

实际复制、校验和分组了 305 张有来源证明的图片。18 张沿用原先人工审核框，14 张训练、4 张开发。279 张为 Grocery Store Dataset 作者店内实拍，保留其原训练分集与粗类标签，未导出成目标框。8 张为有署名和许可的历史厨房诊断图。232 张商店原非训练图片和 61 张来源或语义仍需核查的图片未纳入。复用原始来源 ID、商品种类代理分组、近重复与 SHA 检查，并隔离商店、检测和历史诊断资产。Grocery 发布用法需继续区分作者照片与第三方标准商品图。Freiburg 当前研究用途可查，商业使用需另获许可，因此未纳入拟发布模型。 [Grocery Store Dataset 和许可](https://github.com/marcusklasson/GroceryStoreDataset) · [Freiburg 条款与数据来源](https://galilai-group.github.io/stable-datasets/datasets/freiburg_groceries/)

## 检测实验状态

RF-DETR Nano 与 EfficientDet-Lite0 共用的实框已分别导出 COCO 和 Pascal VOC。训练工具要求 CUDA 和审核门禁，评估工具要求同一个真实独立厨房测试集，并比较 COCO AP、AP50、AR100 和 Pi 延迟。两个训练入口均被当前门禁拦截。现有框标数量不足，独立厨房多食材集缺失，目标 Windows WSL 的无交互 SSH 连接也超时。尚无新的训练产物、检测器比较成绩或胜出模型。候选已经具备注入检测框的融合接口，当前 worker 使用全图 Beta 作为暂时回退。 [RF-DETR Nano 许可](https://roboflow.com/model-licenses/rf-detr) · [EfficientDet-Lite0 训练与导出](https://developers.google.com/edge/litert/libraries/modify/object_detection)

持久化证据、私有候选状态及恢复入口见 `data/staging/hybrid-vision/progress.json`。训练前需将有合法使用范围、独立场景及完整框标的真实厨房图片补入数据集，通过既有视觉硬门禁并获得训练确认。照片仍默认只用于本次识别，反馈训练仍需独立授权。
