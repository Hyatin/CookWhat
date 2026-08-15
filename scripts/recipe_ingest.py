#!/usr/bin/env python3
"""CookWhat Recipe Ingestion CLI.

Usage:
    # Dry run (no DB changes):
    python scripts/recipe_ingest.py howtocook --source-path data/raw/howtocook --dry-run

    # Publish:
    python scripts/recipe_ingest.py howtocook --source-path data/raw/howtocook --publish

    # With options:
    python scripts/recipe_ingest.py howtocook --source-path data/raw/howtocook --dry-run --limit 10
    python scripts/recipe_ingest.py howtocook --source-path data/raw/howtocook --dry-run --report data/staging/report.json
"""
import argparse
import json
import sys
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from backend.app.domain.models import Base
from backend.app.database.seed import seed_all
from backend.app.ingestion.pipeline import run_pipeline, generate_report, generate_json_report


SOURCES = {
    "howtocook": "backend.app.ingestion.sources.howtocook.HowToCookImporter",
}


def _import_class(dotted: str):
    """Import a class from a dotted path."""
    module_path, class_name = dotted.rsplit(".", 1)
    import importlib
    mod = importlib.import_module(module_path)
    return getattr(mod, class_name)


def main():
    parser = argparse.ArgumentParser(description="CookWhat Recipe Ingestion")
    parser.add_argument("source", choices=list(SOURCES.keys()), help="数据源")
    parser.add_argument("--source-path", required=True, help="源数据路径")
    parser.add_argument("--dry-run", action="store_true", help="试运行，不修改数据库")
    parser.add_argument("--publish", action="store_true", help="发布到正式数据库")
    parser.add_argument("--limit", type=int, help="最多处理 N 条")
    parser.add_argument("--include", nargs="*", help="只处理这些源路径")
    parser.add_argument("--exclude", nargs="*", help="跳过这些源路径")
    parser.add_argument("--report", help="输出报告路径")
    parser.add_argument("--db-path", help="数据库路径 (默认: data/cookwhat.db)")
    args = parser.parse_args()

    if not args.dry_run and not args.publish:
        print("错误: 请指定 --dry-run 或 --publish")
        sys.exit(1)

    source_path = Path(args.source_path)
    if not source_path.exists():
        print(f"错误: 源路径不存在: {source_path}")
        sys.exit(1)

    # Set up DB
    db_path = Path(args.db_path) if args.db_path else None
    if db_path:
        url = f"sqlite:///{db_path}"
    else:
        url = "sqlite:///:memory:" if args.dry_run else f"sqlite:///{Path(__file__).resolve().parents[1] / 'data' / 'cookwhat.db'}"

    engine = create_engine(url, echo=False)

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _):
        dbapi_conn.cursor().execute("PRAGMA foreign_keys = ON")

    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()

    # Seed data for dry-run (in-memory DB)
    # For publish, only seed if DB is empty (idempotency)
    from backend.app.domain.models import Ingredient
    if args.dry_run or session.query(Ingredient).count() == 0:
        print("  加载种子数据...")
        seed_all(session)

    # Import class
    importer_class = _import_class(SOURCES[args.source])
    importer = importer_class()

    print(f"\n{'='*50}")
    print(f"  CookWhat M1 导入: {args.source}")
    print(f"  模式: {'试运行' if args.dry_run else '发布'}")
    print(f"{'='*50}\n")

    # Run pipeline
    result = run_pipeline(
        importer=importer,
        source_path=source_path,
        session=session,
        dry_run=args.dry_run,
        limit=args.limit,
        include=args.include,
        exclude=args.exclude,
    )

    # Commit to persist published data
    if not args.dry_run:
        session.commit()

    # Generate report
    report_text = generate_report(result)
    print(report_text)

    # Save report
    if args.report:
        report_path = Path(args.report)
        report_path.parent.mkdir(parents=True, exist_ok=True)

        # Save JSON
        json_path = report_path.with_suffix(".json")
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(generate_json_report(result), f, indent=2, ensure_ascii=False)
        print(f"  JSON 报告: {json_path}")

        # Save text
        txt_path = report_path.with_suffix(".txt")
        with open(txt_path, "w", encoding="utf-8") as f:
            f.write(report_text)
        print(f"  文本报告: {txt_path}")

    session.close()


if __name__ == "__main__":
    main()
