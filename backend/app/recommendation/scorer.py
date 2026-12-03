"""Stable lexicographic ordering within a feasibility group."""
from backend.app.domain.enums import Difficulty, IngredientRole, SeasoningPreference, SubstitutionQuality
from backend.app.domain.schemas import VariantResult


def ranking_key(result: VariantResult, preference: SeasoningPreference, session_foods: set[str]) -> tuple:
    """Compare the most consequential differences first; time breaks late ties."""
    qualities = [s.substitution_quality for s in result.substitutions]
    used = {match.ingredient_id for match in result.matched_ingredients}
    difficulty = {Difficulty.EASY: 0, Difficulty.NORMAL: 1, Difficulty.ADVANCED: 2}
    return (
        sum(m.role == IngredientRole.CORE for m in result.missing_ingredients),
        result.missing_weight,
        sum(not group.satisfied for group in result.equipment_results),
        qualities.count(SubstitutionQuality.ACCEPTABLE),
        qualities.count(SubstitutionQuality.GOOD),
        len(qualities),
        result.seasoning_count if preference == SeasoningPreference.PREFER_FEWER else 0,
        -len(session_foods & used),
        difficulty.get(result.difficulty, 3),
        result.total_minutes is None,
        result.total_minutes,
        result.recipe_id,
    )
