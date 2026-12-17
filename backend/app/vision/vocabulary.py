"""Vision vocabulary — loads and manages the vision-eligible ingredient set."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class VisionIngredient:
    """An ingredient eligible for visual recognition."""
    ingredient_id: str
    prompts: list[str] = field(default_factory=list)
    category: str = ""  # visual, ambiguous, etc.


@dataclass
class LabelMapping:
    """Mapping from model output label to canonical ingredient ID."""
    label: str
    ingredient_id: str


class VisionVocabulary:
    """Loads and provides access to the vision ingredient vocabulary and label mappings."""

    def __init__(self, vocabulary_path: Path, mappings_path: Path):
        self._ingredients: dict[str, VisionIngredient] = {}
        self._label_map: dict[str, str] = {}  # label → ingredient_id
        self._prompts: dict[str, list[str]] = {}  # ingredient_id → prompts
        self._load_vocabulary(vocabulary_path)
        self._load_mappings(mappings_path)

    def _load_vocabulary(self, path: Path) -> None:
        with open(path) as f:
            data = json.load(f)

        for cat_name, cat_data in data["categories"].items():
            if cat_name in ("packaged_or_liquid", "not_visual", "abstract_parent"):
                continue
            ingredients = cat_data.get("ingredients", [])
            for item in ingredients:
                if isinstance(item, str):
                    continue
                ing_id = item["id"]
                prompts = item.get("prompts", [])
                self._ingredients[ing_id] = VisionIngredient(
                    ingredient_id=ing_id,
                    prompts=prompts,
                    category=cat_name,
                )
                self._prompts[ing_id] = prompts

    def _load_mappings(self, path: Path) -> None:
        with open(path) as f:
            data = json.load(f)
        for label, ing_id in data["mappings"].items():
            self._label_map[label.lower()] = ing_id

    def is_vision_eligible(self, ingredient_id: str) -> bool:
        return ingredient_id in self._ingredients

    def get_prompts(self, ingredient_id: str) -> list[str]:
        return self._prompts.get(ingredient_id, [])

    def get_all_prompts(self) -> dict[str, list[str]]:
        """Returns {ingredient_id: [prompts]} for all vision-eligible ingredients."""
        return dict(self._prompts)

    def map_label(self, label: str) -> str | None:
        """Map a model output label to a canonical ingredient ID, or None."""
        return self._label_map.get(label.lower().strip())

    def get_ingredient(self, ingredient_id: str) -> VisionIngredient | None:
        return self._ingredients.get(ingredient_id)

    @property
    def ingredient_ids(self) -> list[str]:
        return list(self._ingredients.keys())

    @property
    def count(self) -> int:
        return len(self._ingredients)
