"""S2: Model creation, FK enforcement, constraint tests."""
import pytest
from sqlalchemy import exc as sa_exc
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
    RecipeEquipment,
    RecipeIngredient,
    RecipeSource,
    RecipeStep,
    RecipeVariant,
    RecipeVariantName,
    SeasoningProfile,
    Substitution,
)


# -----------------------------------------------------------------------
# Basic creation
# -----------------------------------------------------------------------

def test_create_ingredient(db_session: Session):
    ing = Ingredient(id="tomato")
    db_session.add(ing)
    db_session.flush()
    assert db_session.get(Ingredient, "tomato") is not None


def test_create_ingredient_with_parent(db_session: Session):
    cheese = Ingredient(id="cheese")
    mozzarella = Ingredient(id="mozzarella", parent_id="cheese")
    db_session.add_all([cheese, mozzarella])
    db_session.flush()
    assert db_session.get(Ingredient, "mozzarella").parent_id == "cheese"


def test_create_cuisine(db_session: Session):
    c = Cuisine(id="chinese")
    db_session.add(c)
    db_session.flush()
    assert db_session.get(Cuisine, "chinese") is not None


def test_create_equipment(db_session: Session):
    eq = Equipment(id="wok")
    db_session.add(eq)
    db_session.flush()
    assert db_session.get(Equipment, "wok") is not None


# -----------------------------------------------------------------------
# FK enforcement
# -----------------------------------------------------------------------

def test_ingredient_parent_fk_enforced(db_session: Session):
    """Inserting ingredient with non-existent parent should fail."""
    bad = Ingredient(id="orphan", parent_id="nonexistent")
    db_session.add(bad)
    with pytest.raises(sa_exc.IntegrityError):
        db_session.flush()


def test_cuisine_parent_fk_enforced(db_session: Session):
    bad = Cuisine(id="orphan_cuisine", parent_id="nonexistent")
    db_session.add(bad)
    with pytest.raises(sa_exc.IntegrityError):
        db_session.flush()


def test_substitution_fk_enforced(db_session: Session):
    s = Substitution(
        from_ingredient_id="nonexistent_a",
        to_ingredient_id="nonexistent_b",
        quality="GOOD",
    )
    db_session.add(s)
    with pytest.raises(sa_exc.IntegrityError):
        db_session.flush()


# -----------------------------------------------------------------------
# Unique constraints
# -----------------------------------------------------------------------

def test_substitution_unique_direction(db_session: Session):
    a = Ingredient(id="a")
    b = Ingredient(id="b")
    db_session.add_all([a, b])
    db_session.flush()
    s1 = Substitution(from_ingredient_id="a", to_ingredient_id="b", quality="GOOD")
    s2 = Substitution(from_ingredient_id="a", to_ingredient_id="b", quality="EQUIVALENT")
    db_session.add_all([s1, s2])
    with pytest.raises(sa_exc.IntegrityError):
        db_session.flush()


def test_seasoning_profile_unique(db_session: Session):
    ing = Ingredient(id="salt")
    db_session.add(ing)
    db_session.flush()
    sp1 = SeasoningProfile(availability="BASIC", ingredient_id="salt")
    sp2 = SeasoningProfile(availability="BASIC", ingredient_id="salt")
    db_session.add_all([sp1, sp2])
    with pytest.raises(sa_exc.IntegrityError):
        db_session.flush()


# -----------------------------------------------------------------------
# RecipeStep constraints
# -----------------------------------------------------------------------

def test_recipe_step_unique_step_number(db_session: Session, full_recipe_setup):
    """Two steps with same step_number in same recipe should fail."""
    _, _, variant = full_recipe_setup
    s1 = RecipeStep(recipe_id=variant.id, step_number=1, instruction="Step A")
    s2 = RecipeStep(recipe_id=variant.id, step_number=1, instruction="Step B")
    db_session.add_all([s1, s2])
    with pytest.raises(sa_exc.IntegrityError):
        db_session.flush()


