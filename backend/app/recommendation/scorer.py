"""Deterministic ranking scorer — pure function."""
from backend.app.domain.enums import (
    Difficulty,
    SeasoningPreference,
    SubstitutionQuality,
)
from backend.app.domain.schemas import (
    EquipmentGroupResult,
    IngredientMatch,
    VariantResult,
)
from backend.app.recommendation.config import (
    RANK_DIFFICULTY,
    RANK_EQUIPMENT_MATCH,
    RANK_MISSING_WEIGHT,
    RANK_SEASONING_COUNT_NEUTRAL,
    RANK_SEASONING_COUNT_PREFER_FEWER,
    RANK_SUBSTITUTION_PENALTY,
    RANK_TOTAL_MINUTES,
    SUBSTITUTION_PENALTY,
)

DIFFICULTY_SCORE = {
    Difficulty.EASY.value: 1,
    Difficulty.NORMAL.value: 2,
    Difficulty.ADVANCED.value: 3,
}


def score_variant(
    result: VariantResult,
    seasoning_preference: SeasoningPreference,
    user_ingredient_count: int,
) -> float:
    """Calculate ranking score for a variant. Higher = better."""
    score = 0.0

    # Missing weight penalty
    score += result.missing_weight * RANK_MISSING_WEIGHT

    # Substitution penalty
    for sub in result.substitutions:
        if sub.substitution_quality:
            score += SUBSTITUTION_PENALTY.get(sub.substitution_quality, 0) * RANK_SUBSTITUTION_PENALTY

    # Seasoning count
    if seasoning_preference == SeasoningPreference.PREFER_FEWER:
        score += result.seasoning_count * RANK_SEASONING_COUNT_PREFER_FEWER
    else:
        score += result.seasoning_count * RANK_SEASONING_COUNT_NEUTRAL

    # Difficulty (prefer easier)
    diff_score = DIFFICULTY_SCORE.get(result.difficulty, 2)
    score += diff_score * RANK_DIFFICULTY

    # Total minutes (prefer shorter)
    score += result.total_minutes * RANK_TOTAL_MINUTES

    # Equipment match bonus
    for er in result.equipment_results:
        if er.satisfied:
            score += RANK_EQUIPMENT_MATCH

    # Ingredient utilization: fraction of recipe requirements that are matched
    # Uses recipe requirement count, NOT user's total ingredient count
    # This prevents unrelated staples from tanking scores
    total_recipe_reqs = (
        len(result.matched_ingredients)
        + len(result.missing_ingredients)
        + len(result.substitutions)
    )
    if total_recipe_reqs > 0:
        matched_count = len(result.matched_ingredients) + len(result.substitutions)
        utilization = matched_count / total_recipe_reqs
        score += utilization * 0.5  # mild bonus

    return score
