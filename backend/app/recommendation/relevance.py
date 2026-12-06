"""Recipe relevance uses explicitly selected foods and is independent of feasibility."""

from backend.app.domain.enums import IngredientRole
from backend.app.recommendation.config import CAN_COOK_SUBSTITUTIONS

FOOD_ROLES = {IngredientRole.CORE, IngredientRole.REQUIRED}
# These legacy IDs are practical cooking auxiliaries when a recipe marks them REQUIRED.
AUXILIARIES = {
    "water", "stock", "starch", "corn_starch", "potato_starch", "tapioca_starch",
    "cooking_oil", "salt", "sugar", "scallion", "green_onion", "ginger", "garlic",
    "all_purpose_flour", "wheat_flour", "bread_crumbs", "breadcrumbs",
    "葱", "姜", "蒜", "小葱", "大蒜", "菜籽油",
}
PANTRY = {"water"}
SEASONING_IDS = {
    "salt", "sugar", "cooking_oil", "菜籽油", "black_pepper", "cooking_wine",
    "soy_sauce", "light_soy_sauce", "dark_soy_sauce", "oyster_sauce",
    "sesame_oil", "vinegar", "ketchup",
}
PREFERENCE_FAMILIES = {"beef", "pork", "chicken", "lamb", "tofu", "noodles"}
# These forms relate to fresh tomato in searches, but cannot satisfy a fresh requirement.
TOMATO_FORMS = {"canned_tomatoes", "canned_chopped_tomatoes"}

# A subtype is a valid source of the generic raw ingredient only within
# the same preparation state.
INCOMPATIBLE_PARENT_EDGES = {
    ("canned_tomatoes", "tomato"), ("pancetta", "pork"), ("guanciale", "pork"),
    ("fried_tofu_puffs", "tofu"), ("pressed_tofu", "tofu"),
}
# Verified raw cuts and plain tofu with missing catalog parent links.
PARENT_OVERRIDES = {
    "pork_loin": "pork", "ingredient-0fdb97f0fc25cea6": "pork",
    "chicken_thigh": "chicken", "大鸡腿": "chicken",
    "silken_tofu": "tofu",
}
COMPONENT_DISHES = frozenset({
    "吐司果酱", "油酥", "草莓酱", "酸梅汤半成品加工", "番茄红酱",
    "速冻水饺", "速冻汤圆", "速冻馄饨", "披萨饼皮",
    "dish-6fd3a5d03e45514f", "dish-7b21e255b64f68ad", "dish-69f54a494a8cb00f",
    "dish-61b2d45c7b2fe739", "dish-7078cf9074bd1208", "dish-4f4ecbd0c8485618",
    "dish-b5fa2fb168527856", "dish-1edeaf04ff224bc1", "dish-26ac0c86e8b109c0",
    "dish-da54fcef9a931b30", "dish-0877c642abc633a8", "dish-eff8189103e7f317",
    "dish-94856b0055a58e7f", "dish-c54c716c831ab6e2", "dish-0d4863b0848ee527",
    "dish-8f8a9c4190caecfd", "dish-91918c3d135a782b", "dish-8e3bd862cbe49016",
    "dish-f38cfa3788ac8877", "dish-9e09c997468f6603", "dish-db32f832251ac9d0",
    "dish-851a269a1691b08a", "dish-f7036d59195cf457", "dish-7e98248852dfe23a",
    "dish-ff52d14d709995c7", "dish-8c6ecef35a916804", "dish-7ce92054217641d6",
    "dish-3eb17eebe9150b28", "dish-420cbba80cb86097", "dish-2b38a84ea5bd62d5",
})


def is_auxiliary(identifier, ancestors):
    return identifier in AUXILIARIES or bool(AUXILIARIES.intersection(ancestors.get(identifier, ())))


def effective_role(requirement):
    role = requirement.role
    if role in FOOD_ROLES and requirement.ingredient_id in SEASONING_IDS:
        return IngredientRole.SEASONING
    return role


def primary_requirements(ingredients, ancestors):
    return tuple((item.ingredient_id, item.role) for item in ingredients
                 if effective_role(item) in FOOD_ROLES
                 and (item.role == IngredientRole.CORE or not is_auxiliary(item.ingredient_id, ancestors)))


def selected_matches(selected, ancestors):
    """Match both directions for relevance. Availability uses child-to-parent only."""
    matches = {identifier: {identifier} for identifier in selected}
    for identifier in selected:
        for parent in ancestors.get(identifier, ()):
            matches.setdefault(parent, set()).add(identifier)
    generic_foods = selected.intersection(PREFERENCE_FAMILIES)
    broad_requirements = set()
    if generic_foods:
        for identifier, parents in ancestors.items():
            overlap = generic_foods.intersection(parents)
            if overlap:
                matches.setdefault(identifier, set()).update(overlap)
                broad_requirements.add(identifier)
    # Fresh and plain canned tomatoes are useful for discovering cooked dishes.
    if "tomato" in selected:
        for identifier in TOMATO_FORMS:
            matches.setdefault(identifier, set()).add("tomato")
            broad_requirements.add(identifier)
    return matches, broad_requirements


def coverage(requirements, selected, matches, substitutions, contexts):
    matched = set()
    exact = 0
    for ingredient, role in requirements:
        related = matches.get(ingredient)
        if related:
            matched.update(related)
            exact += ingredient in selected
            continue
        for available in selected:
            sub = substitutions.get((ingredient, available))
            if sub and sub.quality in CAN_COOK_SUBSTITUTIONS and (
                not sub.context or sub.context in contexts or sub.context in (role, f"role:{role}")
            ):
                matched.add(available)
    return len(matched), exact
