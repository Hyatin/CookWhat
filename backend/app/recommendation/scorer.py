"""Stable lexicographic ordering within a feasibility group."""
from backend.app.domain.enums import Difficulty, SeasoningPreference, SubstitutionQuality
from backend.app.domain.schemas import VariantResult


def relevance_key(result: VariantResult) -> tuple:
    return result.component, -result.primary_matches


def ranking_key(result: VariantResult, preference: SeasoningPreference) -> tuple:
    """Compare the most consequential differences first; time breaks late ties."""
    qualities = [s.substitution_quality for s in result.substitutions]
    difficulty = {Difficulty.EASY: 0, Difficulty.NORMAL: 1, Difficulty.ADVANCED: 2}
    return (
        *relevance_key(result),
        result.primary_missing,
        -result.exact_primary_matches,
        result.ordinary_missing,
        -result.core_coverage,
        -result.required_coverage,
        sum(not group.satisfied for group in result.equipment_results),
        qualities.count(SubstitutionQuality.ACCEPTABLE),
        qualities.count(SubstitutionQuality.GOOD),
        len(qualities),
        result.seasoning_count if preference == SeasoningPreference.PREFER_FEWER else 0,
        len(result.missing_seasonings),
        -result.required_supporting_matches,
        difficulty.get(result.difficulty, 3),
        result.total_minutes is None,
        result.total_minutes,
        result.recipe_id,
    )
