"""Verify all seed data loads without errors."""
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from backend.app.domain.models import Base
from backend.app.database.seed import seed_all
from backend.app.domain.models import (
    Ingredient, Cuisine, Equipment, Dish, RecipeVariant,
    RecipeIngredient, RecipeStep, RecipeEquipment,
    Substitution, SeasoningProfile,
)


def _make_session():
    engine = create_engine("sqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _):
        dbapi_conn.cursor().execute("PRAGMA foreign_keys = ON")

    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    return Session()


def test_seed_data_loads():
    session = _make_session()
    seed_all(session)

    # Verify counts
    assert session.query(Ingredient).count() >= 70, "Too few ingredients"
    assert session.query(Cuisine).count() >= 8, "Too few cuisines"
    assert session.query(Equipment).count() >= 8, "Too few equipment"
    assert session.query(Dish).count() >= 18, "Too few dishes"
    assert session.query(RecipeVariant).count() >= 20, "Too few variants"
    assert session.query(RecipeStep).count() >= 50, "Too few steps"
    assert session.query(RecipeIngredient).count() >= 100, "Too few recipe ingredients"
    assert session.query(Substitution).count() >= 8, "Too few substitutions"
    assert session.query(SeasoningProfile).count() >= 10, "Too few seasoning profiles"


def test_seed_hierarchy():
    session = _make_session()
    seed_all(session)

    cheese = session.get(Ingredient, "cheese")
    mozzarella = session.get(Ingredient, "mozzarella")
    assert mozzarella is not None
    assert mozzarella.parent_id == "cheese"

    # Light soy sauce parent
    lss = session.get(Ingredient, "light_soy_sauce")
    assert lss.parent_id == "soy_sauce"


def test_seed_carbonara_dish_has_two_variants():
    session = _make_session()
    seed_all(session)

    variants = (
        session.query(RecipeVariant)
        .filter_by(dish_id="carbonara")
        .all()
    )
    types = {v.variant_type for v in variants}
    assert "traditional" in types
    assert "simplified" in types


def test_seed_equipment_groups():
    session = _make_session()
    seed_all(session)

    # Potato beef stew has requirement_group "stewing"
    stew_variant = (
        session.query(RecipeVariant)
        .filter_by(dish_id="potato_beef_stew")
        .first()
    )
    groups = (
        session.query(RecipeEquipment)
        .filter_by(recipe_id=stew_variant.id)
        .filter(RecipeEquipment.requirement_group.isnot(None))
        .all()
    )
    assert len(groups) >= 2


def test_seed_substitution_quality_coverage():
    """Verify all 4 substitution qualities exist in seed data."""
    session = _make_session()
    seed_all(session)

    subs = session.query(Substitution).all()
    qualities = {s.quality for s in subs}
    assert "EQUIVALENT" in qualities
    assert "GOOD" in qualities
    assert "ACCEPTABLE" in qualities
    assert "CHANGES_RECIPE" in qualities
