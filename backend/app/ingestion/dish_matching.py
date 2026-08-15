"""Dish matching — map imported recipes to existing canonical dishes."""
from __future__ import annotations

import json
import re
from pathlib import Path

from backend.app.ingestion.models import NormalizedRecipe

DATA_DIR = Path(__file__).resolve().parents[3] / "data"


def normalize_dish_name(name: str) -> str:
    """Normalize a dish name for comparison.

    Remove common suffixes, normalize whitespace, lowercase.
    """
    # Remove common suffixes
    suffixes = ["的做法", "做法", "菜谱", "食谱"]
    result = name
    for suffix in suffixes:
        result = result.replace(suffix, "")
    # Normalize whitespace
    result = re.sub(r"\s+", "", result)
    return result.strip()


def match_dish(
    recipe: NormalizedRecipe,
    existing_dishes: dict[str, list[str]],
    source_overrides: dict[str, str] | None = None,
) -> str | None:
    """Try to match a recipe title to an existing canonical dish ID.

    Args:
        recipe: The normalized recipe
        existing_dishes: dict of dish_id → [zh-CN names, aliases]
        source_overrides: source-specific title → dish_id overrides

    Returns:
        dish_id if matched, None if new dish needed.
    """
    title = recipe.title
    overrides = source_overrides or {}

    # 1. Source-specific override
    if title in overrides:
        return overrides[title]

    # 2. Exact normalized name match
    normalized_title = normalize_dish_name(title)
    for dish_id, names in existing_dishes.items():
        for name in names:
            if normalize_dish_name(name) == normalized_title:
                return dish_id

    # 3. Exact alias match (case-insensitive)
    title_lower = title.lower()
    for dish_id, names in existing_dishes.items():
        for name in names:
            if name.lower() == title_lower:
                return dish_id

    # 4. No match — new dish
    return None


def load_dish_overrides(source_id: str) -> dict[str, str]:
    """Load source-specific dish name → dish_id overrides."""
    override_path = DATA_DIR / "mappings" / source_id / "recipe_overrides.json"
    if override_path.exists():
        with open(override_path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data.get("dish_overrides", {})
    return {}
