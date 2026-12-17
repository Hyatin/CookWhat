"""Recipe validation after normalization.

Checks for required fields, unresolved ingredients, and data quality.
Quarantines recipes with errors; attaches warnings for non-blocking issues.
"""
from __future__ import annotations

from backend.app.ingestion.models import (
    NormalizedIngredientStatus,
    NormalizedRecipe,
    RecipeStatus,
    ValidationIssue,
    ValidationSeverity,
)


def validate_recipe(recipe: NormalizedRecipe) -> None:
    """Validate a normalized recipe in-place.

    Sets recipe.status to QUARANTINED if any ERROR issues are found.
    Attaches ValidationIssue entries to recipe.issues.
    """
    issues: list[ValidationIssue] = []

    # --- Errors (quarantine) ---

    if not recipe.title or not recipe.title.strip():
        issues.append(ValidationIssue(
            code="NO_TITLE",
            message="Recipe has no title.",
            severity=ValidationSeverity.ERROR,
        ))

    if not recipe.steps:
        issues.append(ValidationIssue(
            code="NO_STEPS",
            message="Recipe has no steps.",
            severity=ValidationSeverity.ERROR,
        ))

    if not recipe.ingredients:
        issues.append(ValidationIssue(
            code="NO_INGREDIENTS",
            message="Recipe has no ingredients.",
            severity=ValidationSeverity.ERROR,
        ))

    # Unresolved CORE or REQUIRED ingredients are errors
    for ing in recipe.ingredients:
        if ing.status == NormalizedIngredientStatus.UNRESOLVED and ing.role in ("CORE", "REQUIRED"):
            issues.append(ValidationIssue(
                code="UNRESOLVED_REQUIRED_INGREDIENT",
                message=f"Required ingredient '{ing.source_name}' could not be resolved.",
                severity=ValidationSeverity.ERROR,
            ))

    # --- Warnings ---

    # Unresolved SEASONING is a warning (may be handled by seasoning profile)
    for ing in recipe.ingredients:
        if ing.status == NormalizedIngredientStatus.UNRESOLVED and ing.role == "SEASONING":
            issues.append(ValidationIssue(
                code="UNRESOLVED_SEASONING",
                message=f"Seasoning '{ing.source_name}' could not be resolved.",
                severity=ValidationSeverity.WARNING,
            ))

    for ingredient in recipe.ingredients:
        if ingredient.canonical_ingredient_id is None and ingredient.role in {"OPTIONAL", "GARNISH"}:
            issues.append(ValidationIssue(
                code="UNRESOLVED_OPTIONAL_INGREDIENT",
                message=f"{ingredient.source_name} omitted from published ingredients.",
                severity=ValidationSeverity.WARNING,
            ))

    if recipe.dish_candidate_id is None:
        issues.append(ValidationIssue(
            code="NO_DISH_MATCH",
            message="No matching dish found; will create a new dish.",
            severity=ValidationSeverity.WARNING,
        ))

    if recipe.prep_minutes is None and recipe.cook_minutes is None:
        issues.append(ValidationIssue(
            code="UNKNOWN_TIME",
            message="Could not determine cooking time.",
            severity=ValidationSeverity.WARNING,
        ))

    if recipe.difficulty is None:
        issues.append(ValidationIssue(
            code="UNKNOWN_DIFFICULTY",
            message="Could not determine difficulty.",
            severity=ValidationSeverity.WARNING,
        ))

    # --- Apply status ---

    recipe.issues = issues
    has_errors = any(i.severity == ValidationSeverity.ERROR for i in issues)
    recipe.status = RecipeStatus.QUARANTINED if has_errors else RecipeStatus.PARSED
