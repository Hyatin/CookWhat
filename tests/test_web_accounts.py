import asyncio
import hashlib
import sqlite3

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.app.auth.store import COOKIE
from backend.app.database.seed import seed_all
from backend.app.domain.models import Base
from backend.app.web.app import create_app

ORIGIN = "https://cook.example"
PREFIX = "/cook/api/v1"
CSRF = {"Origin": ORIGIN, "X-CookWhat-CSRF": "1"}
PASSWORD = "local-test-password"
CREDS = {"username": "alice", "password": PASSWORD}


@pytest.fixture
def databases(tmp_path):
    recipes = tmp_path / "recipes.db"
    engine = create_engine(f"sqlite:///{recipes}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        seed_all(session)
        session.commit()
    engine.dispose()
    return recipes, tmp_path / "users.sqlite"


def make_app(databases):
    return create_app(databases[0], base_path="/cook", user_database=databases[1], account_origin=ORIGIN)


def client(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN)


def signed(response):
    return {**CSRF, "X-CookWhat-Session": response.json()["csrf"]}


def test_session_security(databases):
    async def verify():
        app = make_app(databases)
        async with app.router.lifespan_context(app), client(app) as web:
            for endpoint in ("kitchen", "favorites", "options"):
                assert (await web.get(PREFIX + "/account/" + endpoint)).status_code == 401
            assert (await web.post(PREFIX + "/account/register", json=CREDS)).status_code == 403
            assert (await web.post(PREFIX + "/account/register", json=CREDS,
                                   headers={**CSRF, "Origin": "https://cross.example"})).status_code == 403
            response = await web.post(PREFIX + "/account/register", json=CREDS, headers=CSRF)
            assert response.status_code == 201
            cookie = response.headers["set-cookie"]
            for field in ("HttpOnly", "Secure", "SameSite=lax", "Path=/cook"):
                assert field in cookie
            old = web.cookies.get(COOKIE)
            with sqlite3.connect(databases[1]) as db:
                stored, = db.execute("SELECT password_hash FROM accounts").fetchone()
                assert stored.startswith("$argon2id$") and stored != PASSWORD
                hashed, = db.execute("SELECT digest FROM sessions").fetchone()
                assert hashed == hashlib.sha256(old.encode()).hexdigest()
            assert old not in response.text and PASSWORD not in response.text
            assert (await web.post(PREFIX + "/account/kitchen", json={}, headers=CSRF)).status_code == 403
            assert (await web.post(PREFIX + "/account/kitchen", json={}, headers=signed(response))).status_code == 200
            login = await web.post(PREFIX + "/account/login", json=CREDS, headers=CSRF)
            assert login.status_code == 200
            assert web.cookies.get(COOKIE) != old
            async with client(app) as replay:
                assert (await replay.get(PREFIX + "/account/kitchen", headers={"Cookie": COOKIE + "=" + old})).status_code == 401
            assert (await web.post(PREFIX + "/account/logout", headers=signed(response))).status_code == 403
            token = web.cookies.get(COOKIE)
            assert (await web.post(PREFIX + "/account/logout", headers=signed(login))).status_code == 200
            async with client(app) as replay:
                assert (await replay.get(PREFIX + "/account/kitchen", headers={"Cookie": COOKIE + "=" + token})).status_code == 401
            assert (await web.get(PREFIX + "/account/session")).json() == {"username": None}
            assert (await web.post(PREFIX + "/recommendations",
                                   json={"user_ingredients": ["egg"], "use_saved_kitchen": True})).status_code == 401
            assert (await web.post(PREFIX + "/account/login", json={**CREDS, "username": "x' OR 1=1 --"},
                                   headers=CSRF)).status_code == 422
            login = await web.post(PREFIX + "/account/login", json=CREDS, headers=CSRF)
            with sqlite3.connect(databases[1]) as db:
                db.execute("UPDATE sessions SET expires = 0")
            assert (await web.get(PREFIX + "/account/kitchen")).status_code == 401
            assert (await web.post(PREFIX + "/account/logout", headers=signed(login))).status_code == 401
            assert (await web.get(PREFIX + "/vision/status")).status_code == 404
    asyncio.run(verify())


def test_settings_favorites_and_anonymous_recommendation(databases):
    async def verify():
        snapshots = databases[0].read_bytes()
        app = make_app(databases)
        rec = PREFIX + "/recommendations"
        kitchen = PREFIX + "/account/kitchen"
        favorites = PREFIX + "/account/favorites"
        async with app.router.lifespan_context(app), client(app) as alice, client(app) as bob:
            alice_login = await alice.post(PREFIX + "/account/register", json=CREDS, headers=CSRF)
            bob_login = await bob.post(PREFIX + "/account/register", json={**CREDS, "username": "bob"}, headers=CSRF)
            assert alice_login.status_code == bob_login.status_code == 201
            missing = await bob.post(rec, json={"user_ingredients": ["tomato"]})
            assert missing.status_code == 200
            settings = {"staple_ingredients": ["egg"], "servings": 4, "theme": "dark", "locale": "en",
                        "cuisines": ["chinese"], "preferred_minutes": 30, "difficulty": "EASY"}
            bad = await alice.post(kitchen, json={**settings, "staple_ingredients": ["<script>"]},
                                   headers=signed(alice_login))
            assert bad.status_code == 422
            assert (await alice.post(kitchen, json=settings, headers=signed(alice_login))).status_code == 200
            result = await alice.post(rec, json={"user_ingredients": ["tomato"]})
            recipes = result.json()["can_cook_now"]
            dish = next(r for r in recipes if r["dish_id"] == "tomato_scrambled_eggs")
            recipe_id = dish["recipe_id"]
            assert all(r["recipe_id"] != recipe_id for r in missing.json()["can_cook_now"])
            session_only = await alice.post(rec, json={"user_ingredients": ["tomato"],
                                                       "user_equipment": ["wok"], "use_saved_kitchen": False})
            assert session_only.status_code == 200
            assert recipe_id not in {r["recipe_id"] for r in session_only.json()["can_cook_now"]}
            filtered = await alice.post(rec, json={"user_ingredients": ["tomato"], "max_minutes": 5})
            assert all(r["total_minutes"] <= 5 for group in filtered.json().values() for r in group)
            excluded = await alice.post(rec, json={"user_ingredients": ["egg", "tomato"], "excluded_ingredients": ["egg"]})
            assert all(r["recipe_id"] != recipe_id for r in excluded.json()["can_cook_now"])
            assert (await alice.get(kitchen)).json()["staple_ingredients"] == ["egg"]
            assert (await alice.get(PREFIX + f"/recipes/{recipe_id}")).json()["requested_servings"] == 4
            assert (await bob.get(kitchen + "?user_id=alice")).json()["staple_ingredients"] == []
            assert (await bob.post(kitchen, json={**settings, "user_id": "alice"}, headers=signed(bob_login))).status_code == 422
            assert (await alice.post(favorites, json={"recipe_id": recipe_id, "saved": True},
                                    headers=signed(alice_login))).status_code == 200
            assert (await alice.get(favorites)).json()[0]["recipe_id"] == recipe_id
            # The proxy strips /cook before forwarding the allowlisted session cookie.
            forwarded = await alice.get("/api/v1/account/favorites", headers={
                "Cookie": COOKIE + "=" + alice.cookies.get(COOKIE), "Host": "127.0.0.1:8087",
            })
            assert forwarded.json() == (await alice.get(favorites)).json()
            assert (await bob.get(favorites + "?user_id=alice")).json() == []
            assert (await alice.post(PREFIX + "/account/logout", headers=signed(alice_login))).status_code == 200
            anonymous = await alice.post(rec, json={"user_ingredients": ["tomato", "egg"], "user_equipment": ["wok"]})
            assert any(r["recipe_id"] == recipe_id for r in anonymous.json()["can_cook_now"])
        # Fresh application and client, same independent persisted user database.
        restarted = make_app(databases)
        async with restarted.router.lifespan_context(restarted), client(restarted) as web:
            login = await web.post(PREFIX + "/account/login", json=CREDS, headers=CSRF)
            assert login.status_code == 200
            restored = (await web.get(kitchen)).json()
            assert all(restored[key] == value for key, value in settings.items())
            assert (await web.get(favorites)).json()[0]["recipe_id"] == recipe_id
            assert (await web.post(favorites, json={"recipe_id": recipe_id, "saved": False},
                                   headers=signed(login))).status_code == 200
            assert (await web.get(favorites)).json() == []
        assert databases[0].read_bytes() == snapshots
    asyncio.run(verify())


def test_attempt_limits_and_database_separation(databases):
    with pytest.raises(ValueError, match="separate"):
        create_app(databases[0], user_database=databases[0], account_origin=ORIGIN)

    async def verify():
        app = make_app(databases)
        async with app.router.lifespan_context(app), client(app) as web:
            for _ in range(8):
                assert (await web.post(PREFIX + "/account/login", json=CREDS, headers=CSRF)).status_code == 401
            assert (await web.post(PREFIX + "/account/login", json=CREDS, headers=CSRF)).status_code == 429
            assert all(app.state.identity.limit("register", "127.0.0.1", "same") for _ in range(8))
            assert (await web.post(PREFIX + "/account/register", json=CREDS, headers=CSRF)).status_code == 429
    asyncio.run(verify())


def test_preferences_rank_available_dishes_without_changing_availability(databases):
    async def verify():
        app = make_app(databases)
        async with app.router.lifespan_context(app), client(app) as web:
            token = await web.post(PREFIX + "/account/register", json=CREDS, headers=CSRF)
            request = {"user_ingredients": ["tomato", "egg"]}
            staples = {"staple_ingredients": ["spaghetti", "garlic", "olive_oil"]}
            assert (await web.post(PREFIX + "/account/kitchen", headers=signed(token), json=staples)).status_code == 200

            def ids(result):
                return [card["dish_id"] for card in result.json()["can_cook_now"]]
            original = ids(await web.post(PREFIX + "/recommendations", json=request))
            assert original[0] == "tomato_scrambled_eggs"
            assert "aglio_e_olio" not in original
            saved = await web.post(PREFIX + "/account/kitchen", headers=signed(token), json=staples)
            assert saved.status_code == 200
            ranked = ids(await web.post(PREFIX + "/recommendations", json=request))
            assert ranked[0] == "tomato_scrambled_eggs"
            assert set(ranked) == set(original)
            saved = await web.post(PREFIX + "/account/kitchen", headers=signed(token),
                                   json={**staples, "cuisines": ["italian"]})
            assert saved.status_code == 200
            preferred = ids(await web.post(PREFIX + "/recommendations", json=request))
            assert preferred[0] == "tomato_scrambled_eggs"
            assert set(preferred) == set(original)
            filtered = ids(await web.post(PREFIX + "/recommendations",
                                          json={**request, "filter_difficulty": "ADVANCED"}))
            assert "tomato_scrambled_eggs" not in filtered
    asyncio.run(verify())


def test_phase_ii_guest_paging_and_explicit_merge(databases):
    async def verify():
        app = make_app(databases)
        kitchen = PREFIX + '/account/kitchen'
        recommend = PREFIX + '/recommendations'
        async with app.router.lifespan_context(app), client(app) as web:
            assert (await web.get(PREFIX + '/equipment')).status_code == 200
            cuisines = (await web.get(PREFIX + '/cuisines')).json()
            assert all('parent' in row and set(row['names']) == {'en', 'zh-CN'} for row in cuisines)
            query = {'user_ingredients': ['egg', 'tomato'], 'user_equipment': ['wok'], 'sort_by': 'missing_count'}
            full = (await web.post(recommend, json=query)).json()
            assert set(full) == {'can_cook_now', 'add_few_ingredients', 'related'}
            page = (await web.post(recommend, json={**query, 'limit': 1})).json()
            next_page = (await web.post(recommend, json={**query, 'limit': 1, 'offset': 1})).json()
            for group in full:
                assert page[group] == full[group][:1]
                assert next_page[group] == full[group][1:2]
                assert page['totals'][group] >= len(full[group])
            for sort_by in ('total_minutes', 'total_minutes_desc'):
                request = {**query, 'sort_by': sort_by, 'limit': 100}
                sorted_result = (await web.post(recommend, json=request)).json()
                first_page = (await web.post(recommend, json={**request, 'limit': 1})).json()
                second_page = (await web.post(recommend, json={**request, 'limit': 1, 'offset': 1})).json()
                for group in full:
                    times = [card['total_minutes'] for card in sorted_result[group]]
                    assert times == sorted(times, key=lambda value: (value is None, -(value or 0) if sort_by.endswith('desc') else value or 0))
                    assert first_page[group] == sorted_result[group][:1]
                    assert second_page[group] == sorted_result[group][1:2]
            assert (await web.post(kitchen + '/merge', json={}, headers=CSRF)).status_code == 401
            login = await web.post(PREFIX + '/account/register', json=CREDS, headers=CSRF)
            assert login.status_code == 201
            headers = signed(login)
            saved = {'staple_ingredients': ['egg'], 'servings': 4, 'theme': 'dark'}
            assert (await web.post(kitchen, json=saved, headers=headers)).status_code == 200
            guest = {'staple_ingredients': ['tomato'], 'servings': 2, 'theme': 'light'}
            assert (await web.post(kitchen + '/merge', json=guest, headers=CSRF)).status_code == 403
            merged = await web.post(kitchen + '/merge', json=guest, headers=headers)
            assert merged.status_code == 200
            assert merged.json()['staple_ingredients'] == ['egg', 'tomato']
            assert merged.json()['servings'] == 4 and merged.json()['theme'] == 'dark'
            assert (await web.post(kitchen + '/merge', json=guest, headers=headers)).json() == merged.json()
    asyncio.run(verify())
