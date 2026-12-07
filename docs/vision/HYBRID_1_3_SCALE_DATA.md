# CookWhat 1.3.0 视觉数据扩建

基线为 `a4fea774f88b46ef46ab4ce21a7011f371f3f8ed`。私有视觉队列和生产推荐服务继续沿用已验收版本。本轮操作集中在数据、离线辅助工具和评估入口。

## 官方框标数据

复用已存在的官方框标 CSV，以及 V7 页面列出的官方图片元数据和 CVDF 指定图像下载方法。按类别选择图片，未下载通用图片库。原始图片 ID、URL、署名、逐图许可、取用文件指纹、目标框标注者、框坐标及遮挡等字段均写入清单。FiftyOne 适合后续可视审核，本机批量取图直接复用了已在磁盘上的官方标注，避免重新安装并复制标注数据库。 [Open Images V7 下载说明](https://storage.googleapis.com/openimages/web/download_v7.html)

- Open Images 落盘 8,907 张。复核中剔除与旧锁定开发集相同来源的 45 张，6 张明确不合格的样例，354 张没有可直接映射的框，得到 8,502 张、30,200 个框的复核包。直接映射指类别身份一致。抽查发现包装图案、插图、成菜和观赏物，原始类别不能充当生鲜状态真值。各类别仍需做原料状态和漏框审核。
- LVIS v1.0 从 COCO 逐图许可筛出并落盘 2,016 张可供复审的图片。与 Open Images 对照，51 张按相同图片字节或相同 Flickr 原图标识隔离，110 张找到了可关联的作者证据且需进一步复审，1,855 张仍缺作者核验。LVIS 资产留在独立隔离目录。 [LVIS 官网](https://www.lvisdataset.org/) · [LVIS/COCO 图片关系及官方下载](https://www.tensorflow.org/tfmodels/vision/instance_segmentation)
- 活体猪、牛、鸡未映射到生鲜肉。虾、鱿鱼和食用蛋原类仅作为状态复审。公开 FoodIngredients Roboflow 条目虽标有 CC BY 4.0，尚缺逐图上游权利链，未导入。FoodInsSeg 官方许可为 CC BY-NC-SA 4.0，未混入拟发布训练资产。 [FoodIngredients 数据集条目](https://universe.roboflow.com/foodingredients-fdndf/food-ingredients-dataset-pfmxu) · [FoodInsSeg 官方仓库](https://github.com/jamesjg/FoodInsSeg)

## 辅助标注与商品数据

DINO 定位、SAM 2.1 Tiny 分割和 SigLIP 2 裁剪核验实际在 Pi 5 离线运行。去重版在一张历史双食材图产出 9 个待审候选，2 个进入高优先级复查，耗时约 43.4 秒。结果包含模型 SHA、原框、RLE 掩码和分类器候选，统一标记模型伪标签，训练前须人工核对，禁止进入独立测试。批量伪标应由 Windows GPU 执行。 [Grounded SAM 2](https://github.com/IDEA-Research/Grounded-SAM-2)

商品索引从固定的 Open Food Facts 官方 Parquet 批量导入。SQLite 与 CookWhat 配方库分离，记录来源版本、ODbL 许可、GTIN、多语言名称、国家、原分类、标签声明和申明证据状态。类别规则只产生食材候选，系统没有依据类别推断出成分或过敏原安全。 [官方批量数据](https://huggingface.co/datasets/openfoodfacts/product-database/blob/ba61909e998281bb14ce6f51e32329ba43cbe103/food.parquet) · [ODbL 条款](https://opendatacommons.org/licenses/odbl/1-0/)

## 独立评估和 Windows 交接

独立厨房评估目标仍为 300 张。候选入库工具验证原图、权利证明、场景分组、真实拍摄、人工框及多类覆盖。Commons 批量查询遇到 HTTP 429，已下载的一张候选仍未核实。当前锁定测试集为 0 张，旧训练、商店图库、历史诊断和模型伪标签都未充当测试真值。评估支持固定阈值下按类 Precision、Recall、F1、逐框 IoU、全目标命中及负样本误报。

Pi 到候选 Windows 节点 `100.117.53.26:22` 仍超时。Windows 已安装 OpenSSH Server 时，可在管理员 PowerShell 确认并启动现有服务。

```powershell
Get-Service sshd
Start-Service sshd
Get-NetTCPConnection -LocalPort 22 -State Listen
tailscale ip -4
wsl -d Ubuntu-24.04 -- nvidia-smi
```

随后在 Pi 用实际 Windows 登录名和上一步输出的 Tailscale 地址核验。命令仅使用本机现有身份，不需要把凭据发进对话。

```bash
ssh -o BatchMode=yes -o ConnectTimeout=5 WINDOWS_USER@WINDOWS_TAILSCALE_IP 'wsl.exe -d Ubuntu-24.04 -- nvidia-smi'
```

交接包内 `handoff/scripts/run_hybrid_detector_comparison_wsl.sh` 复用两个独立 CUDA Python 环境。入口读取同一已审数据目录，使用相同的 epoch 和 batch size，并分别导出 RF-DETR Nano 与 EfficientDet-Lite0。当前交接包的 `training-gate.json` 明确为阻塞。只有真实厨房独立集、训练审核和授权通过后才启动训练。当前没有可比较的训练产物或定位结果。

## 完成的批量导入复核

官方导出实际扫描 4,214,552 条记录，落盘 676,933 个有效去重 GTIN。法国 358,274、德国 92,320、荷兰 15,764，同一商品可能计入多个市场。26,907 条类别候选仍待人工确认，17 条已结合明确商品名称与类别复核通过，27 条存在冲突类别，649,982 条未映射。464,919 条缺少过敏原声明证据，保留未知。商品身份复核没有修改过敏原证据。OLTP 查询入口为独立索引 `data/staging/hybrid-scale/off/products.sqlite`。

最终辅助标注管线在三张真实照片生成 19 个待审候选，9 个高优先级，原始图片及测试集均未被重新标注。数据复核包为 `data/staging/hybrid-scale/CookWhat-1.3-detection-review.tar`。它包含 8,502 张可复核图像、COCO 原框和逐图出处。只提供复核包的 LVIS 元数据，不将作者缺失的图片放入训练候选目录。
