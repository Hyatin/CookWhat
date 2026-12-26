"""Availability classification — pure functions, independently testable."""
from backend.app.domain.enums import (
    AvailabilityStatus,
    EquipmentRelation,
    IngredientRole,
    MatchType,
    SubstitutionQuality,
)
from backend.app.domain.models import (
    Ingredient,
    RecipeEquipment,
    RecipeIngredient,
    SeasoningProfile,
    Substitution,
)
from backend.app.domain.schemas import (
    EquipmentGroupResult,
    IngredientMatch,
    ResolvedIngredient,
    ResolvedSeasoning,
)
from backend.app.recommendation.config import CAN_COOK_SUBSTITUTIONS, ADD_FEW_THRESHOLD


from backend.app.recommendation.relevance import INCOMPATIBLE_PARENT_EDGES, PARENT_OVERRIDES, effective_role, is_auxiliary


# -----------------------------------------------------------------------
# Ingredient hierarchy
# -----------------------------------------------------------------------


def get_ancestor_ids(ingredient_id: str, ingredient_map: dict[str, Ingredient]) -> list[str]:
    """Return list of ancestor IDs (parent, grandparent, ...) in order.
    Uses visited set to prevent cycles."""
    ancestors = []
    visited = {ingredient_id}
    current = ingredient_map.get(ingredient_id)
    while current and (parent := PARENT_OVERRIDES.get(current.id) or current.parent_id):
        if parent in visited or (current.id, parent) in INCOMPATIBLE_PARENT_EDGES:
            break  # cycle protection
        ancestors.append(parent)
        visited.add(parent)
        current = ingredient_map.get(parent)
    return ancestors


def match_hierarchy(
    ingredient_id: str,
    available_ids: set[str],
    ingredient_map: dict[str, Ingredient],
) -> str | None:
    """Check if any ancestor of ingredient_id is in available_ids.
    Child → Parent direction only (user has child, recipe wants parent).
    Returns the matched ancestor ID or None."""
    # First check: is ingredient_id itself an ancestor of something available?
    # Actually, we want: recipe requires a PARENT, user has a CHILD.
    # So we check if ingredient_id's descendants are in available_ids.
    # But we don't have a children index easily.
    #
    # Correct logic: for each available ingredient, check if ingredient_id
    # is its ancestor. But that's O(n) per check.
    #
    # Better: check if any available ingredient has ingredient_id as ancestor.
    # We precompute ancestors for available ingredients.
    #
    # Actually the cleanest approach: for the requested ingredient_id,
    # we need to find if any user ingredient is a descendant.
    # Since we have parent_id (child→parent), we check ancestors of each
    # user ingredient to see if ingredient_id appears.
    #
    # For efficiency, we precompute ancestor sets outside this function.
    # Here we do a simple check: is ingredient_id an ancestor of any available?
    for avail_id in available_ids:
        if avail_id == ingredient_id:
            return None  # exact match, handled elsewhere
        ancestors = get_ancestor_ids(avail_id, ingredient_map)
        if ingredient_id in ancestors:
            return avail_id
    return None


def build_ancestor_map(ingredient_map: dict[str, Ingredient]) -> dict[str, list[str]]:
    """Precompute ancestor lists for all ingredients."""
    result = {}
    for ing_id in ingredient_map:
        result[ing_id] = get_ancestor_ids(ing_id, ingredient_map)
    return result


# -----------------------------------------------------------------------
# Substitution lookup
# -----------------------------------------------------------------------


def find_substitution(
    ingredient_id: str,
    available_ids: set[str],
    substitution_map: dict[tuple[str, str], Substitution],
    contexts: frozenset[str] = frozenset(),
) -> tuple[str, SubstitutionQuality, str | None] | None:
    """Find a substitution: recipe wants ingredient_id, user has to_ingredient.
    Returns (to_ingredient_id, quality, notes) or None."""
    quality_order = {quality: index for index, quality in enumerate(SubstitutionQuality)}
    candidates = []
    for available in sorted(available_ids):
        sub = substitution_map.get((ingredient_id, available))
        if sub is None or (sub.context and sub.context not in contexts):
            continue
        quality = SubstitutionQuality(sub.quality)
        candidates.append((quality_order[quality], not bool(sub.context), available, quality, sub.notes))
    if candidates:
        _, _, available, quality, notes = min(candidates)
        return available, quality, notes
    return None


