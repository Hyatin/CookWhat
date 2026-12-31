# CookWhat 1.5.0 批量双语翻译程序

可复用的菜谱批量翻译管线（试验与全量使用同一套代码与数据结构）。

## 设计要点

- **单一菜谱 ID、单一食材实体、多语言展示**：所有结果按 `recipe_id` + 字段 + 步骤
  序号/食材序号组织，不产生第二套菜谱实体。
- **食材名称一律引用 3631 种标准食材库**（`ingredient_names`），模型只翻译
  用量文本（quantity_text）与备注（notes），不生成食材名。
- **禁止编造**：源文为空 → 译文必须为空；源字段为 null（已有合格译文/不适用）
  → 输出 null。自动检查会标记 fabricate / 漏译。
- **保留数量、单位、时间、温度**：数字保持数字形式，禁止换算；单位可本地化
  （g↔克、tsp↔茶匙），温度单位显式化（美式 degrees → °F/华氏度，中式度 → °C/摄氏度）。
- **已有合格译文不重复生成**：字段级 null 跳过 + 作业级内容哈希缓存
  （`job_id = sha256(recipe|方向|内容哈希|prompt版本|模型)`），断点续传自动跳过已完成作业。
- **并发 / 限流 / 重试**：线程池并发（默认 3）、最小请求间隔、429/5xx/超时指数退避重试。
- **用量统计**：每次调用记录 prompt/completion/reasoning tokens 与延迟，报表汇总。

## 运行环境

- Python 3 标准库，无第三方依赖。
- MiMo（Xiaomi Token Plan）经 OpenAI 兼容端点调用；密钥读取顺序：
  环境变量 `MIMO_API_KEY` > 本地 claude-code-router 配置。密钥从不打印。
- 可用 `MIMO_API_BASE` 覆盖端点，`--model` 选择 `mimo-v2.6-pro` / `mimo-v2.6-flash`。

## 用法

```bash
# 1. 缺口统计（只读）
python3 -m scripts.i18n inventory --db <recipe-copy.db> --out inventory.json

# 2. 分层抽样（来源 × 长度 × 复杂度）
python3 -m scripts.i18n sample --db <recipe-copy.db> \
    --plan foodcom=40,xiachufang=40,recipenlg=20 --out trial-100/manifest.json

# 3. 批量翻译（可中断、可续跑、命中缓存不重复调用）
python3 -m scripts.i18n run --db <recipe-copy.db> --manifest trial-100/manifest.json \
    --store trial-100/jobs.sqlite3 --workers 3 [--limit N] [--model mimo-v2.6-pro]

# 4. 试验报告 + 10 道中英对照样本 + 结构化结果
python3 -m scripts.i18n report --manifest trial-100/manifest.json \
    --store trial-100/jobs.sqlite3 --outdir trial-100/ \
    --recipes-zh 19543 --recipes-en 3797

# 自检
python3 -m scripts.i18n selftest
```

## 输出

- `jobs.sqlite3` — 作业与结构化译文（source_json / output_json / checks_json），
  全量任务可直接续用，无需重新生成。
- `results.jsonl` — 每菜一行：源文—译文对照、质量检查明细、用量。
- `report.json` / `report.md` — 成功率、Token 用量、延迟分布、质量汇总、全量预估。
- `samples-review.md` — 供人工检查的完整中英对照样本。

## 质量自动检查

| 检查 | 级别 | 说明 |
| --- | --- | --- |
| shape | fail | 步骤/食材 1:1 对应，序号不变 |
| numbers | fail | 数字（含分数、时间、温度）逐字段一致 |
| completeness | fail | 有源文必有译文 |
| no_fabrication | fail | 空源文/null 字段不得出现译文 |
| units | warn | 单位语义一致（允许本地化） |
| language | warn | 译文主体为目标语言 |

## 后续全量任务

1. 同一 DB 副本上扩展 `--plan`（如 `foodcom=18695,recipenlg=848,xiachufang=3797`）。
2. `run` 断点续跑至全部 done；`report` 出全量报告。
3. 应用层（后续里程碑）按 `recipe_id` 将 `results.jsonl` 写入
   `recipe_variant_names` / `dish_names` / `recipe_step_texts` /
   `recipe_ingredient_texts` 对应 locale 行；简介字段待规范 schema 决议后落库。
