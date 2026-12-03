#!/usr/bin/env python3
"""Export canonical ingredient IDs from the published database.

Usage:
    python scripts/export_canonical_ingredients.py [--db PATH] [--json OUTPUT]

Exports all ingredient IDs from the canonical database for use by
vision vocabulary build and audit processes.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import create_engine, event, text


def main() -> int:
    parser = argparse.ArgumentParser(description="Export canonical ingredient IDs")
    parser.add_argument(
        "--db",
        type=Path,
        default=Path("data/cookwhat.db"),
        help="Path to canonical database (default: data/cookwhat.db)",
    )
    parser.add_argument(
        "--json",
        type=Path,
        default=None,
        help="Output JSON file (default: stdout)",
    )
    args = parser.parse_args()

    if not args.db.exists():
        print(f"Error: database not found: {args.db}", file=sys.stderr)
        return 1

    engine = create_engine(f"sqlite:///{args.db}")

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _):
        dbapi_conn.cursor().execute("PRAGMA foreign_keys = ON")

    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT id, parent_id FROM ingredients ORDER BY id")
        ).fetchall()

    # Build hierarchy
    children_map: dict[str, list[str]] = {}
    for ing_id, parent_id in rows:
        if parent_id:
            children_map.setdefault(parent_id, []).append(ing_id)

    abstract_parents = sorted(children_map.keys())

    result = {
        "source": str(args.db),
        "total": len(rows),
        "abstract_parents": abstract_parents,
        "hierarchy": {p: sorted(kids) for p, kids in children_map.items()},
        "ingredient_ids": sorted([r[0] for r in rows]),
    }

    output = json.dumps(result, ensure_ascii=False, indent=2)

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(output + "\n")
        print(f"Exported {len(rows)} ingredients to {args.json}")
    else:
        print(output)

    return 0


if __name__ == "__main__":
    sys.exit(main())
