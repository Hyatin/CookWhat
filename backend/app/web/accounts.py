"""CookWhat kitchen and favorites HTTP boundary."""
from hmac import compare_digest
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from backend.app.auth.store import COOKIE, SESSION_SECONDS
from backend.app.auth.site import request_account, ensure_site_account
from .contracts import IdList, Locale
from .localized import label

PREFIX = "/api/v1/account"
READ = {"session", "kitchen", "favorites", "options"}
WRITE = {"register", "login", "logout", "kitchen", "favorites", "kitchen/merge"}
KITCHEN_SCHEMA = """
CREATE TABLE IF NOT EXISTS cookwhat_kitchens (
    account_id TEXT PRIMARY KEY REFERENCES accounts(id) ON DELETE CASCADE, settings TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cookwhat_favorites (
    account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    recipe_id INTEGER NOT NULL, PRIMARY KEY(account_id, recipe_id)
);
"""


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Credentials(StrictModel):
    username: Annotated[str, Field(min_length=3, max_length=48, pattern=r"^[a-zA-Z0-9_.-]+$")]
    password: Annotated[str, Field(min_length=12, max_length=128)]


class Kitchen(StrictModel):
    staple_grains: IdList = []
    staple_ingredients: IdList = []
    seasoning_availability: Literal["BASIC", "WELL_STOCKED", "CUSTOM"] = "BASIC"
    custom_seasonings: IdList = []
    user_equipment: IdList = ["wok", "saucepan", "frying_pan"]
    servings: Annotated[int, Field(ge=1, le=24)] = 2
    cuisines: IdList = []
    difficulty: Literal["ANY", "EASY", "NORMAL", "ADVANCED"] = "ANY"
    preferred_minutes: Annotated[int, Field(ge=5, le=480)] | None = None
    seasoning_preference: Literal["NEUTRAL", "PREFER_FEWER"] = "NEUTRAL"
    locale: Locale = "zh-CN"
    theme: Literal["light", "dark", "system"] = "system"


class Favorite(StrictModel):
    recipe_id: Annotated[int, Field(gt=0, le=2**31-1)]
    saved: bool


def validate_origin(origin):
    parts = urlsplit(origin)
    if (parts.scheme not in {"https", "http"} or not parts.hostname or parts.path
            or parts.query or parts.fragment or parts.username or parts.password
            or (parts.scheme == "http" and parts.hostname not in {"127.0.0.1", "localhost", "::1"})):
        raise ValueError("Account origin must be an HTTPS origin or loopback HTTP origin")
    return parts.scheme == "https"


