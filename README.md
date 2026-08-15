# CookWhat

用现有食材发现能做什么菜。

## 当前阶段

**M1** — 菜谱导入管线 + HowToCook 数据接入（101 道已发布菜谱）

## 技术栈

- Python 3.11+
- SQLAlchemy 2.x + SQLite
- Pydantic 2.x
- pytest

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
- 101 道 HowToCook 菜谱已发布（覆盖家常菜、海鲜、微波炉、蒸箱等类别）

## 国际化

默认语言：简体中文（zh-CN）

所有实体名称通过 localized names table 存储，支持多语言扩展。

代码内部使用英文 canonical ID（如 `tomato`、`light_soy_sauce`）。

## M1 不包含

- Web 界面 / FastAPI
- 用户认证
- 图像识别
- LLM / AI API
- 生产部署
