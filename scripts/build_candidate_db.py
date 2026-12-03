"""Reconcile local recipes into a separate SQLite copy."""
import argparse
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app.database.engine import create_db
from backend.app.ingestion.pipeline import generate_json_report, run_pipeline
from backend.app.ingestion.sources.howtocook import HowToCookImporter

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--source", type=Path, default=Path("data/raw/howtocook"))
parser.add_argument("--base", type=Path, default=Path("data/cookwhat.db"))
parser.add_argument("--output", type=Path, default=Path("data/candidates/sprint01-r2/cookwhat.db"))
args = parser.parse_args()
if args.output.resolve() == args.base.resolve() or args.output.resolve() == Path("data/cookwhat.db").resolve():
    parser.error("Choose a separate candidate path.")
revision = subprocess.check_output(["git", "-C", str(args.source), "rev-parse", "HEAD"], text=True).strip()
args.output.parent.mkdir(parents=True, exist_ok=True)
if not args.output.exists():
    with sqlite3.connect(args.base.resolve().as_uri() + "?mode=ro", uri=True) as source:
        with sqlite3.connect(args.output) as target:
            source.backup(target)
engine, factory = create_db(args.output)
with factory.begin() as session:
    result = run_pipeline(HowToCookImporter(), args.source, session, revision=revision, refresh=True)
    conn = session.connection()
    assert conn.exec_driver_sql("pragma integrity_check").scalar() == "ok"
    assert not conn.exec_driver_sql("pragma foreign_key_check").first()
report = generate_json_report(result)
args.output.with_suffix(".report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
print({k:v for k,v in report.items() if isinstance(v,int)})
