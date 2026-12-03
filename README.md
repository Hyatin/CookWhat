# CookWhat

用现有食材发现能做什么菜。

## 当前阶段

**Sprint 01 · Phase A** — 匿名手动 Web MVP。OWL-ViT 是可选的离线实验提供方。

## 技术栈

- Python 3.11+
- SQLAlchemy 2.x + SQLite
- Pydantic 2.x
- pytest

## 本地网页

```bash
.venv/bin/python scripts/build_candidate_db.py
.venv/bin/python -m uvicorn backend.app.web.app:app --host 127.0.0.1 --port 8087
```

浏览器打开 http://127.0.0.1:8087/。候选库默认在 data/candidates/sprint01-r2/cookwhat.db。
手动入口仅需项目核心依赖与 pyproject.toml 的 web 依赖组。详见 docs/recovery/SPRINT_01_PROGRESS.md。

## 快速开始

### 安装

```bash
python3 -m venv .venv
.venv/bin/pip install sqlalchemy pydantic pytest
```

### 运行测试

```bash
.venv/bin/python -m pytest -v
```

### 运行 Demo

```bash
# 中文（默认）
.venv/bin/python scripts/demo_recommend.py 番茄 鸡蛋

# 使用 WELL_STOCKED 调味料
.venv/bin/python scripts/demo_recommend.py --profile WELL_STOCKED 鸡胸肉 花生 干辣椒

# 英文
.venv/bin/python scripts/demo_recommend.py --locale en tomato egg

# 优先少调味料
.venv/bin/python scripts/demo_recommend.py --prefer-fewer 番茄 鸡蛋
```

### 菜谱导入

```bash
# 同步 HowToCook 源仓库
.venv/bin/python scripts/source_sync.py

# 干跑（不写入数据库）
.venv/bin/python scripts/recipe_ingest.py --dry-run

# 实际导入
.venv/bin/python scripts/recipe_ingest.py
```

## 项目结构

```
CookWhat/
├── backend/app/
│   ├── domain/          # 领域模型、枚举、Schema
│   ├── database/        # 数据库引擎、种子数据加载
│   ├── recommendation/  # 推荐引擎（分类器 + 排序）
│   └── ingestion/       # 菜谱导入管线
│       ├── sources/     # 数据源适配器（HowToCook 等）
│       ├── mapping.py   # 食材映射
│       ├── validation.py
│       └── pipeline.py  # 编排：discover → parse → normalize → validate → publish
├── data/
│   ├── seed/            # 种子数据 JSON
│   ├── raw/howtocook/   # 外部源（git clone，不提交）
│   └── mappings/        # 食材别名、角色提示
├── scripts/
│   ├── recipe_ingest.py # 导入 CLI
│   └── source_sync.py   # 源仓库同步
└── tests/               # pytest 测试
```

## M0 覆盖范围

- Schema v1（17 张表）
- 82 个食材（含层级关系）
- 10 个菜系
- 10 种厨房设备
- 12 组替代关系
- 2 个调味料 profile（BASIC / WELL_STOCKED）
- 20 道种子菜谱（16 中餐 + 4 国际菜）
- 确定性推荐引擎
- 完整测试套件（60 个测试）

## M1 覆盖范围

- 菜谱导入管线（Raw → Parsed → Normalized → Validated → Published）
- HowToCook 数据源适配器
- 食材映射（266 个别名键，583 条目，覆盖海鲜、蛋白质、蔬菜、香料、调味品等）
- 食材角色提示
- 餐饮匹配（Dish Matching）
- 校验与隔离（ERROR 阻止发布，WARNING 允许）
- 未解析 SEASONING 占位符（`_unresolved:<name>`）
- 幂等发布（重复发布 0 增量）
- 来源/许可证/内容哈希溯源
- 113 个测试全通过
- 早期 M1 里程碑曾发布 101 道 HowToCook 菜谱（覆盖家常菜、海鲜、微波炉、蒸箱等类别）

## 国际化

默认语言：简体中文（zh-CN）

所有实体名称通过 localized names table 存储，支持多语言扩展。

代码内部使用英文 canonical ID（如 `tomato`、`light_soy_sauce`）。

## M2 覆盖范围

- 食材视觉词汇表（43 个可视化食材，6 个歧义类别）
- 视觉领域 API（VisionRecognizer 协议、RecognitionResult、Detection、BBox）
- 置信度策略（CONFIDENT / REVIEW / AMBIGUOUS / UNKNOWN）
- 非极大值抑制（NMS）去重
- OWL-ViT 生产候选（Apache-2.0，Pi 5 ~1.9s/次推理）
- Grounding DINO 候选（Apache-2.0，Pi 5 ~21s，性能淘汰）
- YOLO-World 候选（GPL-3.0，许可证淘汰）
- 食材识别 CLI（中文默认，JSON 输出）
- 185 个测试全通过（119 M0/M1 + 66 M2）
- Vision → Recommendation 端到端管线验证

### 食材识别 CLI

```bash
# 中文输出（默认）
.venv/bin/python scripts/recognize_ingredients.py photo.jpg

# JSON 输出
.venv/bin/python scripts/recognize_ingredients.py photo.jpg --json

# 使用 mock 模型（测试用）
.venv/bin/python scripts/recognize_ingredients.py photo.jpg --model mock
```

### 历史 Pi 5 性能基准（早期配置）

| 模型 | 许可证 | 加载时间 | 推理时间 | 内存 |
|---|---|---|---|---|
| OWL-ViT | Apache-2.0 | ~1.2s | ~1.9s | ~1.5 GB |
| Grounding DINO | Apache-2.0 | ~1.9s | ~21s | ~1.5 GB |

### 视觉依赖

```bash
.venv/bin/pip install ".[vision]"
```

包含：Pillow、torch (CPU)、transformers、groundingdino

## M2 已知限制

- 无可用于精度评估的真实食材照片（需要用户提供）
- OWL-ViT 在 Pi 5 上约 1.9 秒/次推理（可接受但非即时）
- 置信度阈值为初始值，需要真实数据校准
- 肉类细粒度识别（beef vs pork）可能不可靠，建议返回父类别

## M1 不包含

- Web 界面 / FastAPI
- 用户认证
- LLM / AI API
- 生产部署
