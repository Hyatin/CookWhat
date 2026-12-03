"""Anonymous local Web application backed by an explicitly selected read-only SQLite DB."""
import asyncio
import json
import os
from dataclasses import asdict
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query as Param, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, selectinload
from starlette.exceptions import HTTPException as StarletteError

from backend.app.domain.ingredient_search import IngredientCatalog
from backend.app.domain.localization import resolve_name
from backend.app.domain.models import Equipment, RecipeVariant, SeasoningProfile
from backend.app.domain.schemas import RecommendationRequest
from backend.app.recommendation.engine import RecommendationEngine
from . import contracts as api
from . import photos
from .boundary import PublicBoundary, normalize_base

ROOT = Path(__file__).resolve().parents[3]
STATIC = Path(__file__).with_name("static")
CANDIDATE = ROOT / "data/candidates/sprint01-r2/cookwhat.db"


def problem(code, status):
    return JSONResponse({"error": {"code": code}}, status_code=status)


def create_app(database: Path = CANDIDATE, vision: bool = False, vision_factory=None, base_path="", public=False, vision_model=None):
    base = normalize_base(base_path)
    public = public or bool(base)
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
                app.state.tools = {
                    eq.id: {loc: resolve_name(eq.names, loc, eq.id) for loc in ("en", "zh-CN")}
                    for eq in session.query(Equipment).options(selectinload(Equipment.names))
                }
            app.state.photo_lock = asyncio.Lock()
            app.state.photo_runner = photos.PhotoRunner(factory)
            yield
        finally:
            engine.dispose()

    app = FastAPI(title="CookWhat", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None,
                  debug=False, redirect_slashes=False)
    template = (STATIC.parent / "index.html").read_text().replace("{{base_path}}", base).replace("{{home_url}}", "/" if base else "https://hyatin.com/")
    def db():
        with Session(app.state.engine) as session:
            yield session

    def ingredient(identifier, locale):
        return {"id": identifier, "name": app.state.catalog.label(identifier, locale)}

    def tool(identifier, locale):
        return {"id": identifier, "name": app.state.tools[identifier][locale]}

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
        if request.method == "POST" and request.url.path == "/api/v1/recommendations":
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
        return HTMLResponse(template)

    @app.api_route("/api/v1/health", methods=["GET", "HEAD"])
    def health(session: Session = Depends(db)) -> api.Health:
        session.execute(text("select 1 from recipe_variants limit 1")).one()
        return {"status": "ok"}

    @app.api_route("/api/v1/ingredients/search", methods=["GET", "HEAD"])
    def search(q: Annotated[str, Param(max_length=128)] = "", locale: api.Locale = "zh-CN") -> api.Search:
        return app.state.catalog.search(q, locale)

    @app.api_route("/api/v1/equipment", methods=["GET", "HEAD"])
    def equipment(locale: api.Locale = "zh-CN") -> list[api.Item]:
        return [tool(i, locale) for i in sorted(app.state.tools)]

    @app.api_route("/api/v1/seasoning-profiles", methods=["GET", "HEAD"])
    def profiles(locale: api.Locale = "zh-CN", session: Session = Depends(db)) -> list[api.Profile]:
        items = {"BASIC": [], "WELL_STOCKED": [], "CUSTOM": []}
        for row in session.query(SeasoningProfile).order_by(SeasoningProfile.ingredient_id):
            items[row.availability].append(ingredient(row.ingredient_id, locale))
        return [{"id": key, "ingredients": values} for key, values in items.items()]

    @app.post("/api/v1/recommendations")
    def recommend(query: api.Query, session: Session = Depends(db)) -> api.Groups:
        requested = set(query.user_ingredients + query.staple_ingredients + query.custom_seasonings + query.excluded_ingredients)
        if requested.difference(app.state.catalog.names) or set(query.user_equipment).difference(app.state.tools):
            raise HTTPException(422, "unknown_identifier")
        result = RecommendationEngine(session).recommend(RecommendationRequest(**query.model_dump()))
        def card(dish):
            v = dish.selected_variant
            def food(i):
                return ingredient(i, query.locale)
            missed = [dict(food(m.ingredient_id), role=m.role) for m in v.missing_ingredients]
            missed.extend(dict(food(m.ingredient_id), role="SEASONING") for m in v.missing_seasonings)
            return dict(dish_id=dish.dish_id, name=dish.dish_name, recipe_id=v.recipe_id,
                        difficulty=v.difficulty, total_minutes=v.total_minutes, seasoning_count=v.seasoning_count,
                        missing_weight=v.missing_weight, missing=missed,
                        equipment_groups=[dict(options=[tool(i, query.locale) for i in g.required_ids],
                                               satisfied=g.satisfied) for g in v.equipment_results],
                        substitutions=[dict(required=food(s.matched_by), available=food(s.ingredient_id),
                                            quality=s.substitution_quality) for s in v.substitutions])
        return {"can_cook_now": [card(d) for d in result.can_cook_now],
                "add_few_ingredients": [card(d) for d in result.add_few_ingredients]}

    @app.api_route("/api/v1/recipes/{recipe_id}", methods=["GET", "HEAD"])
    def detail(recipe_id: int, locale: api.Locale = "zh-CN", session: Session = Depends(db)) -> api.Detail:
        v = session.get(RecipeVariant, recipe_id)
        if not v or v.status != "active":
            raise HTTPException(404, "recipe_not_found")
        def translation(records, field):
            for loc in (locale, "zh-CN"):
                for entry in records:
                    if entry.locale == loc and getattr(entry, field):
                        return getattr(entry, field)
            return None
        name = resolve_name(v.dish.names, locale, v.dish_id)
        total = None if v.prep_minutes is None or v.cook_minutes is None else v.prep_minutes + v.cook_minutes
        return dict(recipe_id=v.id, name=name, variant=resolve_name(v.names, locale, v.variant_type),
                    servings=v.servings, difficulty=v.difficulty, prep_minutes=v.prep_minutes,
                    cook_minutes=v.cook_minutes, total_minutes=total,
                    ingredients=[dict(ingredient(i.ingredient_id, locale), role=i.role, quantity=i.quantity,
                                      unit=i.unit, quantity_text=translation(i.texts, "quantity_text"))
                                 for i in sorted(v.recipe_ingredients, key=lambda x:x.sort_order)],
                    steps=[translation(step.texts, "instruction") or "" for step in sorted(v.steps, key=lambda x:x.step_number)],
                    equipment=[dict(tool(e.equipment_id, locale), relation=e.relation, group=e.requirement_group)
                               for e in v.recipe_equipment],
                    source=dict(name=v.source.name if v.source else "CookWhat", attribution=v.source.attribution if v.source else None,
                                license=v.source.license if v.source else None, url=v.source_url, revision=v.source_revision))

    @app.get("/api/v1/vision/status")
    def vision_status() -> api.VisionStatus:
        available = vision_available()
        service = app.state.photo_runner.service
        provider = service.model_id if service else ("yolo-world-v2-s" if vision_model and available else ("owlvit" if vision and available else None))
        return dict(available=available, provider=provider, experimental=True)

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
    app.add_middleware(PublicBoundary, base=base, public=public)
    return app


app = create_app(Path(os.getenv("COOKWHAT_RECIPE_DB", CANDIDATE)), os.getenv("COOKWHAT_VISION") == "owlvit",
                 base_path=os.getenv("COOKWHAT_BASE_PATH", ""),
                 public=os.getenv("COOKWHAT_PUBLIC") == "1",
                 vision_model=os.getenv("COOKWHAT_YOLO_WORLD_ONNX") if os.getenv("COOKWHAT_VISION") == "yolo-world" else None)
