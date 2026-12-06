"""Read-only integrity check of the live CookWhat user store and latest daily snapshot."""
from contextlib import closing
from pathlib import Path
import sqlite3

ROOT = Path("/var/lib/cookwhat")


def verify(path):
    if not path.is_file():
        raise FileNotFoundError(path.name)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
        db.execute("PRAGMA query_only=ON")
        with db:
            db.execute("BEGIN")
            if db.execute("PRAGMA user_version").fetchone()[0] != 1:
                raise ValueError(f"{path.name}: unexpected schema version")
            if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError(f"{path.name}: SQLite integrity check failed")
            if db.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError(f"{path.name}: foreign key check failed")
    print(f"{path.name}: schema=1, integrity=ok, foreign_key_errors=0")


if __name__ == "__main__":
    verify(ROOT / "users.sqlite")
    snapshots = sorted((ROOT / "backups").glob("daily-????-??-??.sqlite"))
    if not snapshots:
        raise FileNotFoundError("No daily production backup found")
    verify(snapshots[-1])
