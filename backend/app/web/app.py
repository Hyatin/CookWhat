"""CookWhat web application with a read-only recipe catalog and optional accounts."""
import asyncio
import json
import logging
import os
from dataclasses import asdict
from contextlib import asynccontextmanager
from html import escape
from pathlib import Path
from typing import Annotated

from backend.app.auth.store import IdentityStore
from backend.app.auth.site import request_account

from fastapi import Depends, FastAPI, HTTPException, Query as Param, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, selectinload
from starlette.exceptions import HTTPException as StarletteError

from backend.app.domain.ingredient_search import IngredientCatalog
from backend.app.domain.equipment_catalog import EquipmentCatalog
from backend.app.domain.localization import resolve_name
from backend.app.domain.models import Cuisine, Dish, Equipment, RecipeIngredient, RecipeStep, RecipeVariant, SeasoningProfile, Substitution
from backend.app.domain.schemas import RecommendationRequest
from backend.app.recommendation.engine import RecommendationEngine
from backend.app.recommendation.dietary import load_composition_evidence
from pydantic import ValidationError
from . import contracts as api
from . import accounts, localized, photos
from .private_catalog import allowed
from .boundary import PublicBoundary, normalize_base

ROOT = Path(__file__).resolve().parents[3]
STATIC = Path(__file__).with_name("static")
CANDIDATE = ROOT / "data/candidates/sprint01-r2/cookwhat.db"


def problem(code, status):
    return JSONResponse({"error": {"code": code}}, status_code=status)


