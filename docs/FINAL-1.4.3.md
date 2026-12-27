# CookWhat 1.4.3 正式发布

发布包含已验收的 RC2 Web 和菜谱、RC3 Worker 以及固定的离线环境。切换前确认独立入口上的真实账号验收通过。线上目前保留 1.4.2 Web 和 1.3.9 Worker。

## 私有真实账号验收

当前候选通过回环地址提供服务，使用从现行部署复制的 Mainweb 构建和原 Supabase 身份政策。此候选的身份桥签名密钥、厨房 SQLite、视觉 socket 和身份辅助目录均独立。入口另外要求临时访问令牌，注册和恢复类入口关闭。候选 HTTP 由 SSH 转发保护，生产 TLS、Cookie 和主站路由未变。

```bash
ssh -L 18746:127.0.0.1:18746 hyatin@HyatinRaspberryPi5
cat /tmp/cookwhat-143-acceptance/access-token
```

用隐私窗口访问 http://127.0.0.1:18746/cook/ 。保护层用户名 cookwhat，密码为终端中的临时令牌。随后用真实测试账号登录，保存一个厨房设置、刷新、收藏和取消收藏，再退出。建议用获准图片验证视觉识别并手动接受结果后请求菜谱。测试数据只写入临时账号库，身份提供方按正常流程创建登录会话。完成后关闭隐私窗口与 SSH 转发。报告通过项或失败步骤即可。
浏览器预检通过保护层、Supabase 会话入口、Secure 视觉 Cookie、实际上传及鸡蛋识别。真实登录与账号写入由所有者验收。

## Pi 管理员执行

确认生产备份与双库只读检查通过，且真实账号验收已签收。检查工作树中的脚本和两份 systemd 覆盖。发布脚本保留现行服务的身份桥配置、用户库、资源限制、端口和 Worker socket。Web 公共菜图沿用当前发布目录中的批准资产，私有目录配置不变。

```bash
cd /home/hyatin/CookWhat-1.4.3-rc3
deploy/release-1.4.3/release.sh --plan
sudo -- deploy/release-1.4.3/release.sh --stage
sudo -- deploy/release-1.4.3/release.sh --activate
```

暂存会复核 Web、Worker、wheel 和菜谱摘要，在 /opt 与 /srv 新建独立文件。暂存成功后才激活。激活写入专属的 zzzz-1.4.3.conf 覆盖，重启 Vision 再重启 Web，检查回环健康、52+185 状态和线上健康。激活遇错误时尝试还原两个 unit。上线后在真实账号验证登录、收藏和照片识别。

```bash
cd /home/hyatin/CookWhat-1.4.3-rc3
sudo -- deploy/release-1.4.3/release.sh --rollback
```

回滚只撤下两个正式发布覆盖，恢复原两个服务和原菜谱路径，保留上线后写入的厨房设置及收藏。撤下的覆盖保留 .disabled 供排查。回滚后再核对公网、实际登录和原 Worker 图片识别。

## GitHub 同步

当前核对的 origin/main 为 41c2de1398ee176093f440dc7d6ec9232a5f9d27。先推送独立正式分支供审阅。公开源码提交不含 SQLite、模型、图片、wheel、身份凭据和私有结果。合并和发布标签均在生产验收后执行。

```bash
cd /home/hyatin/CookWhat-1.4.3-rc3
git diff --check 41c2de1..HEAD
git push origin HEAD:refs/heads/release/1.4.3
```
