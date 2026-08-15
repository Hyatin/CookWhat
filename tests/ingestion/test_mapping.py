"""Mapping and validation tests."""
import pytest

from backend.app.ingestion.mapping import IngredientMapper, QuantityParser
from backend.app.ingestion.models import (
    NormalizedIngredient,
    NormalizedIngredientStatus,
    NormalizedRecipe,
    NormalizedStep,
    ValidationSeverity,
)
from backend.app.ingestion.validation import validate_recipe


# -----------------------------------------------------------------------
# IngredientMapper
# -----------------------------------------------------------------------

class TestIngredientMapper:
    @pytest.fixture()
    def mapper(self):
        return IngredientMapper(
            canonical_ids={"tomato", "egg", "salt", "sugar", "cooking_oil", "chicken_breast"},
            aliases={
                "tomato": ["西红柿", "番茄"],
                "egg": ["鸡蛋", "蛋"],
                "salt": ["盐", "食盐"],
                "sugar": ["糖", "白糖"],
                "cooking_oil": ["食用油", "油"],
                "chicken_breast": ["鸡胸肉", "鸡胸"],
            },
            source_map={
                "大番茄": "tomato",
            },
            role_hints={
                "SEASONING": ["salt", "sugar", "cooking_oil"],
            },
        )

    def test_exact_canonical_id(self, mapper):
        cid, status, conf = mapper.map_ingredient("tomato")
        assert cid == "tomato"
        assert status == "MAPPED"
        assert conf == 1.0

    def test_exact_alias(self, mapper):
        cid, status, conf = mapper.map_ingredient("西红柿")
        assert cid == "tomato"
        assert status == "MAPPED"
        assert conf == 0.9

    def test_source_specific_override(self, mapper):
        cid, status, conf = mapper.map_ingredient("大番茄")
        assert cid == "tomato"
        assert status == "MANUAL_OVERRIDE"
        assert conf == 1.0

    def test_unresolved(self, mapper):
        cid, status, conf = mapper.map_ingredient("神秘食材")
        assert cid is None
        assert status == "UNRESOLVED"
        assert conf == 0.0

    def test_role_hint(self, mapper):
        assert mapper.get_role_hint("salt") == "SEASONING"
        assert mapper.get_role_hint("tomato") is None

    def test_alias_case_insensitive(self, mapper):
        cid, status, _ = mapper.map_ingredient("Salt")
        # Salt → not in aliases (which are Chinese), but canonical ID "salt" is lowercase
        # "Salt".lower() = "salt" → matches canonical ID
        assert cid == "salt"


# -----------------------------------------------------------------------
# QuantityParser
# -----------------------------------------------------------------------

class TestQuantityParser:
    def test_parse_number_and_unit(self):
        qty, unit = QuantityParser.parse("200g")
        assert qty == 200.0
        assert unit == "g"

    def test_parse_number_space_unit(self):
        qty, unit = QuantityParser.parse("200 g")
        assert qty == 200.0
        assert unit == "g"

    def test_parse_chinese_unit(self):
        qty, unit = QuantityParser.parse("200克")
        assert qty == 200.0
        assert unit == "g"

    def test_parse_piece_unit(self):
        qty, unit = QuantityParser.parse("2 个")
        assert qty == 2.0
        assert unit == "piece"

    def test_parse_ambiguous(self):
        qty, unit = QuantityParser.parse("适量")
        assert qty is None
        assert unit is None

    def test_parse_range_returns_none(self):
        qty, unit = QuantityParser.parse("2-3 个")
        assert qty is None
        assert unit is None

    def test_parse_none(self):
        qty, unit = QuantityParser.parse(None)
        assert qty is None
        assert unit is None

    def test_parse_fraction(self):
        qty, unit = QuantityParser.parse("1/2")
        assert qty == 0.5

    def test_parse_ml(self):
        qty, unit = QuantityParser.parse("500ml")
        assert qty == 500.0
        assert unit == "ml"

    def test_parse_tbsp(self):
        qty, unit = QuantityParser.parse("2 汤匙")
        assert qty == 2.0
        assert unit == "tbsp"


# -----------------------------------------------------------------------
# Validation
# -----------------------------------------------------------------------

class TestValidation:
    def _make_recipe(self, **kwargs) -> NormalizedRecipe:
        defaults = dict(
            source_id="test",
            source_revision="rev1",
            source_path="test.md",
            content_hash="hash1",
            title="测试菜",
            ingredients=[
                NormalizedIngredient(source_name="番茄", canonical_ingredient_id="tomato",
                                     role="CORE", status=NormalizedIngredientStatus.MAPPED),
            ],
            steps=[NormalizedStep(step_number=1, instruction="步骤一")],
        )
        defaults.update(kwargs)
        return NormalizedRecipe(**defaults)

    def test_valid_recipe_passes(self):
        recipe = self._make_recipe()
        validate_recipe(recipe)
        assert recipe.status == "PARSED"
        assert not any(i.severity == ValidationSeverity.ERROR for i in recipe.issues)

    def test_no_title_is_error(self):
        recipe = self._make_recipe(title="")
        validate_recipe(recipe)
        assert recipe.status == "QUARANTINED"
        assert any(i.code == "NO_TITLE" for i in recipe.issues)

    def test_no_steps_is_error(self):
        recipe = self._make_recipe(steps=[])
        validate_recipe(recipe)
        assert recipe.status == "QUARANTINED"
        assert any(i.code == "NO_STEPS" for i in recipe.issues)

    def test_no_ingredients_is_error(self):
        recipe = self._make_recipe(ingredients=[])
        validate_recipe(recipe)
        assert recipe.status == "QUARANTINED"
        assert any(i.code == "NO_INGREDIENTS" for i in recipe.issues)

    def test_unresolved_core_is_error(self):
        recipe = self._make_recipe(ingredients=[
            NormalizedIngredient(source_name="神秘肉", role="CORE",
                                 status=NormalizedIngredientStatus.UNRESOLVED),
        ])
        validate_recipe(recipe)
        assert recipe.status == "QUARANTINED"
        assert any(i.code == "UNRESOLVED_REQUIRED_INGREDIENT" for i in recipe.issues)

    def test_unresolved_seasoning_is_warning(self):
        recipe = self._make_recipe(ingredients=[
            NormalizedIngredient(source_name="番茄", canonical_ingredient_id="tomato",
                                 role="CORE", status=NormalizedIngredientStatus.MAPPED),
            NormalizedIngredient(source_name="神秘酱", role="SEASONING",
                                 status=NormalizedIngredientStatus.UNRESOLVED),
        ])
        validate_recipe(recipe)
        assert recipe.status == "PARSED"  # warning, not error
        assert any(i.code == "UNRESOLVED_SEASONING" for i in recipe.issues)

    def test_no_dish_match_is_warning(self):
        recipe = self._make_recipe(dish_candidate_id=None)
        validate_recipe(recipe)
        assert recipe.status == "PARSED"
        assert any(i.code == "NO_DISH_MATCH" for i in recipe.issues)

    def test_unknown_time_is_warning(self):
        recipe = self._make_recipe(prep_minutes=None, cook_minutes=None)
        validate_recipe(recipe)
        assert any(i.code == "UNKNOWN_TIME" for i in recipe.issues)

    def test_unknown_difficulty_is_warning(self):
        recipe = self._make_recipe(difficulty=None)
        validate_recipe(recipe)
        assert any(i.code == "UNKNOWN_DIFFICULTY" for i in recipe.issues)
