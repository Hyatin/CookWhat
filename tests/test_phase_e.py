import asyncio
from datetime import date, timedelta
import sqlite3
import time

import httpx
import pytest

from backend.app.auth.site import mac
from backend.app.auth.store import IdentityStore
from backend.app.web.accounts import KITCHEN_SCHEMA
from backend.app.web.app import create_app
from scripts.user_database import backup, copy_snapshot
from tests.test_web_accounts import databases  # noqa: F401 — shared pytest fixture

SECRET = "fixture-secret-with-at-least-32-characters"
SUBJECT = "12345678-1000-4000-8000-012345678901"
SESSION = "12345678-2000-4000-8000-012345678902"
ORIGIN = "https://cook.example"


def test_bridge_accepts_only_signed_site_subject(databases):
    """Retrofit the shared account database without an email or local password."""
    async def verify():
        app = create_app(databases[0], base_path="/cook", public=True,
                         user_database=databases[1], account_origin=ORIGIN, site_key=SECRET)
        async with app.router.lifespan_context(app), httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as web:
            route = "/cook/api/v1/account/"
            payload = f"{SUBJECT}:{SESSION}:{int(time.time()) + 15}"
            token = payload + "." + mac(SECRET, "cookwhat:v1:" + payload)
            assert (await web.get(route + "kitchen", headers={"x-user-id": SUBJECT})).status_code == 401
            assert (await web.get(route + "kitchen", headers={"x-cookwhat-site-identity": token[:-64] + "0"*64})).status_code == 401
            expired = f"{SUBJECT}:{SESSION}:{int(time.time()) - 1}"
            old = expired + "." + mac(SECRET, "cookwhat:v1:" + expired)
            assert (await web.get(route + "kitchen", headers={"x-cookwhat-site-identity": old})).status_code == 401
            auth = {"x-cookwhat-site-identity": token}
            assert (await web.post(route + "login", headers=auth)).status_code in (404, 405)
            session = (await web.get(route + "session", headers=auth)).json()
            assert session["username"] == "site_account"
            assert (await web.post(route + "kitchen", json={}, headers=auth)).status_code == 403
            saved = await web.post(route + "kitchen", json={"servings": 6}, headers={
                **auth, "origin": ORIGIN, "x-cookwhat-csrf": "1", "x-cookwhat-session": session["csrf"],
            })
            assert saved.status_code == 200 and saved.json()["servings"] == 6
            with app.state.identity.connect() as db:
                row = db.execute("SELECT id, username, password_hash FROM accounts").fetchone()
                assert tuple(row) == (SUBJECT, "supabase:" + SUBJECT, "")
    asyncio.run(verify())


def test_sqlite_snapshot_recovery_with_retention(tmp_path):
    store = IdentityStore(tmp_path / "live.sqlite", KITCHEN_SCHEMA, local_auth=False)
    with store.connect() as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("INSERT INTO accounts VALUES (?, ?, '')", (SUBJECT, "supabase:" + SUBJECT))
        db.execute("INSERT INTO cookwhat_kitchens VALUES (?, ?)", (SUBJECT, '{"servings":6}'))
        db.execute("INSERT INTO cookwhat_favorites VALUES (?, ?)", (SUBJECT, 1))
    root = tmp_path / "backups"
    with sqlite3.connect(store.path) as uncommitted:
        uncommitted.execute("UPDATE cookwhat_kitchens SET settings='{}'")
        snapshot = backup(store.path, root, date(2026, 12, 4))
        uncommitted.rollback()
    restored = tmp_path / "recovered.sqlite"
    copy_snapshot(snapshot, restored)
    assert restored.stat().st_mode & 0o777 == 0o600
    migrated = IdentityStore(restored, KITCHEN_SCHEMA, local_auth=False)
    with migrated.connect() as db:
        assert db.execute("SELECT settings FROM cookwhat_kitchens").fetchone()[0] == '{"servings":6}'
        assert db.execute("SELECT recipe_id FROM cookwhat_favorites").fetchone()[0] == 1
    with pytest.raises(FileExistsError):
        copy_snapshot(snapshot, restored)
    with pytest.raises(ValueError):
        copy_snapshot(snapshot, snapshot, replace=True)
    for i in range(1, 45):
        backup(store.path, root, date(2026, 12, 4) + timedelta(days=i))
    assert len(list(root.glob("daily-*.sqlite"))) == 7
    assert len(list(root.glob("weekly-*.sqlite"))) == 4