def create_app(database: Path = CANDIDATE, vision: bool = False, vision_factory=None, base_path="", public=False, vision_model=None,
               user_database: Path | None = None, account_origin: str | None = None, site_key: str | None = None,
               vision_socket: str | None = None):
    base = normalize_base(base_path)
    if site_key is not None and (len(site_key) < 32 or not user_database):
        raise ValueError("Site authentication requires a user database and a strong bridge key")
    if public and user_database and not site_key:
        raise ValueError("Public mode requires the Mainweb identity bridge")
    public = public or bool(base)
    if user_database and not account_origin:
        raise ValueError("COOKWHAT_ACCOUNT_ORIGIN is required with COOKWHAT_USER_DB")
    if user_database and (user_database.resolve() == database.resolve()
                          or (user_database.exists() and database.exists() and user_database.samefile(database))):
        raise ValueError("User and recipe databases must be separate files")
    factory = vision_factory or photos.owlvit_service
    if vision_model and vision_factory is None:
        def factory():
            return photos.yolo_world_service(vision_model)

    def vision_available():
        if public:
            return False
        if vision_factory is not None:
            return True
        return photos.yolo_ready(vision_model) if vision_model else photos.ready(vision)

    @asynccontextmanager
    async def lifespan(app):
        if not database.is_file():
            raise RuntimeError("Recipe database unavailable; build or select the candidate database.")
        engine = create_engine(f"sqlite:///{database.resolve().as_uri()}?mode=ro&uri=true")
        app.state.engine = engine
        try:
            with Session(engine) as session:
                app.state.catalog = IngredientCatalog(session)
                app.state.recommendations = RecommendationEngine.from_readonly_catalog(session)
                app.state.tools = EquipmentCatalog(
                    session.query(Equipment).options(selectinload(Equipment.names)).all()
                )
                cuisines = session.query(Cuisine).options(selectinload(Cuisine.names)).all()
                app.state.cuisines = {
                    c.id: {loc: resolve_name(c.names, loc, c.id) for loc in ("en", "zh-CN")}
                    for c in cuisines
                }
                if "unknown" in app.state.cuisines:
                    app.state.cuisines["unknown"] = {"zh-CN": "未分类", "en": "Unclassified"}
                app.state.cuisine_parents = {c.id: c.parent_id for c in cuisines}
                app.state.dish_cuisines = dict(session.query(Dish.id, Dish.cuisine_id).all())
                app.state.active_minutes = dict(session.query(RecipeVariant.id, RecipeVariant.active_minutes).all())
                app.state.dish_images = {}
                app.state.frozen_ids = frozenset()
                app.state.frozen_times = {}
                app.state.original_locales = {}
                app.state.private_images = {}
                app.state.categories = {}
                app.state.owner_ids = frozenset(os.getenv("COOKWHAT_PRIVATE_ACCOUNT_IDS", "").split(","))
                if inspect(session.connection()).has_table("phase_ii_frozen_recipe"):
                    app.state.frozen_times = dict(session.execute(text("SELECT recipe_id,total_minutes FROM phase_ii_frozen_recipe")).all())
                    app.state.frozen_ids = frozenset(app.state.frozen_times)
                    app.state.original_locales = dict(session.execute(text("SELECT recipe_id,original_locale FROM phase_ii_frozen_recipe")).all())
                    app.state.private_images = {r[0]: (r[1],r[2]) for r in session.execute(text("SELECT i.recipe_id,i.digest,i.source_url FROM phase_ii_frozen_image i JOIN recipe_variants v ON v.id=i.recipe_id WHERE v.status='active'"))}
                    app.state.categories = dict(session.execute(text("SELECT dish_id,category FROM phase_ii_dish_category")).all())
                app.state.functional_tags = {}
                tables = inspect(session.connection())
                app.state.has_reviewed_content = tables.has_table("phase_ii_recipe_content")
                app.state.allergen_evidence, _ = load_composition_evidence()
                if tables.has_table("phase_ii_dish_images"):
                    for row in session.execute(text("SELECT dish_id,thumbnail,detail,source_url,author,license,attribution FROM phase_ii_dish_images WHERE status='approved'")).mappings():
                        if all(row[field].startswith("/static/dishes/") and ".." not in row[field] for field in ("thumbnail", "detail")):
                            image = {key: value for key, value in row.items() if key != "dish_id"}
                            image.update(thumbnail=base + row["thumbnail"], detail=base + row["detail"])
                            app.state.dish_images[row["dish_id"]] = api.DishImage.model_validate(image)
                if tables.has_table("phase_ii_dish_tags") and tables.has_table("phase_ii_functional_tags"):
                    for row in session.execute(text("SELECT dish_id,id,name_zh,name_en FROM phase_ii_dish_tags JOIN phase_ii_functional_tags ON tag_id=id")).mappings():
                        app.state.functional_tags.setdefault(row["dish_id"], []).append(row)
            app.state.site_key = site_key
            app.state.identity = IdentityStore(user_database, accounts.KITCHEN_SCHEMA, local_auth=not site_key) if user_database else None
            app.state.photo_lock = asyncio.Lock()
            app.state.photo_runner = photos.PhotoRunner(factory)
            if vision_socket:
                import httpx

                transport = httpx.AsyncHTTPTransport(uds=vision_socket,
                    limits=httpx.Limits(max_connections=12, max_keepalive_connections=4))
                async with httpx.AsyncClient(base_url="http://vision", transport=transport,
                                             timeout=24, trust_env=False) as client:
                    app.state.vision_client = client
                    yield
            else:
                yield
        finally:
            engine.dispose()

    app = FastAPI(title="CookWhat", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None,
                  debug=False, redirect_slashes=False, telemetry={"tracing": False, "metrics": False, "logs": False})
    template = (STATIC.parent / "index.html").read_text().replace("{{base_path}}", base).replace("{{home_url}}", "/" if base else "https://hyatin.com/")
    if user_database:
        app.include_router(accounts.router(base, account_origin, site_mode=bool(site_key)))

    def saved_kitchen(request):
        identity = app.state.identity
        account = request_account(request)
        return accounts.load_kitchen(identity, account["id"]) if account else None

    def db():
        with Session(app.state.engine) as session:
            yield session

    def ingredient(identifier, locale):
        value = app.state.catalog.label(identifier, locale)
        return {"id": identifier, "name": value if identifier.startswith(("flash:", "phase2:")) and value != identifier else localized.label(value, locale)}

    def recipe_image(request, recipe_id, dish_id):
        if allowed(request) and recipe_id in app.state.private_images:
            digest, url = app.state.private_images[recipe_id]
            path = base + f"/api/v1/recipes/{recipe_id}?image="
            return api.DishImage(thumbnail=path+"480", detail=path+"960", source_url=url or "", author="Unverified", license="Private use; rights unverified", attribution="Original source image")
        if dish_id in app.state.dish_images:
            return app.state.dish_images[dish_id]
        path = base + "/static/illustrations/" + app.state.categories.get(dish_id,"plate") + ".svg"
        return api.DishImage(thumbnail=path,detail=path,source_url="",author="CookWhat",license="",attribution="通用分类插画 / Category illustration")

    @app.get("/api/v1/recipes/{recipe_id}/image/{width}")
    def private_image(recipe_id: int, width: int, request: Request):
        import re
        if not allowed(request) or width not in (480,960) or recipe_id not in app.state.private_images:
            raise HTTPException(404,"not_found")
        digest, _ = app.state.private_images[recipe_id]
        if not re.fullmatch(r"[a-f0-9]{64}", digest):
            raise HTTPException(404,"not_found")
        root = Path(os.getenv("COOKWHAT_PRIVATE_IMAGE_ROOT", str(database.parent / "private-assets")))
        path = root / digest / f"{width}.webp"
        if not path.is_file():
            path = Path(os.getenv("COOKWHAT_PRIVATE_LEGACY_IMAGE_ROOT", str(root.parent / "private-legacy-assets"))) / digest / f"{width}.webp"
        if not path.is_file():
            raise HTTPException(404,"not_found")
        return FileResponse(path,media_type="image/webp",headers={"Cache-Control":"private, no-store"})

    def functional_tags(dish_id, locale):
        return [{"id": row["id"], "name": row["name_zh" if locale == "zh-CN" else "name_en"]}
                for row in app.state.functional_tags.get(dish_id, ())]

    def tool(identifier, locale):
        return {"id": identifier, "name": app.state.tools.label(identifier, locale)}

    @app.exception_handler(StarletteError)
    async def http_error(request, exc):
        code = exc.detail if isinstance(exc, HTTPException) else "route_error"
        return problem(code, exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        return problem("invalid_request", 422)

    @app.exception_handler(Exception)
    async def internal_error(request, exc):
        return problem("internal_error", 500)

    @app.middleware("http")
    async def headers(request: Request, call_next):
        # Bound JSON before FastAPI materializes/validates it, including chunked requests.
        if request.method == "POST" and (request.url.path == "/api/v1/recommendations"
                                         or request.url.path.startswith(accounts.PREFIX + "/")):
            try:
                request._body = await asyncio.wait_for(photos.read_limited(request, 32 * 1024), 5)
            except TimeoutError:
                return problem("upload_timeout", 408)
            except HTTPException as exc:
                return problem(exc.detail, exc.status_code)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' blob: data:; object-src 'none'; frame-ancestors 'none'"
        cache = "no-store"
        if response.status_code in (200, 304) and request.url.path.startswith(
            ("/static/dishes/", "/static/illustrations/", "/static/fonts/")
        ):
            cache = "public, max-age=86400"
        response.headers["Cache-Control"] = cache
        return response

    @app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
    def index():
        options = "".join(
            f'<option value="{escape(key)}" data-zh="{escape(names["zh-CN"])}" '
            f'data-en="{escape(names["en"])}">{escape(names["zh-CN"])}</option>'
            for key, names in sorted(app.state.cuisines.items(), key=lambda item: (item[0] == "unknown", item[0] not in {"chinese", "italian", "french", "japanese", "korean", "indian", "thai", "american"}, item[0]))
        )
        return HTMLResponse(template.replace("{{cuisine_options}}", options))

    @app.api_route("/api/v1/health", methods=["GET", "HEAD"])
    def health(session: Session = Depends(db)) -> api.Health:
        session.execute(text("select 1 from recipe_variants limit 1")).one()
        return api.Health(status="ok")

    @app.api_route("/api/v1/ingredients/search", methods=["GET", "HEAD"], response_model=api.Search)
    def search(q: Annotated[str, Param(max_length=128)] = "", locale: api.Locale = "zh-CN",
               ingredient_id: Annotated[str, Param(max_length=128)] | None = None) -> dict:
        if ingredient_id is not None:
            if ingredient_id in app.state.catalog.names:
                return {"status": "exact", "items": [ingredient(ingredient_id, locale)]}
            return {"status": "unknown", "items": []}
        result = app.state.catalog.search(q, locale)
        return {**result, "items": [ingredient(item["id"], locale) for item in result["items"]]}

    @app.api_route("/api/v1/cuisines", methods=["GET", "HEAD"], response_model=list[api.CuisineChoice])
    def cuisines(locale: api.Locale = "zh-CN") -> list[dict]:
        return [{"id": key, "name": labels[locale], "names": labels,
                 "parent": app.state.cuisine_parents[key]} for key, labels in app.state.cuisines.items()]

    @app.api_route("/api/v1/equipment", methods=["GET", "HEAD"])
    def equipment(locale: api.Locale = "zh-CN") -> list[api.EquipmentChoice]:
        return app.state.tools.choices(locale)

    @app.api_route("/api/v1/seasoning-profiles", methods=["GET", "HEAD"], response_model=list[api.Profile])
    def profiles(locale: api.Locale = "zh-CN", session: Session = Depends(db)) -> list[dict]:
        items: dict[str, list[dict]] = {"BASIC": [], "WELL_STOCKED": [], "CUSTOM": []}
        for row in session.query(SeasoningProfile).order_by(SeasoningProfile.ingredient_id):
            items[row.availability].append(ingredient(row.ingredient_id, locale))
        return [{"id": key, "ingredients": values} for key, values in items.items()]

    @app.post("/api/v1/recommendations", response_model=api.PagedGroups | api.Groups)
    def recommend(query: api.Query, request: Request) -> dict:
        requested = set(query.user_ingredients + query.staple_ingredients + query.custom_seasonings + query.excluded_ingredients + query.dietary_exclusions)
        if (requested.difference(app.state.catalog.names) or not app.state.tools.valid(query.user_equipment)
                or set(query.filter_cuisines).difference(app.state.cuisines)):
            raise HTTPException(422, "unknown_identifier")
        # Older clients omit the flag and expect their saved defaults.
        use_saved = query.use_saved_kitchen or "use_saved_kitchen" not in query.model_fields_set
        kitchen = saved_kitchen(request) if use_saved else None
        if query.use_saved_kitchen and not kitchen:
            raise HTTPException(401, "sign_in_required")
        params = query.model_dump(exclude={"use_saved_kitchen", "filter_cuisines", "sort_by", "offset", "limit"})
        if kitchen:
            params.update(
                staple_ingredients=list(set(kitchen.staple_grains + kitchen.staple_ingredients) & app.state.catalog.names.keys()),
                custom_seasonings=list(set(kitchen.custom_seasonings) & app.state.catalog.names.keys()),
                user_equipment=kitchen.user_equipment,
                seasoning_availability=kitchen.seasoning_availability,
                seasoning_preference=kitchen.seasoning_preference,
            )
        params["user_equipment"] = app.state.tools.expand(params["user_equipment"])
        def matches_cuisine(dish_id, ids):
            cuisine = app.state.dish_cuisines.get(dish_id)
            seen = set()
            while cuisine and cuisine not in seen:
                if cuisine in ids:
                    return True
                seen.add(cuisine)
                cuisine = app.state.cuisine_parents.get(cuisine)
            return False

        if query.filter_cuisines:
            params["filter_cuisines"] = frozenset(
                dish for dish in app.state.dish_cuisines if matches_cuisine(dish, query.filter_cuisines)
            )
            if not params["filter_cuisines"]:
                return {"can_cook_now": [], "add_few_ingredients": [], "related": [], **({"totals": {"can_cook_now": 0, "add_few_ingredients": 0, "related": 0}} if query.limit is not None or query.offset else {})}
        result = app.state.recommendations.recommend(RecommendationRequest(**params), include_unavailable=False,
                                                     include_related=True)

        def preference(dish):
            variant = dish.selected_variant
            return (
                variant.component,
                -variant.primary_matches,
                variant.primary_missing,
                -variant.exact_primary_matches,
                variant.ordinary_missing,
                bool(kitchen.cuisines) and not matches_cuisine(dish.dish_id, kitchen.cuisines),
                kitchen.difficulty != "ANY" and variant.difficulty != kitchen.difficulty,
                kitchen.preferred_minutes is not None
                and (variant.total_minutes is None or variant.total_minutes > kitchen.preferred_minutes),
            )

        def display(dishes, limit=None):
            filtered = list(dishes)
            if kitchen and (kitchen.cuisines or kitchen.difficulty != "ANY" or kitchen.preferred_minutes):
                filtered.sort(key=preference)
            if query.sort_by == "missing_count":
                filtered.sort(key=lambda dish: len(dish.selected_variant.missing_ingredients) + len(dish.selected_variant.missing_seasonings))
            elif query.sort_by in {"total_minutes", "total_minutes_desc", "active_minutes"}:
                def time_key(dish):
                    variant = dish.selected_variant
                    value = (variant.total_minutes if query.sort_by != "active_minutes"
                             else app.state.active_minutes.get(variant.recipe_id))
                    return value is None, -(value or 0) if query.sort_by == "total_minutes_desc" else (value or 0)
                filtered.sort(key=time_key)
            size = query.limit if query.limit is not None else (limit or 24)
            end = query.offset + size if size is not None else None
            return [card(d) for d in filtered[query.offset:end]]

        def card(dish):
            v = dish.selected_variant
            def food(i):
                return ingredient(i, query.locale)
            missed = [dict(food(m.ingredient_id), role="CORE" if m.ingredient_id in v.missing_primary_ids else m.role)
                      for m in v.missing_ingredients]
            missed.extend(dict(food(m.ingredient_id), role="SEASONING") for m in v.missing_seasonings)
            return dict(original_locale=app.state.original_locales.get(v.recipe_id),dish_id=dish.dish_id, name=dish.dish_name if v.recipe_id in app.state.frozen_ids else localized.label(dish.dish_name, query.locale), recipe_id=v.recipe_id,
                        cuisine=app.state.cuisines.get(app.state.dish_cuisines.get(dish.dish_id), {}).get(query.locale),
                        cuisine_id=app.state.dish_cuisines.get(dish.dish_id), active_minutes=app.state.active_minutes.get(v.recipe_id),
                        image=recipe_image(request, v.recipe_id, dish.dish_id), functional_tags=functional_tags(dish.dish_id, query.locale),
                        difficulty=v.difficulty, total_minutes=v.total_minutes, estimated_minutes=v.estimated_minutes, seasoning_count=v.seasoning_count,
                        missing_weight=v.missing_weight, missing=missed,
                        used_selected=[food(i) for i in v.used_selected_ids],
                        supporting_selected=[food(i) for i in v.supporting_selected_ids],
                        allergen_status="unverified" if query.dietary_exclusions else None,
                        confirm_ingredients=[food(i) for i in v.confirm_ingredient_ids],
                        equipment_groups=[dict(options=[tool(i, query.locale) for i in g.required_ids],
                                               satisfied=g.satisfied) for g in v.equipment_results],
                        substitutions=[dict(required=food(s.matched_by), available=food(s.ingredient_id),
                                            quality=s.substitution_quality) for s in v.substitutions])
        return {"can_cook_now": display(result.can_cook_now),
                "add_few_ingredients": display(result.add_few_ingredients),
                "related": display(result.related, 20),
                **({"totals": {key: len(getattr(result, key)) for key in ("can_cook_now", "add_few_ingredients", "related")}}
                   if query.limit is not None or query.offset else {})}

    @app.api_route("/api/v1/recipes/{recipe_id}", methods=["GET", "HEAD"], response_model=api.Detail)
    def detail(recipe_id: int, request: Request, locale: api.Locale = "zh-CN", image: int | None = None, session: Session = Depends(db)) -> dict | FileResponse:
        if image is not None:
            return private_image(recipe_id, image, request)
        if not 0 < recipe_id <= 2**63 - 1:
            raise HTTPException(404, "recipe_not_found")
        v = session.get(RecipeVariant, recipe_id, options=(
            selectinload(RecipeVariant.steps).selectinload(RecipeStep.texts),
            selectinload(RecipeVariant.recipe_ingredients).selectinload(RecipeIngredient.texts),
        ))
        if not v or v.status != "active":
            raise HTTPException(404, "recipe_not_found")
        def translation(records, field):
            if recipe_id in app.state.frozen_ids:
                return next((getattr(row, field) for row in records if row.locale == locale and getattr(row, field)), None) or next((getattr(row, field) for row in records if getattr(row, field)), None)
            return localized.recipe_text(records, field, locale)

        name = resolve_name(v.dish.names, locale, v.dish_id) if recipe_id in app.state.frozen_ids else localized.label(resolve_name(v.dish.names, locale, v.dish_id), locale)
        fallback_variant = localized.VARIANT_LABELS.get(v.variant_type, ("菜谱版本", "Recipe version"))[locale == "en"]
        variant = localized.label(resolve_name(v.names, locale, ""), locale, fallback_variant)
        steps = sorted(v.steps, key=lambda x: x.step_number)
        attribution = v.source.attribution if v.source else {
            "zh-CN": "继承的种子配方，原始来源和许可未记录。",
            "en": "Inherited seed recipe. The original source and license were not recorded.",
        }[locale]
        if locale == "en" and attribution == "HowToCook (程序员做饭指南) by Anduin2017":
            attribution = "HowToCook (A Programmer’s Guide to Cooking) by Anduin2017"
        from backend.app.recommendation.timing import total_time
        tip = next((t.tips for t in steps[0].texts if t.locale == "en"), None) if steps else None
        total, estimate = (app.state.frozen_times[recipe_id], None) if recipe_id in app.state.frozen_times else total_time(v, tip)
        kitchen = saved_kitchen(request)
        content = api.ReviewedRecipeContent()
        if app.state.has_reviewed_content:
            raw = session.execute(text("SELECT content_json FROM phase_ii_recipe_content WHERE recipe_id=:recipe_id AND status='approved'"), {"recipe_id": v.id}).scalar_one_or_none()
            if raw is not None:
                try:
                    content = api.ReviewedRecipeContent.model_validate_json(raw)
                except ValidationError:
                    logging.getLogger(__name__).warning("Invalid reviewed content for recipe %d", v.id)
        required_ids = {row.ingredient_id for row in v.recipe_ingredients}
        description = content.description.get(locale)
        if not description:
            try:
                description = session.execute(text(
                    "SELECT description FROM recipe_descriptions WHERE recipe_id=:rid AND locale=:loc"
                ), {"rid": v.id, "loc": locale}).scalar_one_or_none() or session.execute(text(
                    "SELECT description FROM recipe_descriptions WHERE recipe_id=:rid ORDER BY locale LIMIT 1"
                ), {"rid": v.id}).scalar_one_or_none()
            except OperationalError:
                description = None  # 1.4.3 databases have no recipe_descriptions table
        known_allergens = sorted(set().union(*(app.state.allergen_evidence.get(identifier, ()) for identifier in required_ids)))
        swaps = session.query(Substitution).filter(Substitution.from_ingredient_id.in_(required_ids),
                    Substitution.quality.in_(("EQUIVALENT", "GOOD")), Substitution.context.is_(None)).order_by(Substitution.from_ingredient_id, Substitution.to_ingredient_id).all()
        return dict(original_locale=app.state.original_locales.get(v.id),recipe_id=v.id, name=name, requested_servings=kitchen.servings if kitchen else None, variant=variant, cuisine=app.state.cuisines.get(v.dish.cuisine_id, {}).get(locale),
                    servings=v.servings, difficulty=v.difficulty, prep_minutes=v.prep_minutes,
                    cuisine_id=v.dish.cuisine_id, active_minutes=v.active_minutes,
                    image=recipe_image(request, v.id, v.dish_id), functional_tags=functional_tags(v.dish_id, locale),
                    description=description, food_safety_notes=content.food_safety_notes.get(locale, []),
                    cooking_tips=content.cooking_tips.get(locale, []), known_allergen_groups=known_allergens,
                    substitutions=[dict(required=ingredient(s.from_ingredient_id, locale), available=ingredient(s.to_ingredient_id, locale), quality=s.quality, ratio=s.ratio) for s in swaps],
                    cook_minutes=v.cook_minutes, total_minutes=total, estimated_minutes=estimate,
                    ingredients=[dict(ingredient(i.ingredient_id, locale), role=i.role, quantity=i.quantity,
                                      unit=i.unit, quantity_text=translation(i.texts, "quantity_text"),
                                      notes=translation(i.texts, "notes"))
                                 for i in sorted(v.recipe_ingredients, key=lambda x:x.sort_order)],
                    steps=[translation(step.texts, "instruction") or "" for step in steps],
                    step_tips=[translation(step.texts, "tips") for step in steps],
                    equipment=[dict(tool(e.equipment_id, locale), relation=e.relation, group=e.requirement_group)
                               for e in v.recipe_equipment],
                    source=dict(name=v.source.name if v.source else "CookWhat", attribution=attribution,
                                license=v.source.license if v.source else None, url=v.source_url, revision=v.source_revision,
                                source_path=v.source_path, content_hash=v.source_content_hash))

    def vision_status() -> api.VisionStatus:
        available = vision_available()
        service = app.state.photo_runner.service
        provider = service.model_id if service else ("yolo-world-v2-s" if vision_model and available else ("owlvit" if vision and available else None))
        return api.VisionStatus(available=available, provider=provider, experimental=True)

    if not vision_socket:
        app.get("/api/v1/vision/status")(vision_status)
    else:
        from .vision_gateway import gateway

        def vision_ingredient(request, identifier, locale):
            if identifier in request.app.state.catalog.names:
                return ingredient(identifier, locale)

        app.include_router(gateway(base, account_origin, vision_ingredient))

    @app.post("/api/v1/vision/recognize", response_model=api.Photo)
    async def photo(request: Request, locale: api.Locale = "zh-CN") -> dict:
        if not vision_available():
            raise HTTPException(503, "vision_unavailable")
        lock = app.state.photo_lock
        if lock.locked() or app.state.photo_runner.busy:
            raise HTTPException(429, "vision_busy")
        async with lock:
            try:
                raw = await asyncio.wait_for(photos.read_limited(request, photos.MAX_BYTES), 20)
            except TimeoutError:
                raise HTTPException(408, "upload_timeout") from None
            result = await app.state.photo_runner.recognize(raw)
        detections = []
        for det in asdict(result)["detections"]:
            candidates = [dict(ingredient(c["ingredient_id"], locale), confidence=c["confidence"])
                          for c in det["candidates"] if c["ingredient_id"] in app.state.catalog.names]
            detections.append(dict(bbox=det["bbox"], candidates=candidates,
                                   status=det["status"] if candidates else "UNKNOWN"))
        return dict(provider=result.model_id, experimental=True, detections=detections)

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    app.add_middleware(PublicBoundary, base=base, public=public, account_routes=bool(user_database),
                       vision_routes=bool(vision_socket))
    return app


app = create_app(Path(os.getenv("COOKWHAT_RECIPE_DB", CANDIDATE)), os.getenv("COOKWHAT_VISION") == "owlvit",
                 base_path=os.getenv("COOKWHAT_BASE_PATH", ""),
                 public=os.getenv("COOKWHAT_PUBLIC") == "1",
                 user_database=Path(os.environ["COOKWHAT_USER_DB"]) if os.getenv("COOKWHAT_USER_DB") else None,
                 account_origin=os.getenv("COOKWHAT_ACCOUNT_ORIGIN"),
                 site_key=os.getenv("COOKWHAT_SITE_KEY"),
                 vision_socket=os.getenv("COOKWHAT_VISION_SOCKET"),
                 vision_model=os.getenv("COOKWHAT_YOLO_WORLD_ONNX") if os.getenv("COOKWHAT_VISION") == "yolo-world" else None)
