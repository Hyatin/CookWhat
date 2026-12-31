# CookWhat 1.4.4 内容维护补丁 —— 发布、健康检查与回滚

状态：**已验证、待上线**（本阶段最后一次内容维护补丁；项目转 Maintenance Mode）。
未部署前生产仍为 1.4.3。部署与回滚命令可直接复制执行。

## 1. 补丁清单（sha256）

| 组件 | 文件 | sha256 |
|---|---|---|
| 菜谱库 | `data/staging/i18n-1.5.0/phase-1-1000/candidate-1.4.4.db` | `dead5d331cdbd10ccc02205101ec17c5278b964148031065a1784a2460e589a8` |
| Web 后端 | `backend/app/web/app.py`（简介读取兼容修复） | `7194558418a01372481352fbc5ff67be9e126787a4eddcc43b5e9d38bd84c740` |
| Web 前端 | `backend/app/web/static/app.js`（简介展示） | `b7af8b53abdadecf6580b3e314460950f81779a8caaf4e3cf4603a499002dc8b` |

内容：新增 736 道合格译文（试验复用 52 + 阶段一 684；试验结果不占 1000 名额）；
304 道待审继续归档不阻塞发布；简介入独立多语言表 `recipe_descriptions`（保留原文与单一菜谱 ID）。

## 2. 上线前核实结论

**Q1 阶段一 694 vs 入库 684（差 10）**：694=首轮 641+复核通过 53；按最终检查器
（收尾轮新增"单位互换判 fail"与数词细则）复判后 10 道未过（5 numbers + 5 units，
recipe_id: 10945/12709/22854/12808/23131/8873/3641/24987/25138/22653），未入库，
不降标准。

**Q2 736 道 vs 完整双语净增 721（差 15）**：口径混用所致。正确链条：736 入库 =
730 转为完整双语 + 6 道（6197/20598/14642/18860/15011/11982）的用料行源文两侧均为空
（无可译内容，按不编造原则留空）。完整双语基线（启用、全字段双语）2,849 → 3,579，
净增 **730**。"721" 来自 3579−2858，其中 2858 为任意状态"菜名双语"数（含 3 非启用 +
6 仅菜名双语而正文不全的基线记录），非同一口径。

**Q3/Q4 读取与页面核验**（以生产 1.4.3 Web 代码 + 候选库实测）：
- 步骤/用料/菜名：ORM 文本表路径正常读取新增译文 ✓
- 简介：原代码只查空表 `phase_ii_recipe_content`，**不读** `recipe_descriptions`；前端也无简介展示 → 读取缺口
- 菜名：`resolve_name` 仅认 `is_primary=1`，且 dish 名与 variant 名同名时未回填 `dish_names` → 目标语言下 h2 显示原文

**Q5 最小兼容修复**（已完成并复验）：
1. `app.py`：简介回退读 `recipe_descriptions`（locale 优先、任意语言兜底；对无该表的
   1.4.3 旧库捕获 `OperationalError` 返回 None，实测旧库无 500）
2. `app.js`：详情页渲染简介（1 行）
3. 候选库数据补全：736 个 variant 名 + 736 个 dish 名（源名一致时复用同一已验收译文，
   非编造）回填并按"每 locale 单一主名"约定置 `is_primary=1`（另 4 条历史孤儿行同约定提升，无重复主名）

实测（http://127.0.0.1:8199，生产代码 + 候选库）：2957/21596/89 三道菜 zh↔en 切换，
菜名、简介、用料、步骤均正确；`/api/v1/health` ok；页面 200；旧库兼容 200。

## 3. 生产上线命令（复制执行）

