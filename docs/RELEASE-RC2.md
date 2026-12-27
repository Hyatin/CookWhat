# CookWhat 1.4.3 RC2

基线 release/1.4.3 的 7cf0400。打包提交 7ccc26f。状态 HOLD。

- [Food.com 调查](FOODCOM-RC2.md)与[生产架构指标](ARCHITECTURE-RC2.md)补充原审计。
- 候选菜谱库 SHA-256 为 eaae03f50fc8fe088186f15af326cc05c3893f3d88e6e550a0def006fa9f6ff3。26,156 启用、42 隔离、3,631 食材。RC2 仅增加用料明细，保留 RC1 行和 ID。
- Web SHA256SUMS 摘要为 59462d81223c8a1c53a5b17fe5bfc553a5576e2e93a9c1da195aca8afde15b44。两次构建清单一致。隔离 Web 启动、健康、静态和推荐检查通过。
- 独立增量 3 项通过，完整业务 149 项通过，Worker 与网关定向测试 7 项通过。增量与业务用例重叠。全仓 F821、F811、F601 通过。
- 模拟备份实际恢复通过。生产备份目录需要服务账号权限。
- Worker 的 Pillow 13.0.0 真实模型输出存在漂移。详见[阻断决定](vision/DECISIONS.md)。
- 回滚脚本只撤下 1.4.3-rc2 专用覆盖。当前只允许计划预览，实际环境尚未切换。上线门禁继承 RC1 待核事项。

## 手动执行

先确认 cookwhat-v1 的 User 为 cookwhat 且工作目录为 1.4.2-design-system。两条命令分别核验线上双库与最近的生产备份。恢复演练只写入服务账号的私有临时目录，演练退出时清理副本。

```bash
cd /home/hyatin/CookWhat-1.4.3-rc2
systemctl show cookwhat-v1.service -p ActiveState -p User -p WorkingDirectory
git diff --exit-code 7ccc26f -- deploy/check-live.py deploy/restore-drill.py &&
  sudo -u cookwhat -- /usr/bin/python3 -I -B - < deploy/check-live.py &&
  sudo -u cookwhat -- /usr/bin/python3 -I -B - < deploy/restore-drill.py
```

真实账号沿用 [RC1 验收步骤](RELEASE-1.4.3.md#2--手动真实账号)。当前公开端点能验证线上基线。RC2 的完整登录验收需同源身份桥、隔离测试账号库和批准的候选入口。
