"""Run as the service account. Only a temporary destination is writable by this drill."""

import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path


def drill(root):
    backups = sorted(root.glob("daily-????-??-??.sqlite"))
    if not backups or backups[-1].is_symlink():
        raise SystemExit("BLOCK backup missing")
    source = backups[-1]
    if not 0 <= time.time() - source.stat().st_mtime < 48 * 3600:
        raise SystemExit("BLOCK backup age")
    with tempfile.TemporaryDirectory(prefix="cw-restore-", dir="/tmp") as tmp:
        dest = Path(tmp) / "restored.sqlite"
        with (
            closing(
                sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)
            ) as src,
            closing(sqlite3.connect(dest)) as db,
        ):
            src.execute("PRAGMA query_only=ON")
            src.backup(db)
            if (
                db.execute("pragma user_version").fetchone() != (1,)
                or db.execute("pragma integrity_check").fetchall() != [("ok",)]
                or db.execute("pragma foreign_key_check").fetchone()
            ):
                raise SystemExit("BLOCK backup integrity")
            for table in (
                "accounts",
                "sessions",
                "auth_attempts",
                "cookwhat_kitchens",
                "cookwhat_favorites",
            ):
                sql = f"select count(*) from {table}"
                if db.execute(sql).fetchone() != src.execute(sql).fetchone():
                    raise SystemExit("BLOCK restore counts")
            if db.execute(
                "select 1 from cookwhat_kitchens where not json_valid(settings) or settings is null limit 1"
            ).fetchone():
                raise SystemExit("BLOCK invalid settings")
    print("PASS restore and cleanup")


if __name__ == "__main__":
    try:
        drill(Path("/var/lib/cookwhat/backups"))
    except (sqlite3.Error, OSError) as exc:
        raise SystemExit("BLOCK " + type(exc).__name__) from None
