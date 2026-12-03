# YOLO-World v2-S · 实验导出交接

首选为官方 YOLO-World v2-S 640。代码固定到 `4f70adbaacf5685bd9ec5bea85f1f91057f6fc0b`，上游为 GPL-3.0。作者权重仓库修订 `4340b03f4f59f46279a6581bbb818e0f77765d4d` 标记 GPL-3.0。所选 checkpoint 为 305,052,941 字节，官方 LFS SHA-256 `55b943ea2643f716f012243a66e49f7f0b12c216a01230ccc9c99e4e128da1a6`。本地实验许可已核对，公开产品采用需单独决定许可条件。[官方代码](https://github.com/AILab-CVC/YOLO-World) · [权重固定版本](https://huggingface.co/wondervictor/YOLO-World/blob/4340b03f4f59f46279a6581bbb818e0f77765d4d/yolo_world_v2_s_obj365v1_goldg_pretrain-55b943ea.pth)

备用 YOLOE-26n 保留为候选。官方提供文本提示固化导出，模型采用 AGPL-3.0/Enterprise 条件。没有安装或评估该备用模型。[YOLOE 官方模型说明](https://docs.ultralytics.com/models/yoloe) · [Ultralytics 许可说明](https://docs.ultralytics.com/models/yolo26)

## GPU 工作站

在 PowerShell 进入本机 WSL 后运行下列命令。准备可访问本次源码的 checkout 或把脚本和 prompts-v1.json 复制到同样的相对位置。需要 WSL 的 NVIDIA 驱动支持及独立 Conda。

```powershell
wsl -d Ubuntu-24.04
```

```bash
nvidia-smi
conda create -n cookwhat-world-export python=3.8 -y
conda activate cookwhat-world-export
git clone --recursive https://github.com/AILab-CVC/YOLO-World.git ~/YOLO-World-export
cd ~/YOLO-World-export
git checkout 4f70adbaacf5685bd9ec5bea85f1f91057f6fc0b
git submodule update --init --recursive
python -m pip install 'numpy==1.23.5' 'opencv-python==4.10.0.84' 'torch==1.11.0+cu113' 'torchvision==0.12.0+cu113' --extra-index-url https://download.pytorch.org/whl/cu113
python -m pip install mmcv==2.0.0 -f https://download.openmmlab.com/mmcv/dist/cu113/torch1.11/index.html
python -m pip install 'mmdet==3.0.0' 'mmyolo==0.6.0' 'transformers==4.39.3' 'onnx==1.16.2'
python -m pip install --no-deps -e .
python -c 'import torch, mmcv, mmdet, mmyolo; assert torch.cuda.is_available(); print(torch.cuda.get_device_name())'
bash ~/CookWhat/scripts/export_yolo_world_v2s.sh ~/CookWhat ~/cookwhat-world-artifacts
```

这套命令以官方 Torch/CUDA/MMCV 组合为起点，WSL 尚未执行验证。若依赖解析或导出出错，保留原始错误与 pip freeze，先在独立环境诊断。官方 exporter 使用文本塔缓存准备并重参数化词汇，固定 640×640 FP32，ONNX opset 11，带 NMS。只把导出的 ONNX、同名 JSON 和 export-env.txt 回传 Pi 的 gitignored `models/yolo-world/`。不得改变有序提示词后复用旧导出。[官方安装说明](https://github.com/AILab-CVC/YOLO-World/blob/4f70adbaacf5685bd9ec5bea85f1f91057f6fc0b/docs/installation.md) · [官方 ONNX 导出](https://github.com/AILab-CVC/YOLO-World/blob/4f70adbaacf5685bd9ec5bea85f1f91057f6fc0b/deploy/export_onnx.py)

## Pi 验证

现有 Web .venv 不安装 ONNX。为模型建立单独的运行环境，使用其本机 aarch64 ONNX Runtime 1.23.2 与既有 Web 依赖。下面的 PYTHONPATH 仅供 Pi 同一 Python ABI 的本地联调。

```bash
cd /home/hyatin/CookWhat
python3 -m venv --system-site-packages /tmp/cw-world-runtime
/tmp/cw-world-runtime/bin/python -m pip install --only-binary=:all: onnxruntime==1.23.2
export PYTHONPATH="$PWD:$PWD/.venv/lib/python3.13/site-packages"
artifact="$PWD/models/yolo-world/yolo_world_v2_s_obj365v1_goldg_pretrain-55b943ea.onnx"
/tmp/cw-world-runtime/bin/python scripts/evaluate_open_vocab.py --onnx "$artifact" --split calibration --output /tmp/world-calibration.json
/tmp/cw-world-runtime/bin/python scripts/evaluate_open_vocab.py --onnx "$artifact" --split frozen --output /tmp/world-frozen.json
COOKWHAT_VISION=yolo-world COOKWHAT_YOLO_WORLD_ONNX="$artifact" \
  /tmp/cw-world-runtime/bin/python -m uvicorn backend.app.web.app:app --host 127.0.0.1 --port 8088
```

冻结对比使用现有 10 类英文提示词，默认候选阈值为导出时 0.25，OWL-ViT 预先固定为 0.35。先检查校准输出及定位框，然后用固定配置读取最终结果。只允许在 calibration 调阈值。真实 ONNX 和 Web 上传 smoke 通过后，再评估是否扩大词汇。公开模式继续关闭实验 Vision。