# -----------------------------------------------------------------------
# Resolve single ingredient requirement
# -----------------------------------------------------------------------


def resolve_ingredient(
    recipe_ingredient: RecipeIngredient,
    user_ingredient_ids: set[str],
    ingredient_map: dict[str, Ingredient],
    ancestor_map: dict[str, list[str]],
    substitution_map: dict[tuple[str, str], Substitution],
    contexts: frozenset[str] = frozenset(),
) -> IngredientMatch:
    """Resolve a single recipe ingredient against user's available ingredients.

    Priority: Exact → Hierarchy(child→parent) → Substitution → Missing
    """
    req_id = recipe_ingredient.ingredient_id

    if req_id.startswith("_unresolved:"):
        return IngredientMatch(ingredient_id=req_id, match_type=MatchType.MISSING)

    # 1. Exact match
    if req_id in user_ingredient_ids:
        return IngredientMatch(ingredient_id=req_id, match_type=MatchType.EXACT)

    # 2. Hierarchy: user has a child of req_id
    # Check if any user ingredient has req_id as ancestor
    for avail_id in sorted(user_ingredient_ids):
        if req_id in ancestor_map.get(avail_id, []):
            return IngredientMatch(
                ingredient_id=avail_id,
                match_type=MatchType.HIERARCHY,
                matched_by=req_id,
            )

    # 3. Substitution
    sub_result = find_substitution(req_id, user_ingredient_ids, substitution_map, contexts)
    if sub_result:
        to_id, quality, notes = sub_result
        return IngredientMatch(
            ingredient_id=to_id,
            match_type=MatchType.SUBSTITUTION,
            matched_by=req_id,
            substitution_quality=quality,
            substitution_notes=notes,
        )

    # 4. Missing
    return IngredientMatch(ingredient_id=req_id, match_type=MatchType.MISSING)


# -----------------------------------------------------------------------
# Resolve seasoning
# -----------------------------------------------------------------------


def resolve_seasoning(
    recipe_ingredient: RecipeIngredient,
    user_ingredient_ids: set[str],
    profile_ingredient_ids: set[str],
    ingredient_map: dict[str, Ingredient],
    ancestor_map: dict[str, list[str]],
    substitution_map: dict[tuple[str, str], Substitution],
    contexts: frozenset[str] = frozenset(),
) -> ResolvedSeasoning:
    """Resolve a SEASONING role ingredient."""
    req_id = recipe_ingredient.ingredient_id

    if req_id.startswith("_unresolved:"):
        return ResolvedSeasoning(ingredient_id=req_id, matched=False)

    # 1. User has it
    if req_id in user_ingredient_ids:
        return ResolvedSeasoning(
            ingredient_id=req_id, matched=True, match_type=MatchType.EXACT,
        )

    # 2. Profile covers it
    if req_id in profile_ingredient_ids:
        return ResolvedSeasoning(
            ingredient_id=req_id, matched=True, match_type=MatchType.EXACT,
            matched_by="seasoning_profile",
        )

    # 3. Hierarchy: user has child
    for avail_id in sorted(user_ingredient_ids | profile_ingredient_ids):
        if req_id in ancestor_map.get(avail_id, []):
            return ResolvedSeasoning(
                ingredient_id=req_id, matched=True, match_type=MatchType.HIERARCHY,
                matched_by=avail_id,
            )

    # 4. Substitution
    all_available = user_ingredient_ids | profile_ingredient_ids
    sub_result = find_substitution(req_id, all_available, substitution_map, contexts)
    if sub_result:
        to_id, quality, notes = sub_result
        return ResolvedSeasoning(
            ingredient_id=req_id, matched=True, match_type=MatchType.SUBSTITUTION,
            matched_by=to_id,
        )

    # Missing
    return ResolvedSeasoning(ingredient_id=req_id, matched=False)


# -----------------------------------------------------------------------
# Resolve equipment
# -----------------------------------------------------------------------


