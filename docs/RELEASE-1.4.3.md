# 1.4.3 RC1 发布清单

**状态为 HOLD**。本清单只用于验收。用户确认前不推送、不切换。代码 cdb6274d4ab7e768998ec7ca40e38cbb4f86132f。基线 53c3b33。发布工具保留 1.4.2 的 Web 依赖锁文件，未引入 Worker 运行库。

| 产物 | SHA-256 |
|---|---|
| 1.4.2 冻结输入 | `4d06ff4d85291583aca60a0414a5b59fd38a29e7c239d319733b74474dd92b50` |
| 1.4.3 RC1 菜谱库 | `5136728bbf1858a941914a9f964b3fe90a87ad82a615348d2b1e2f7735548dc9` |
| RC1 Web 的 SHA256SUMS | `7cfb29bd54247aa3398bfbc45f49c13fe28f6a9f203c2ac413b932353d1977a0` |
| 旧候选 7497385 的 SHA256SUMS | `d3d2f84a9c4a248ba943c0ede669f72abfb2f8ac6fa6eeef7d1fd24dfde0d2eb` |

## 1 · 手动生产只读核验

在 Pi 上执行，使用服务账号和隔离 Python。脚本从标准输入传递，不要求服务账号访问开发者家目录。无生产写入、数据库导出或明细输出。固定目标为当前 systemd 配置的冻结库与 users.sqlite。先确认有效工作目录和服务身份，若与 1.4.2-design-system 和 cookwhat 不同则停止。

```bash
cd /home/hyatin/CookWhat-1.4.3
systemctl show cookwhat-v1.service -p ActiveState -p User -p WorkingDirectory
git diff --exit-code cdb6274 -- deploy/check-live.py &&
sudo -u cookwhat -- /usr/bin/python3 -I -B - < deploy/check-live.py
```

预期 active 26195、quarantined 3、ingredients 3631。user_integrity 和 foreign_keys 都是 ok，user_schema 为 1，favorite_ids_preserved 为 true。只回传通过或 BLOCK 类别。不要发送账户、数据库、备份、日志、密码、环境变量或令牌。若遇权限或 sidecar 异常，保留文件和权限原状。切换前另核实最新备份及隔离恢复。待 RC 文件经批准暂存到 /srv/cookwhat/recipes/1.4.3-rc1.sqlite 后，可在相同命令的 Python 单个短横线之后追加 --rc，检查 26156 和 42。隔离收藏仅从列表隐藏，用户行应保留。

## 2 · 手动真实账号

请用本人控制的测试账号和隐私窗口。当前 [线上入口](https://hyatin.com/cook) 验收的是旧版基线。真实 RC 验收应使用已授权的同源身份桥测试入口和独立用户库。当前未建立该入口。不得将生产 cookie 或签名复制到本地服务。

1. 退出状态选常备鸡蛋和锅具，刷新确认游客设置保留。只选番茄，记录番茄炒蛋是否可做。
2. 正常登录。检查账号设置未被自动覆盖，显式合并一次，再刷新确认无重复。排除本次鸡蛋后番茄炒蛋应退出可做组，恢复后重新出现。保存一项厨房设置再登录验证。
3. 收藏测试菜谱，刷新后打开详情，再取消收藏。恢复初始设置。检查菜系及仅可做分页。RC 上验证烤胡萝卜用料和烤箱要求。
4. 退出后不得残留账号收藏、厨房、推荐或私人图片。用手机复查语言、主题、登录及退出。只报告版本、通过项和失败步骤。

## 3 · 隔离再构建

从工作树根目录，设置 FROZEN 为已核验私有副本的绝对路径。使用全新输出目录。明文数据库和照片不能提交。

```bash
umask 077
OUT=$(mktemp -d)
python3 scripts/catalog_143.py "$FROZEN" "$OUT/catalog.sqlite"
deploy/build-web.sh "$OUT/web" cdb6274
sha256sum "$OUT/catalog.sqlite" "$OUT/web/SHA256SUMS"
(cd "$OUT/web" && sha256sum --quiet -c SHA256SUMS)
CW143_TEST_DB="$OUT/catalog.sqlite" python -m pytest -q tests/test_maintenance_143.py tests/test_web_accounts.py tests/test_phase_e.py tests/test_recommendation.py tests/test_web_deployment.py
```

## 4 · 放行与恢复

- [x] 代码与候选数据构建、ID 比较、增量测试、隔离 Web 切回旧包。
- [ ] 线上双库核验、实际备份恢复抽验、核实隔离对收藏的影响。
- [ ] 真实账号基线和候选验收。确认正式身份桥、批准图片挂载、私图根路径和 Web 运行环境。
- [ ] 处理 Worker 元数据解析风险并验证兼容性，或确认独立关闭识别的维护方案。核实大范围数量错位风险的处理决定。
- [ ] 所有者确认最终发布和推送范围。通过后再生成针对已核验路径的上线命令。

回滚仅适用于新建专属覆盖文件 zzzz-1.4.3-rc1.conf 和 /opt/cookwhat/releases/1.4.3-rc1，需保留旧目录及所有旧覆盖文件。运行 `deploy/rollback-143.sh --plan` 只预览。未来经批准上线后若需回退，使用已复核的脚本以管理员身份执行 --apply。脚本仅撤下该覆盖文件，核对旧目录再重启 Web，检查健康。之后另查实际库、网站入口、登录、图片与 52+185 状态。若目录或文件与预期不一致，不得强制继续。不得用旧备份覆盖新用户写入。
