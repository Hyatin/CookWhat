"""Load seed data from data/seed/ JSON files into the database."""
import json
from pathlib import Path

from sqlalchemy.orm import Session

from backend.app.domain.models import (
    Cuisine,
    CuisineName,
    Dish,
    DishName,
    Equipment,
    EquipmentName,
    Ingredient,
    IngredientName,
    RecipeIngredientText,
    RecipeStepText,
    SeasoningProfile,
    Substitution,
)

SEED_DIR = Path(__file__).resolve().parents[3] / "data" / "seed"


def _load_json(filename: str) -> list[dict]:
    with open(SEED_DIR / filename, "r", encoding="utf-8") as f:
        return json.load(f)


def load_ingredients(session: Session) -> None:
    data = _load_json("ingredients.json")
    # Sort so parents come before children (topological)
    by_id = {item["id"]: item for item in data}
    inserted: set[str] = set()
    remaining = list(data)

    while remaining:
        batch = [item for item in remaining if item.get("parent") is None or item["parent"] in inserted]
        if not batch:
            raise ValueError("Circular or missing parent in ingredient data")
        for item in batch:
            ing = Ingredient(id=item["id"], parent_id=item.get("parent"))
            session.add(ing)
            session.add(IngredientName(
                ingredient_id=item["id"], locale="zh-CN",
                name=item["zh"], is_primary=True,
            ))
            if "en" in item:
                session.add(IngredientName(
                    ingredient_id=item["id"], locale="en",
                    name=item["en"], is_primary=True,
                ))
            inserted.add(item["id"])
        session.flush()
        remaining = [item for item in remaining if item["id"] not in inserted]


def load_cuisines(session: Session) -> None:
    data = _load_json("cuisines.json")
    # Sort so parents come before children
    inserted: set[str] = set()
    remaining = list(data)
    while remaining:
        batch = [item for item in remaining if item.get("parent") is None or item["parent"] in inserted]
        if not batch:
            raise ValueError("Circular or missing parent in cuisine data")
        for item in batch:
            c = Cuisine(id=item["id"], parent_id=item.get("parent"))
            session.add(c)
            session.add(CuisineName(
                cuisine_id=item["id"], locale="zh-CN",
                name=item["zh"], is_primary=True,
            ))
            if "en" in item:
                session.add(CuisineName(
                    cuisine_id=item["id"], locale="en",
                    name=item["en"], is_primary=True,
                ))
            inserted.add(item["id"])
        session.flush()
        remaining = [item for item in remaining if item["id"] not in inserted]


def load_equipment(session: Session) -> None:
    data = _load_json("equipment.json")
    for item in data:
        eq = Equipment(id=item["id"])
        session.add(eq)
        session.add(EquipmentName(
            equipment_id=item["id"], locale="zh-CN",
            name=item["zh"], is_primary=True,
        ))
        if "en" in item:
            session.add(EquipmentName(
                equipment_id=item["id"], locale="en",
                name=item["en"], is_primary=True,
            ))
    session.flush()


def load_substitutions(session: Session) -> None:
    data = _load_json("substitutions.json")
    for item in data:
        s = Substitution(
            from_ingredient_id=item["from"],
            to_ingredient_id=item["to"],
            quality=item["quality"],
            ratio=item.get("ratio"),
            context=item.get("context"),
            notes=item.get("notes"),
        )
        session.add(s)
    session.flush()


def load_seasoning_profiles(session: Session) -> None:
    data = _load_json("seasoning_profiles.json")
    for item in data:
        for ing_id in item["ingredients"]:
            sp = SeasoningProfile(
                availability=item["availability"],
                ingredient_id=ing_id,
            )
            session.add(sp)
    session.flush()


def load_dishes_and_recipes(session: Session) -> None:
    """Load dishes, recipe variants, steps, ingredients, equipment from recipes/*.json."""
    recipes_dir = SEED_DIR / "recipes"
    if not recipes_dir.exists():
        return

    for recipe_file in sorted(recipes_dir.glob("*.json")):
        with open(recipe_file, "r", encoding="utf-8") as f:
            data = json.load(f)

        _load_single_recipe(session, data)