def resolve_equipment(
    recipe_equipment: list[RecipeEquipment],
    user_equipment_ids: set[str],
) -> list[EquipmentGroupResult]:
    """Resolve equipment requirements. Returns group results."""
    # Separate into groups and independents
    groups: dict[str | None, list[RecipeEquipment]] = {}
    for re in recipe_equipment:
        key = re.requirement_group
        groups.setdefault(key, []).append(re)

    results = []
    for group_key, items in groups.items():
        if group_key is None:
            # Independent: each must be satisfied (PREFERRED never blocks)
            for item in items:
                is_preferred = item.relation == EquipmentRelation.PREFERRED.value
                satisfied = item.equipment_id in user_equipment_ids or is_preferred
                results.append(EquipmentGroupResult(
                    group=None,
                    satisfied=satisfied,
                    available_ids=[item.equipment_id] if item.equipment_id in user_equipment_ids else [],
                    required_ids=[item.equipment_id],
                ))
        else:
            # Grouped: at least one must be satisfied
            required_ids = [item.equipment_id for item in items]
            available = [eid for eid in required_ids if eid in user_equipment_ids]
            satisfied = len(available) > 0
            # For PREFERRED, don't block
            if all(item.relation == EquipmentRelation.PREFERRED.value for item in items):
                satisfied = True
            results.append(EquipmentGroupResult(
                group=group_key,
                satisfied=satisfied,
                available_ids=available,
                required_ids=required_ids,
            ))

    return results


# -----------------------------------------------------------------------
# Profile ingredient lookup
# -----------------------------------------------------------------------


def get_profile_ingredient_ids(
    availability: str,
    custom_seasonings: list[str],
    profile_map: dict[str, list[str]],
) -> set[str]:
    """Get the set of ingredient IDs covered by a seasoning profile."""
    if availability == "CUSTOM":
        return set(custom_seasonings)
    return set(profile_map.get(availability, []))


# -----------------------------------------------------------------------
# Classify a single variant
# -----------------------------------------------------------------------


def ingredient_shortfall(requirement, ancestors, related_ids=()):
    if requirement.ingredient_id in related_ids:
        return 0
    if requirement.role == IngredientRole.REQUIRED and is_auxiliary(requirement.ingredient_id, ancestors):
        return min(requirement.importance, 1)
    return requirement.importance