```bash
cd /home/hyatin/CookWhat-i18n-1.5.0

# 0) 基线核对
sha256sum data/staging/i18n-1.5.0/phase-1-1000/candidate-1.4.4.db   # dead5d33…9a8
sha256sum backend/app/web/app.py backend/app/web/static/app.js      # 71945584… / b7af8b53…
sha256sum /srv/cookwhat/recipes/1.4.3.sqlite   # 须为 eaae03f50fc8fe088186f15af326cc05c3893f3d88e6e550a0def006fa9f6ff3
systemctl show cookwhat-v1.service -p WorkingDirectory --value      # 须为 /opt/cookwhat/releases/1.4.3-web

# 1) 暂存 Web 树（复制 1.4.3 并打入两个补丁文件；worker 不动）
sudo cp -R /opt/cookwhat/releases/1.4.3-web /opt/cookwhat/releases/1.4.4-web
sudo install -o root -g root -m 0644 backend/app/web/app.py /opt/cookwhat/releases/1.4.4-web/backend/app/web/app.py
sudo install -o root -g root -m 0644 backend/app/web/static/app.js /opt/cookwhat/releases/1.4.4-web/backend/app/web/static/app.js
sudo sh -c 'printf "1.4.4\n" > /opt/cookwhat/releases/1.4.4-web/PRODUCT_VERSION'
sudo chmod -R a+rX,go-w /opt/cookwhat/releases/1.4.4-web

# 2) 暂存菜谱库
sudo install -o root -g cookwhat -m 0440 \
  data/staging/i18n-1.5.0/phase-1-1000/candidate-1.4.4.db \
  /srv/cookwhat/recipes/1.4.4.sqlite
echo "dead5d331cdbd10ccc02205101ec17c5278b964148031065a1784a2460e589a8  /srv/cookwhat/recipes/1.4.4.sqlite" | sudo sha256sum -c -
sudo runuser -u cookwhat -- test -r /srv/cookwhat/recipes/1.4.4.sqlite

# 3) 激活（服务覆盖层指向 1.4.4-web + 1.4.4.sqlite）
sudo tee /etc/systemd/system/cookwhat-v1.service.d/zzzz-1.4.4.conf >/dev/null <<'EOF'
[Service]
WorkingDirectory=/opt/cookwhat/releases/1.4.4-web
Environment=PYTHONPATH=
Environment=COOKWHAT_RECIPE_DB=/srv/cookwhat/recipes/1.4.4.sqlite
ExecStartPre=
ExecStartPre=/usr/bin/test -r /srv/cookwhat/recipes/1.4.4.sqlite
ExecStart=
ExecStart=/opt/cookwhat/releases/1.4.4-web/venv/bin/python -m uvicorn backend.app.web.app:app --host 127.0.0.1 --port 8187 --workers 1 --no-proxy-headers --no-server-header --no-access-log --timeout-keep-alive 5 --timeout-graceful-shutdown 15
EOF
sudo systemctl daemon-reload
sudo systemctl restart cookwhat-v1.service
```

## 4. 健康检查（复制执行）

```bash
# 接口健康
curl --noproxy '*' -fsS --max-time 5 http://127.0.0.1:8187/api/v1/health   # {"status":"ok"}
curl -fsS --max-time 15 https://hyatin.com/cook/api/v1/health             # 公网 {"status":"ok"}
curl --noproxy '*' -fsS --max-time 5 -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8187/   # 200

# 内容抽查：新增双语菜（菜名/简介/用料/步骤随 locale 切换）
for loc in zh-CN en; do
  curl -fsS --max-time 5 "https://hyatin.com/cook/api/v1/recipes/2957?locale=$loc" | \
    python3 -c 'import json,sys; r=json.load(sys.stdin); print(r["locale"] if "locale" in r else "'$loc'", r["name"][:30], "desc:", len(r.get("description") or ""), "steps:", len(r["steps"]))'
done
# 期望：zh-CN 输出中文菜名+中文简介；en 输出 Cake Mix Cookies + 英文简介

# 兼容回归：任一既有菜谱正常（例 89），语言切换正常
curl -fsS --max-time 5 "https://hyatin.com/cook/api/v1/recipes/89?locale=zh-CN" | python3 -c 'import json,sys; print(json.load(sys.stdin)["name"])'   # B52轰炸机
curl -fsS --max-time 5 "https://hyatin.com/cook/api/v1/recipes/89?locale=en" | python3 -c 'import json,sys; print(json.load(sys.stdin)["name"])'      # B52 Layered Shot

# 人工抽查：浏览器打开 2957/21596 详情页，检查简介段落与中英切换（app.js 有变更，必要时强刷）
```

任一项失败 → 立即执行回滚。

## 5. 回滚命令（复制执行）

```bash
sudo mv -T /etc/systemd/system/cookwhat-v1.service.d/zzzz-1.4.4.conf \
           /etc/systemd/system/cookwhat-v1.service.d/zzzz-1.4.4.conf.disabled
sudo systemctl daemon-reload
sudo systemctl restart cookwhat-v1.service
curl --noproxy '*' -fsS --max-time 5 http://127.0.0.1:8187/api/v1/health   # {"status":"ok"} 即已回到 1.4.3
```

回滚仅撤覆盖层（保留 `.disabled` 供排查）；`/srv/cookwhat/recipes/1.4.4.sqlite` 与
`/opt/cookwhat/releases/1.4.4-web` 保留不影响运行。用户收藏/厨房设置在用户库，不受影响。

## 6. GitHub 源码与文档同步（排除数据库/缓存/密钥/私有归档）

提交内容：`scripts/i18n/`、`docs/recovery/COOKWHAT_1_4_4_PATCH.md`、`ROADMAP.md`、
`backend/app/web/app.py`、`backend/app/web/static/app.js`。
排除（已由 .gitignore 覆盖）：`*.db`、`*.sqlite3`、`data/staging/`（含候选库、
翻译缓存、ranked-list、归档 tar）、密钥与私有结果。推送命令见发布清单（执行前人工确认）。

## 7. 验收清单

1. 两个健康接口 ok、页面 200。
2. 2957 中英对照：菜名/简介/用料/步骤齐全且随语言切换。
3. 既有菜（89）双语正常、推荐页 Can Cook Now / Add a Few Ingredients 正常。
4. 失败即回滚。304 道待审记录保持归档（jobs.sqlite3 `status='review'`），后续按需处理。
