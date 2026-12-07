"""Recipe relevance uses explicitly selected foods and is independent of feasibility."""

import re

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
# These processing edges support discovery from the generic parent. They do
# not prove the recipe has the needed state or quantity conversion.
PROCESSING_RECALL_EDGES = {
    ("canned_tomatoes", "tomato"), ("canned_chopped_tomatoes", "tomato"),
    ("dried_shiitake", "shiitake"), ("cooked_chestnuts", "栗子"),
    ("cooked_sausage", "sausage"), ("harbin_smoked_sausage", "sausage"),
    ("powdered_gelatin", "吉利丁"),
}
INCOMPATIBLE_PARENT_EDGES = PROCESSING_RECALL_EDGES | {
    ("pancetta", "pork"), ("guanciale", "pork"),
    ("fried_tofu_puffs", "tofu"), ("pressed_tofu", "tofu"),
    ("ingredient-9f4682fa838aabdb", "rice"),
    ("dried_shrimp", "shrimp"), ("dried_shrimp_roe", "shrimp"),
}
# Verified raw cuts and plain tofu with missing catalog parent links.
PARENT_OVERRIDES = {
    "pork_loin": "pork", "ingredient-0fdb97f0fc25cea6": "pork",
    "chicken_thigh": "chicken", "大鸡腿": "chicken",
    "silken_tofu": "tofu",
    "ingredient-89ca01462a3b3077": "cod_fillet",  # A loin is a specific cut of cod fillet.
    "ingredient-9f4682fa838aabdb": "uncooked_rice",  # Arborio rice is raw.
}
# Product categories inferred conservatively from display labels until the
# catalog carries reviewed recipe-type metadata. No dish IDs enter this policy.
COMPONENT_LABEL = re.compile(
    r"^(?:frozen\b|how to\b|basic recipe for\b)|"
    r"\b(?:sauce|dough|pastry|crust|stock|jam|marinade|dressing|glaze|paste|oil|syrup)(?: recipe)?$",
    re.IGNORECASE,
)
COMPLETE_WITH_COMPONENT = re.compile(
    r"\b(?:with|in|over|served with)\b", re.IGNORECASE,
)


def is_component(name):
    return bool(COMPONENT_LABEL.search(name) and not COMPLETE_WITH_COMPONENT.search(name))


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
    generic_foods = selected
    broad_requirements = set()
    if generic_foods:
        for identifier, parents in ancestors.items():
            overlap = generic_foods.intersection(parents)
            if overlap:
                matches.setdefault(identifier, set()).update(overlap)
                broad_requirements.add(identifier)
    for ingredient, parent in PROCESSING_RECALL_EDGES:
        if parent in selected:
            matches.setdefault(ingredient, set()).add(parent)
            broad_requirements.add(ingredient)
    return matches, broad_requirements


def coverage(requirements, selected, matches, substitutions, contexts):
    matched = {}
    exact = set()
    for ingredient, role in requirements:
        related = matches.get(ingredient)
        if related:
            matched[ingredient] = tuple(sorted(related))
            if ingredient in selected:
                exact.add(ingredient)
            continue
        for available in selected:
            sub = substitutions.get((ingredient, available))
            if sub and sub.quality in CAN_COOK_SUBSTITUTIONS and (
                not sub.context or sub.context in contexts or sub.context in (role, f"role:{role}")
            ):
                matched.setdefault(ingredient, tuple())
                matched[ingredient] += (available,)
    return matched, exact