def classify_variant(
    recipe_ingredients: list[RecipeIngredient],
    recipe_equipment: list[RecipeEquipment],
    user_ingredient_ids: set[str],
    user_equipment_ids: set[str],
    profile_ingredient_ids: set[str],
    ingredient_map: dict[str, Ingredient],
    ancestor_map: dict[str, list[str]],
    substitution_map: dict[tuple[str, str], Substitution],
    contexts: frozenset[str] = frozenset(),
    excluded_ids: frozenset[str] = frozenset(),
    related_ids: frozenset[str] = frozenset(),
    resolutions: dict | None = None,
    contextual: frozenset[str] = frozenset(),
) -> tuple[
    AvailabilityStatus,
    list[IngredientMatch],
    list[ResolvedIngredient],
    int,
    list[IngredientMatch],
    list[ResolvedSeasoning],
    list[EquipmentGroupResult],
    list[str],
]:
    """Classify a recipe variant's availability.

    Returns:
        (availability, matched, missing, missing_weight,
         substitutions, missing_seasonings, equipment_results, missing_equipment)
    """
    matched_ingredients: list[IngredientMatch] = []
    missing_ingredients: list[ResolvedIngredient] = []
    substitutions: list[IngredientMatch] = []
    missing_weight = 0
    missing_seasonings: list[ResolvedSeasoning] = []
    exclusion_conflict = False
    food_cost = 0

    if resolutions is None:
        resolutions = {}
        contextual = frozenset(required for (required, _), item in substitution_map.items() if item.context)

    for ri in recipe_ingredients:
        role = IngredientRole(effective_role(ri))

        if role not in (IngredientRole.OPTIONAL, IngredientRole.GARNISH) and ri.ingredient_id in excluded_ids:
            exclusion_conflict = True
        match_contexts = (contexts | {role.value, f"role:{role.value}"}
                          if ri.ingredient_id in contextual else frozenset())
        cache_key = (ri.ingredient_id, role, match_contexts)
        if role in (IngredientRole.CORE, IngredientRole.REQUIRED):
            match = resolutions.get(cache_key)
            if match is None:
                match = resolve_ingredient(
                    ri, user_ingredient_ids, ingredient_map, ancestor_map, substitution_map, match_contexts,
                )
                resolutions[cache_key] = match
            if match.match_type == MatchType.MISSING:
                food_cost += ingredient_shortfall(ri, ancestor_map, related_ids)
                missing_ingredients.append(ResolvedIngredient(
                    recipe_ingredient_id=ri.id,
                    ingredient_id=ri.ingredient_id,
                    role=ri.role,
                    importance=ri.importance,
                    match=None,
                ))
                missing_weight += ri.importance
            else:
                matched_ingredients.append(match)
                if match.match_type == MatchType.SUBSTITUTION:
                    substitutions.append(match)
                    # Check if substitution quality is acceptable for CAN_COOK_NOW
                    if match.substitution_quality not in CAN_COOK_SUBSTITUTIONS:
                        # CHANGES_RECIPE: count as missing for availability
                        missing_ingredients.append(ResolvedIngredient(
                            recipe_ingredient_id=ri.id,
                            ingredient_id=ri.ingredient_id,
                            role=ri.role,
                            importance=ri.importance,
                            match=match,
                        ))
                        food_cost += ingredient_shortfall(ri, ancestor_map, related_ids)
                        missing_weight += ri.importance

        elif role == IngredientRole.SEASONING:
            resolved = resolutions.get(cache_key)
            if resolved is None:
                resolved = resolve_seasoning(
                    ri, user_ingredient_ids, profile_ingredient_ids,
                    ingredient_map, ancestor_map, substitution_map, match_contexts,
                )
                resolutions[cache_key] = resolved
            if resolved.matched:
                if resolved.match_type == MatchType.SUBSTITUTION:
                    subs = find_substitution(
                        ri.ingredient_id,
                        user_ingredient_ids | profile_ingredient_ids,
                        substitution_map, match_contexts,
                    )
                    if subs:
                        _, quality, notes = subs
                        if quality in CAN_COOK_SUBSTITUTIONS:
                            substitutions.append(IngredientMatch(
                                ingredient_id=subs[0],
                                match_type=MatchType.SUBSTITUTION,
                                matched_by=ri.ingredient_id,
                                substitution_quality=quality,
                                substitution_notes=notes,
                            ))
                        else:
                            missing_seasonings.append(resolved)
                            missing_weight += ri.importance
                    else:
                        matched_ingredients.append(IngredientMatch(
                            ingredient_id=ri.ingredient_id,
                            match_type=MatchType.EXACT,
                        ))
                else:
                    matched_ingredients.append(IngredientMatch(
                        ingredient_id=ri.ingredient_id,
                        match_type=MatchType.EXACT if resolved.matched_by is None or resolved.matched_by == "seasoning_profile" else MatchType.HIERARCHY,
                    ))
            else:
                missing_seasonings.append(resolved)
                missing_weight += ri.importance

        elif role in (IngredientRole.OPTIONAL, IngredientRole.GARNISH):
            # Never block CAN_COOK_NOW
            if ri.ingredient_id in user_ingredient_ids:
                matched_ingredients.append(IngredientMatch(
                    ingredient_id=ri.ingredient_id, match_type=MatchType.EXACT,
                ))
            # else: silently skip, no impact on availability

    # Equipment
    equipment_results = resolve_equipment(recipe_equipment, user_equipment_ids)
    missing_equipment = []
    for er in equipment_results:
        if not er.satisfied:
            missing_equipment.extend(er.required_ids)

    # Classify
    has_core_required_missing = any(
        m.role in (IngredientRole.CORE.value, IngredientRole.REQUIRED.value)
        for m in missing_ingredients
    )
    has_sub_quality_issue = any(
        m.substitution_quality == SubstitutionQuality.CHANGES_RECIPE
        for m in substitutions
    )

    if exclusion_conflict:
        availability = AvailabilityStatus.NOT_AVAILABLE
    elif not has_core_required_missing and not has_sub_quality_issue and not missing_equipment and not missing_seasonings:
        availability = AvailabilityStatus.CAN_COOK_NOW
    elif food_cost <= ADD_FEW_THRESHOLD and not has_sub_quality_issue:
        availability = AvailabilityStatus.ADD_FEW_INGREDIENTS
    else:
        availability = AvailabilityStatus.NOT_AVAILABLE

    return (
        availability,
        matched_ingredients,
        missing_ingredients,
        missing_weight,
        substitutions,
        missing_seasonings,
        equipment_results,
        missing_equipment,
    )
