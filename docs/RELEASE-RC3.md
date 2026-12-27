# CookWhat 1.4.3 RC3 发布清单

Web 和菜谱使用 RC2 交付；RC3 新增独立 Worker 的安全依赖锁、兼容预处理和部署工具。 [RC2 交付](RELEASE-RC2.md) · [Worker 安全验收](vision/RC3.md)

- [x] 生产双库核验、实际生产备份恢复，由项目所有者确认。
- [x] 50 项公告按已安装版本和修复版本复核。升级依赖，无当前扫描发现的高危或严重项。
- [x] 候选独立安装，锁文件校验和 pip check。冻结输入及模型文件保持原有内容。
- [x] 65 张照片与 1495 个编码视图像素回归。
- [x] 候选 Web 联合真实 Worker 完成状态、上传、建议和推荐检查，隔离顺序切回旧 Worker 后复验。
- [x] 冻结样本真实配对推理 63/63 输出一致，性能判定通过。
- [ ] 批准独立的同源身份桥验收入口，并以受控账号完成 [真实账号流程](RELEASE-1.4.3.md#2--手动真实账号)。
- [ ] 最终发布批准。当前生产保留原服务。

## 准备候选环境

从仓库根执行。PIL wheels 下载阶段需网络，运行阶段只使用离线 wheel。WORKER_BASE、CANDIDATE_DIR、WHEELHOUSE 和 WORKER_VENV 均为绝对路径。模型由已部署目录提供。用启动参数指定原 manifest，并保留现有单 worker、Unix socket 权限、超时、资源上限和用户隔离。

```bash
python3 deploy/vision-rc3/stage.py "$WORKER_BASE" "$CANDIDATE_DIR"
python3 -m venv "$WORKER_VENV"
"$WORKER_VENV/bin/python" -m pip install --no-index --require-hashes     --find-links "$WHEELHOUSE" -r deploy/vision-rc3/requirements.txt
"$WORKER_VENV/bin/python" -m pip check
deploy/vision-rc3/rollback.sh --plan
```

验收入口使用临时用户数据库、独立 UDS 与 loopback Web。真实账号验收由所有者操作。正式切换命令仅在门禁通过后按已核实的发布目录、单位配置与回滚点交付。

本地 Worker 源码和 wheel 构建清单位于 build/rc3/SHA256SUMS，摘要 d2adec3add13962c96e6d81921b12925da15bfcd8454f33c365ca855331d3802。冻结配对指标和私有结果位于 build/rc3/evidence。