def router(base, origin, site_mode=False):
    from backend.app.domain.models import Dish, RecipeVariant
    from sqlalchemy.orm import Session, selectinload

    secure = validate_origin(origin)
    routes = APIRouter(prefix=PREFIX)
    cookie_path = base or "/"

    def csrf(request):
        if request.headers.get("origin") != origin or request.headers.get("x-cookwhat-csrf") != "1":
            raise HTTPException(403, "csrf_rejected")

    def current(request, required=True):
        account = request_account(request)
        if required and not account:
            raise HTTPException(401, "sign_in_required")
        return account

    def signed_write(request):
        csrf(request)
        account = current(request)
        expected = account["csrf"]
        if not compare_digest(request.headers.get("x-cookwhat-session", "").encode(), expected.encode()):
            raise HTTPException(403, "csrf_rejected")
        ensure_site_account(request.app.state, account["id"])
        return account["id"]

    def session_info(account):
        return {"username": account["username"], "csrf": account["csrf"]} if account else {"username": None}

    @routes.get("/session")
    def status(request: Request):
        return session_info(current(request, required=False))

    def enter(data, request, response, register):
        csrf(request)
        identity = request.app.state.identity
        username = data.username.lower()
        peer = request.client.host if request.client else "unknown"
        if not identity.limit("register" if register else "login", peer, username):
            raise HTTPException(429, "account_rate_limited")
        if not identity.hash_slots.acquire(blocking=False):
            raise HTTPException(503, "api_busy")
        try:
            account = identity.authenticate(username, data.password, register)
        finally:
            identity.hash_slots.release()
        if not account:
            raise HTTPException(409 if register else 401, "username_unavailable" if register else "invalid_credentials")
        token = identity.rotate(account["id"], request.cookies.get(COOKIE))
        response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, path=cookie_path,
                            httponly=True, secure=secure, samesite="lax")
        from backend.app.auth.store import digest
        return session_info({**account, "csrf": digest("csrf:" + token)})

    if not site_mode:
        @routes.post("/register", status_code=201)
        def register(data: Credentials, request: Request, response: Response):
            return enter(data, request, response, register=True)

        @routes.post("/login")
        def login(data: Credentials, request: Request, response: Response):
            return enter(data, request, response, register=False)

        @routes.post("/logout")
        def logout(request: Request, response: Response):
            signed_write(request)
            request.app.state.identity.revoke(request.cookies.get(COOKIE))
            response.delete_cookie(COOKIE, path=cookie_path, httponly=True, secure=secure, samesite="lax")
            return {"username": None}

    @routes.get("/kitchen")
    def kitchen(request: Request) -> Kitchen:
        account = current(request)
        state = request.app.state
        data = load_kitchen(state.identity, account["id"])
        return data.model_copy(update={"user_equipment": state.tools.selection(data.user_equipment)})

    @routes.get("/options")
    def options(request: Request, locale: Locale = "zh-CN"):
        account = current(request)
        state = request.app.state
        saved = load_kitchen(state.identity, account["id"])
        ids = sorted(set(saved.staple_grains + saved.staple_ingredients + saved.custom_seasonings))
        return {
            "ingredients": [{"id": i, "name": label(state.catalog.label(i, locale), locale)} for i in ids],
            "cuisines": [{"id": i, "name": labels[locale]} for i, labels in state.cuisines.items()],
        }

    @routes.post("/kitchen")
    def save_kitchen(data: Kitchen, request: Request, merge: bool = False) -> Kitchen:
        if merge:
            return merge_kitchen(data, request)
        account_id = signed_write(request)
        state = request.app.state
        foods = set(data.staple_grains + data.staple_ingredients + data.custom_seasonings)
        if (foods.difference(state.catalog.names) or not state.tools.valid(data.user_equipment)
                or set(data.cuisines).difference(state.cuisines)):
            raise HTTPException(422, "unknown_identifier")
        with state.identity.connect() as db:
            db.execute("""INSERT INTO cookwhat_kitchens VALUES (?, ?)
                       ON CONFLICT(account_id) DO UPDATE SET settings=excluded.settings""",
                       (account_id, data.model_dump_json()))
        return data

    @routes.post("/kitchen/merge")
    def merge_kitchen(data: Kitchen, request: Request) -> Kitchen:
        account_id = signed_write(request)
        state = request.app.state
        foods = set(data.staple_grains + data.staple_ingredients + data.custom_seasonings)
        if (foods.difference(state.catalog.names) or not state.tools.valid(data.user_equipment)
                or set(data.cuisines).difference(state.cuisines)):
            raise HTTPException(422, "unknown_identifier")
        with state.identity.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT settings FROM cookwhat_kitchens WHERE account_id = ?", (account_id,)).fetchone()
            saved = Kitchen.model_validate_json(row["settings"]) if row else data.model_copy(deep=True)
            for field in ("staple_grains", "staple_ingredients", "custom_seasonings", "user_equipment", "cuisines"):
                combined = list(dict.fromkeys(getattr(saved, field) + getattr(data, field)))
                if len(combined) > 128:
                    raise HTTPException(422, "invalid_request")
                setattr(saved, field, combined)
            db.execute("INSERT INTO cookwhat_kitchens VALUES (?, ?) ON CONFLICT(account_id) DO UPDATE SET settings=excluded.settings",
                       (account_id, saved.model_dump_json()))
        return saved

    @routes.get("/favorites")
    def favorites(request: Request, locale: Locale = "zh-CN"):
        from backend.app.domain.localization import resolve_name

        account = current(request)
        with request.app.state.identity.connect() as db:
            ids = [row[0] for row in db.execute("SELECT recipe_id FROM cookwhat_favorites WHERE account_id = ? ORDER BY recipe_id",
                                              (account["id"],))]
        with Session(request.app.state.engine) as recipes:
            variants = recipes.query(RecipeVariant).options(
                selectinload(RecipeVariant.dish).selectinload(Dish.names)
            ).filter(
                RecipeVariant.id.in_(ids), RecipeVariant.status == "active").order_by(RecipeVariant.id)
            return [{"recipe_id": v.id, "name": (resolve_name(v.dish.names, locale, v.dish_id) if v.id in request.app.state.frozen_ids else label(resolve_name(v.dish.names, locale, v.dish_id), locale))} for v in variants]

    @routes.post("/favorites")
    def favorite(data: Favorite, request: Request):

        account_id = signed_write(request)
        if data.saved:
            with Session(request.app.state.engine) as recipes:
                variant = recipes.get(RecipeVariant, data.recipe_id)
                if not variant or variant.status != "active":
                    raise HTTPException(404, "recipe_not_found")
        with request.app.state.identity.connect() as db:
            if data.saved:
                db.execute("INSERT INTO cookwhat_favorites VALUES (?, ?) ON CONFLICT DO NOTHING",
                           (account_id, data.recipe_id))
            else:
                db.execute("DELETE FROM cookwhat_favorites WHERE account_id = ? AND recipe_id = ?",
                           (account_id, data.recipe_id))
        return data

    return routes


def load_kitchen(identity, account_id):
    with identity.connect() as db:
        row = db.execute("SELECT settings FROM cookwhat_kitchens WHERE account_id = ?", (account_id,)).fetchone()
    return Kitchen.model_validate_json(row["settings"]) if row else Kitchen()
