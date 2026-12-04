"""Consistent SQLite user backups and verified, non-overwriting recovery."""
import argparse
import os
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


def copy_snapshot(source, target, *, replace=False):
    if not source.is_file():
        raise FileNotFoundError(source)
    if source.resolve() == target.resolve():
        raise ValueError("Source and destination must be different files")
    if target.exists() and not replace:
        raise FileExistsError(target)
    target.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    fd, filename = tempfile.mkstemp(prefix=".snapshot-", dir=target.parent)
    os.close(fd)
    temporary = Path(filename)
    try:
        with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as src:
            with closing(sqlite3.connect(temporary)) as dst:
                if src.execute("PRAGMA user_version").fetchone()[0] != 1:
                    raise ValueError("Unexpected user database schema")
                src.backup(dst)
                if dst.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                    raise ValueError("SQLite integrity check failed")
                if dst.execute("PRAGMA foreign_key_check").fetchone():
                    raise ValueError("SQLite foreign key check failed")
        with temporary.open("rb") as stream:
            os.fsync(stream.fileno())
        if replace:
            os.replace(temporary, target)
        else:
            os.link(temporary, target)
        directory = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        temporary.unlink(missing_ok=True)


def backup(source, root, today):
    daily = root / f"daily-{today.isoformat()}.sqlite"
    copy_snapshot(source, daily, replace=True)
    year, week, _ = today.isocalendar()
    weekly = root / f"weekly-{year}-W{week:02d}.sqlite"
    if not weekly.exists():
        copy_snapshot(daily, weekly)
    for prefix, retain in (("daily", 7), ("weekly", 4)):
        for path in sorted(root.glob(f"{prefix}-????-*.sqlite"), reverse=True)[retain:]:
            path.unlink()
    return daily


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    save = sub.add_parser("backup")
    save.add_argument("database", type=Path)
    save.add_argument("directory", type=Path)
    restore = sub.add_parser("restore")
    restore.add_argument("snapshot", type=Path)
    restore.add_argument("new_database", type=Path)
    args = parser.parse_args()
    if args.action == "backup":
        print(backup(args.database, args.directory, datetime.now(timezone.utc).date()).name)
    else:
        copy_snapshot(args.snapshot, args.new_database)
        print("Restored and verified:", args.new_database.name)


if __name__ == "__main__":
    main()