def _load_single_recipe(session: Session, data: dict) -> None:
    from backend.app.domain.models import (
        RecipeEquipment,
        RecipeIngredient,
        RecipeSource,
        RecipeStep,
        RecipeVariant,
        RecipeVariantName,
    )

    # Dish
    dish_data = data["dish"]
    dish_id = dish_data["id"]
    if not session.get(Dish, dish_id):
        dish = Dish(id=dish_id, cuisine_id=dish_data["cuisine_id"])
        session.add(dish)
        for name in dish_data.get("names", []):
            session.add(DishName(
                dish_id=dish_id, locale=name["locale"],
                name=name["name"], is_primary=name.get("is_primary", False),
            ))

    # Source (optional)
    source_id = None
    if "source" in data:
        src = data["source"]
        source = RecipeSource(
            name=src["name"],
            url=src.get("url"),
            license=src.get("license"),
            attribution=src.get("attribution"),
            notes=src.get("notes"),
        )
        session.add(source)
        session.flush()
        source_id = source.id

    # Variant
    rv_data = data["variant"]
    variant = RecipeVariant(
        dish_id=dish_id,
        variant_type=rv_data["variant_type"],
        servings=rv_data.get("servings"),
        prep_minutes=rv_data.get("prep_minutes"),
        cook_minutes=rv_data.get("cook_minutes"),
        active_minutes=rv_data.get("active_minutes"),
        difficulty=rv_data.get("difficulty"),
        source_id=source_id,
        source_recipe_id=rv_data.get("source_recipe_id"),
        source_url=rv_data.get("source_url"),
        source_revision=rv_data.get("source_revision"),
        source_path=rv_data.get("source_path"),
        source_content_hash=rv_data.get("source_content_hash"),
    )
    session.add(variant)
    session.flush()

    # Variant names
    for name in rv_data.get("names", []):
        session.add(RecipeVariantName(
            recipe_id=variant.id, locale=name["locale"],
            name=name["name"], is_primary=name.get("is_primary", False),
        ))

    # Steps — structural data on RecipeStep, text in RecipeStepText
    for step in data.get("steps", []):
        rs = RecipeStep(
            recipe_id=variant.id,
            step_number=step["step_number"],
            duration_minutes=step.get("duration_minutes"),
        )
        session.add(rs)
        session.flush()
        session.add(RecipeStepText(
            step_id=rs.id,
            locale="zh-CN",
            instruction=step["instruction"],
            tips=step.get("tips"),
        ))

    # Ingredients — structural data on RecipeIngredient, text in RecipeIngredientText
    for idx, ri in enumerate(data.get("ingredients", []), start=1):
        recipe_ing = RecipeIngredient(
            recipe_id=variant.id,
            ingredient_id=ri["ingredient_id"],
            role=ri["role"],
            quantity=ri.get("quantity"),
            unit=ri.get("unit"),
            importance=ri.get("importance", _default_importance(ri["role"])),
            sort_order=ri.get("sort_order", idx),
        )
        session.add(recipe_ing)
        session.flush()
        session.add(RecipeIngredientText(
            recipe_ingredient_id=recipe_ing.id,
            locale="zh-CN",
            quantity_text=ri.get("quantity_text"),
            notes=ri.get("notes"),
        ))

    # Equipment
    for eq in data.get("equipment", []):
        session.add(RecipeEquipment(
            recipe_id=variant.id,
            equipment_id=eq["equipment_id"],
            relation=eq["relation"],
            requirement_group=eq.get("requirement_group"),
        ))

    session.flush()


def _default_importance(role: str) -> int:
    from backend.app.domain.enums import ROLE_DEFAULT_IMPORTANCE, IngredientRole
    return ROLE_DEFAULT_IMPORTANCE.get(IngredientRole(role), 3)


def seed_all(session: Session) -> None:
    """Load all seed data in dependency order."""
    load_ingredients(session)
    load_cuisines(session)
    load_equipment(session)
    load_substitutions(session)
    load_seasoning_profiles(session)
    load_dishes_and_recipes(session)
    session.commit()
