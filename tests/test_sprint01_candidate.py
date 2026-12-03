from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, selectinload

from backend.app.domain.enums import AvailabilityStatus
from backend.app.domain.ingredient_search import IngredientCatalog
from backend.app.domain.models import Ingredient, RecipeVariant
from backend.app.domain.schemas import RecommendationRequest
from backend.app.recommendation.classifier import build_ancestor_map, classify_variant
from backend.app.recommendation.engine import RecommendationEngine

CANDIDATE = Path("data/candidates/sprint01-r2/cookwhat.db")


@pytest.fixture(scope="module")
def session():
    if not CANDIDATE.exists():
        pytest.skip("Generate Phase A candidate with scripts/build_candidate_db.py")
    engine = create_engine(f"sqlite:///{CANDIDATE.resolve().as_uri()}?mode=ro&uri=true")
    with Session(engine) as db:
        yield db
    engine.dispose()


def test_candidate_variants(session):
    ingredients = {row.id: row for row in session.query(Ingredient)}
    ancestors = build_ancestor_map(ingredients)
    query = session.query(RecipeVariant).filter_by(status="active").options(
        selectinload(RecipeVariant.recipe_ingredients), selectinload(RecipeVariant.recipe_equipment))
    now = AvailabilityStatus.CAN_COOK_NOW
    for v in query:
        required = {i.ingredient_id for i in v.recipe_ingredients if i.role not in {"OPTIONAL", "GARNISH"}}
        tools = {e.equipment_id for e in v.recipe_equipment}
        def status(foods):
            return classify_variant(v.recipe_ingredients, v.recipe_equipment, foods,
                                    tools, set(), ingredients, ancestors, {})[0]
        if any(i.startswith("_unresolved:") for i in required):
            assert status(required) != now, v.id
            continue
        assert status(required) == now, v.id
        for ingredient in required:
            remainder = required - {ingredient}
            if not any(ingredient in ancestors[i] for i in remainder):
                assert status(remainder) != now, (v.id, ingredient)


def test_real_catalog_and_lemonade(session):
    catalog = IngredientCatalog(session)
    assert all(catalog.search(q, "zh-CN")["items"][0]["id"] == "tomato"
               for q in ["番茄", "西红柿", "tomato"])
    engine = RecommendationEngine(session)
    def lookup(foods):
        result = engine.recommend(RecommendationRequest(foods, user_equipment=["cocktail_shaker"]))
        return next(d for d in result.can_cook_now + result.add_few_ingredients + result.not_available
                    if d.selected_variant.recipe_id == 94)
    incomplete = lookup(["ice", "果蜜"]).selected_variant
    assert incomplete.availability != AvailabilityStatus.CAN_COOK_NOW
    assert "lemon" in {i.ingredient_id for i in incomplete.missing_ingredients}
    assert lookup(["lemon", "果蜜", "water"]).availability == AvailabilityStatus.CAN_COOK_NOW
    assert incomplete.total_minutes is None
    ids = session.query(RecipeVariant.id).filter_by(dish_id="tomato_scrambled_eggs", status="active").all()
    assert {row.id for row in ids} == {1, 278}


def test_substitution_quality_context_and_ties():
    from backend.app.domain.models import Substitution
    from backend.app.recommendation.classifier import find_substitution

    choices = {
        ("x", "a"): Substitution(quality="ACCEPTABLE"),
        ("x", "b"): Substitution(quality="GOOD"),
        ("x", "c"): Substitution(quality="GOOD"),
        ("x", "d"): Substitution(quality="EQUIVALENT", context="dish:soup"),
    }
    available = {"a", "b", "c", "d"}
    assert find_substitution("x", available, choices)[0] == "b"
    assert find_substitution("x", available, choices, frozenset({"dish:soup"}))[0] == "d"
    assert find_substitution("b", {"x"}, choices) is None
