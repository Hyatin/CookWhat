"""Protect persisted favorite IDs before replacing a recipe database."""
import argparse
from contextlib import closing
from pathlib import Path
import sqlite3


def active_variants(path):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute("""SELECT v.id, v.dish_id, v.variant_type, coalesce(v.source_path, ''),
                             coalesce(s.name, ''), coalesce(v.source_recipe_id, '')
                             FROM recipe_variants v LEFT JOIN recipe_sources s ON s.id = v.source_id
                             WHERE v.status = 'active'""")
        return {row[0]: row[1:] for row in rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("current", type=Path)
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()
    current = active_variants(args.current)
    candidate = active_variants(args.candidate)
    bad = [i for i, key in current.items() if candidate.get(i) != key]
    if bad:
        parser.exit(1, "Removed or remapped recipe variant IDs: " + ", ".join(map(str, sorted(bad))) + "\n")
    print(f"Preserved {len(current)} active variant IDs")


if __name__ == "__main__":
    main()
