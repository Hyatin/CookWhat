# CookWhat

用现有食材发现能做什么菜。

## 当前阶段

**M0** — 领域模型 + 确定性推荐引擎 + 种子数据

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

## 项目结构

```
CookWhat/
├── backend/app/
│   ├── domain/          # 领域模型、枚举、Schema
│   ├── database/        # 数据库引擎、种子数据加载
│   └── recommendation/  # 推荐引擎（分类器 + 排序）
├── data/seed/           # 种子数据 JSON
│   └── recipes/         # 20 道种子菜谱
├── scripts/             # 开发工具脚本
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

## 国际化

默认语言：简体中文（zh-CN）

所有实体名称通过 localized names table 存储，支持多语言扩展。

代码内部使用英文 canonical ID（如 `tomato`、`light_soy_sauce`）。

## M0 不包含

- Web 界面 / FastAPI
- 用户认证
- 图像识别
- 外部菜谱导入
- LLM / AI API
- 生产部署
