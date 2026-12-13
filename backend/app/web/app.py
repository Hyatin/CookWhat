"""CookWhat web application with a read-only recipe catalog and optional accounts."""
import asyncio
import json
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
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, selectinload
from starlette.exceptions import HTTPException as StarletteError

from backend.app.domain.ingredient_search import IngredientCatalog
from backend.app.domain.equipment_catalog import EquipmentCatalog
from backend.app.domain.localization import resolve_name
from backend.app.domain.models import Cuisine, Dish, Equipment, RecipeVariant, SeasoningProfile
from backend.app.domain.schemas import RecommendationRequest
from backend.app.recommendation.engine import RecommendationEngine
from . import contracts as api
from . import accounts, localized, photos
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
                app.state.cuisine_parents = {c.id: c.parent_id for c in cuisines}
                app.state.dish_cuisines = dict(session.query(Dish.id, Dish.cuisine_id).all())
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
                  debug=False, redirect_slashes=False)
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
        return {"id": identifier, "name": localized.label(app.state.catalog.label(identifier, locale), locale)}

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
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
    def index():
        options = "".join(
            f'<option value="{escape(key)}" data-zh="{escape(names["zh-CN"])}" '
            f'data-en="{escape(names["en"])}">{escape(names["zh-CN"])}</option>'
            for key, names in sorted(app.state.cuisines.items())
        )
        return HTMLResponse(template.replace("{{cuisine_options}}", options))

    @app.api_route("/api/v1/health", methods=["GET", "HEAD"])
    def health(session: Session = Depends(db)) -> api.Health:
        session.execute(text("select 1 from recipe_variants limit 1")).one()
        return {"status": "ok"}

    @app.api_route("/api/v1/ingredients/search", methods=["GET", "HEAD"])
    def search(q: Annotated[str, Param(max_length=128)] = "", locale: api.Locale = "zh-CN",
               ingredient_id: Annotated[str, Param(max_length=128)] | None = None) -> api.Search:
        if ingredient_id is not None:
            if ingredient_id in app.state.catalog.names:
                return {"status": "exact", "items": [ingredient(ingredient_id, locale)]}
            return {"status": "unknown", "items": []}
        result = app.state.catalog.search(q, locale)
        return {**result, "items": [ingredient(item["id"], locale) for item in result["items"]]}

    @app.api_route("/api/v1/cuisines", methods=["GET", "HEAD"])
    def cuisines(locale: api.Locale = "zh-CN") -> list[api.Item]:
        return [{"id": key, "name": labels[locale]} for key, labels in app.state.cuisines.items()]

    @app.api_route("/api/v1/equipment", methods=["GET", "HEAD"])
    def equipment(locale: api.Locale = "zh-CN") -> list[api.EquipmentChoice]:
        return app.state.tools.choices(locale)

    @app.api_route("/api/v1/seasoning-profiles", methods=["GET", "HEAD"])
    def profiles(locale: api.Locale = "zh-CN", session: Session = Depends(db)) -> list[api.Profile]:
        items = {"BASIC": [], "WELL_STOCKED": [], "CUSTOM": []}
        for row in session.query(SeasoningProfile).order_by(SeasoningProfile.ingredient_id):
            items[row.availability].append(ingredient(row.ingredient_id, locale))
        return [{"id": key, "ingredients": values} for key, values in items.items()]

    @app.post("/api/v1/recommendations")
    def recommend(query: api.Query, request: Request) -> api.Groups:
        requested = set(query.user_ingredients + query.staple_ingredients + query.custom_seasonings + query.excluded_ingredients + query.dietary_exclusions)
        if (requested.difference(app.state.catalog.names) or not app.state.tools.valid(query.user_equipment)
                or set(query.filter_cuisines).difference(app.state.cuisines)):
            raise HTTPException(422, "unknown_identifier")
        kitchen = saved_kitchen(request)
        if query.use_saved_kitchen and not kitchen:
            raise HTTPException(401, "sign_in_required")
        params = query.model_dump(exclude={"use_saved_kitchen", "filter_cuisines"})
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
                return {"can_cook_now": [], "add_few_ingredients": [], "related": []}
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
            return [card(d) for d in filtered[:limit]]

        def card(dish):
            v = dish.selected_variant
            def food(i):
                return ingredient(i, query.locale)
            missed = [dict(food(m.ingredient_id), role="CORE" if m.ingredient_id in v.missing_primary_ids else m.role)
                      for m in v.missing_ingredients]
            missed.extend(dict(food(m.ingredient_id), role="SEASONING") for m in v.missing_seasonings)
            return dict(dish_id=dish.dish_id, name=localized.label(dish.dish_name, query.locale), recipe_id=v.recipe_id,
                        cuisine=app.state.cuisines.get(app.state.dish_cuisines.get(dish.dish_id), {}).get(query.locale),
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
                "related": display(result.related, 20)}

    @app.api_route("/api/v1/recipes/{recipe_id}", methods=["GET", "HEAD"])
    def detail(recipe_id: int, request: Request, locale: api.Locale = "zh-CN", session: Session = Depends(db)) -> api.Detail:
        v = session.get(RecipeVariant, recipe_id)
        if not v or v.status != "active":
            raise HTTPException(404, "recipe_not_found")
        def translation(records, field):
            return localized.recipe_text(records, field, locale)

        name = localized.label(resolve_name(v.dish.names, locale, v.dish_id), locale)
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
        total, estimate = total_time(v, tip)
        kitchen = saved_kitchen(request)
        return dict(recipe_id=v.id, name=name, requested_servings=kitchen.servings if kitchen else None, variant=variant, cuisine=app.state.cuisines.get(v.dish.cuisine_id, {}).get(locale),
                    servings=v.servings, difficulty=v.difficulty, prep_minutes=v.prep_minutes,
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
                                license=v.source.license if v.source else None, url=v.source_url, revision=v.source_revision))

    def vision_status() -> api.VisionStatus:
        available = vision_available()
        service = app.state.photo_runner.service
        provider = service.model_id if service else ("yolo-world-v2-s" if vision_model and available else ("owlvit" if vision and available else None))
        return dict(available=available, provider=provider, experimental=True)

    if not vision_socket:
        app.get("/api/v1/vision/status")(vision_status)
    else:
        from .vision_gateway import gateway

        def vision_ingredient(request, identifier, locale):
            if identifier in request.app.state.catalog.names:
                return ingredient(identifier, locale)

        app.include_router(gateway(base, account_origin, vision_ingredient))

    @app.post("/api/v1/vision/recognize")
    async def photo(request: Request, locale: api.Locale = "zh-CN") -> api.Photo:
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