def test_recipe_step_positive_number(db_session: Session, full_recipe_setup):
    """step_number must be >= 1."""
    _, _, variant = full_recipe_setup
    s = RecipeStep(recipe_id=variant.id, step_number=0, instruction="Bad")
    db_session.add(s)
    with pytest.raises(sa_exc.IntegrityError):
        db_session.flush()


# -----------------------------------------------------------------------
# RecipeIngredient constraints
# -----------------------------------------------------------------------

def test_importance_range(db_session: Session, full_recipe_setup):
    """importance must be 1-5."""
    ing, _, variant = full_recipe_setup
    ri = RecipeIngredient(
        recipe_id=variant.id,
        ingredient_id=ing.id,
        role="CORE",
        importance=6,
        sort_order=1,
    )
    db_session.add(ri)
    with pytest.raises(sa_exc.IntegrityError):
        db_session.flush()


def test_importance_lower_bound(db_session: Session, full_recipe_setup):
    """importance must be >= 1."""
    ing, _, variant = full_recipe_setup
    ri = RecipeIngredient(
        recipe_id=variant.id,
        ingredient_id=ing.id,
        role="CORE",
        importance=0,
        sort_order=1,
    )
    db_session.add(ri)
    with pytest.raises(sa_exc.IntegrityError):
        db_session.flush()


def test_ingredient_sort_order_unique(db_session: Session, full_recipe_setup):
    """Two ingredients with same sort_order in same recipe should fail."""
    ing, _, variant = full_recipe_setup
    ing2 = Ingredient(id="egg")
    db_session.add(ing2)
    db_session.flush()
    ri1 = RecipeIngredient(
        recipe_id=variant.id, ingredient_id=ing.id, role="CORE",
        importance=5, sort_order=1,
    )
    ri2 = RecipeIngredient(
        recipe_id=variant.id, ingredient_id="egg", role="REQUIRED",
        importance=3, sort_order=1,
    )
    db_session.add_all([ri1, ri2])
    with pytest.raises(sa_exc.IntegrityError):
        db_session.flush()


# -----------------------------------------------------------------------
# Cascade delete
# -----------------------------------------------------------------------

def test_dish_cascade_deletes_variants(db_session: Session):
    """Deleting a dish should cascade to its variants."""
    cuisine = Cuisine(id="test_cuisine")
    db_session.add(cuisine)
    db_session.flush()
    dish = Dish(id="test_dish", cuisine_id="test_cuisine")
    db_session.add(dish)
    db_session.flush()
    variant = RecipeVariant(
        dish_id="test_dish", variant_type="default", servings=2,
        prep_minutes=5, cook_minutes=10, difficulty="EASY",
    )
    db_session.add(variant)
    db_session.flush()
    variant_id = variant.id
    db_session.delete(dish)
    db_session.flush()
    assert db_session.get(RecipeVariant, variant_id) is None


def test_ingredient_delete_cascades_names(db_session: Session):
    ing = Ingredient(id="tomato")
    name = IngredientName(ingredient_id="tomato", locale="zh-CN", name="番茄", is_primary=True)
    db_session.add_all([ing, name])
    db_session.flush()
    db_session.delete(ing)
    db_session.flush()
    assert db_session.query(IngredientName).filter_by(ingredient_id="tomato").count() == 0


# -----------------------------------------------------------------------
# Fixture: full recipe setup
# -----------------------------------------------------------------------

@pytest.fixture()
def full_recipe_setup(db_session):
    """Provides a minimal ingredient + cuisine + dish + variant for recipe-level tests."""
    ing = Ingredient(id="tomato")
    cuisine = Cuisine(id="test_cuisine")
    db_session.add_all([ing, cuisine])
    db_session.flush()
    dish = Dish(id="test_dish", cuisine_id="test_cuisine")
    db_session.add(dish)
    db_session.flush()
    variant = RecipeVariant(
        dish_id="test_dish", variant_type="default", servings=2,
        prep_minutes=5, cook_minutes=10, difficulty="EASY",
    )
    db_session.add(variant)
    db_session.flush()
    return ing, cuisine, variant
