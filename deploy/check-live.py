"""Standard library only. Feed to isolated Python as the service user, never as root."""

import hashlib
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

CATALOG = Path("/srv/cookwhat/recipes/1.4.0-phase2-frozen.sqlite")
USERS = Path("/var/lib/cookwhat/users.sqlite")
EXPECTED = {
    "before": (
        "4d06ff4d85291583aca60a0414a5b59fd38a29e7c239d319733b74474dd92b50",
        26195,
        3,
    ),
    "rc": (
        "5136728bbf1858a941914a9f964b3fe90a87ad82a615348d2b1e2f7735548dc9",
        26156,
        42,
    ),
}


def require(ok, message):
    if not ok:
        raise SystemExit("BLOCK " + message)


def inspect(catalog, users, phase):
    sha, active, held = EXPECTED[phase]
    require(
        not any(Path(str(catalog) + ext).exists() for ext in ("-wal", "-journal")),
        "catalog sidecar",
    )
    with catalog.open("rb") as stream:
        require(
            hashlib.file_digest(stream, "sha256").hexdigest() == sha, "catalog digest"
        )

    def readonly(path):
        return sqlite3.connect(
            path.resolve(strict=True).as_uri() + "?mode=ro", uri=True, timeout=3
        )

    with closing(readonly(catalog)) as cat, closing(readonly(users)) as user:
        for db in (cat, user):
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA temp_store=MEMORY")
            db.execute("BEGIN")
            require(
                db.execute("PRAGMA integrity_check").fetchall() == [("ok",)],
                "integrity",
            )
            require(
                db.execute("PRAGMA foreign_key_check").fetchone() is None,
                "foreign keys",
            )
        counts = dict(
            cat.execute("SELECT status,count(*) FROM recipe_variants GROUP BY status")
        )
        require(counts == {"active": active, "quarantined": held}, "statuses")
        require(
            cat.execute("SELECT count(*) FROM ingredients").fetchone() == (3631,),
            "ingredients",
        )
        require(user.execute("PRAGMA user_version").fetchone() == (1,), "user schema")
        for table in (
            "accounts",
            "sessions",
            "auth_attempts",
            "cookwhat_kitchens",
            "cookwhat_favorites",
        ):
            user.execute(f"SELECT 1 FROM {table} LIMIT 0")
        require(
            user.execute(
                "SELECT 1 FROM cookwhat_kitchens WHERE settings IS NULL OR NOT json_valid(settings) LIMIT 1"
            ).fetchone()
            is None,
            "kitchen JSON",
        )
        statuses = dict(cat.execute("SELECT id,status FROM recipe_variants"))
        favorites = {
            r[0]
            for r in user.execute("SELECT DISTINCT recipe_id FROM cookwhat_favorites")
        }
        require(favorites <= statuses.keys(), "unknown favorite IDs")
        print(
            json.dumps(
                {
                    "catalog": counts,
                    "ingredients": 3631,
                    "sha256": sha,
                    "user_integrity": "ok",
                    "foreign_keys": "ok",
                    "user_schema": 1,
                    "favorite_ids_preserved": True,
                    "favorites_include_quarantined": any(
                        statuses[i] != "active" for i in favorites
                    ),
                }
            )
        )


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["--rc"]:
            inspect(Path("/srv/cookwhat/recipes/1.4.3-rc1.sqlite"), USERS, "rc")
        elif len(sys.argv) == 1:
            inspect(CATALOG, USERS, "before")
        else:
            raise SystemExit("expected no arguments or --rc")
    except (OSError, sqlite3.Error) as exc:
        raise SystemExit("BLOCK " + type(exc).__name__) from None
