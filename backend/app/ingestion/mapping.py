"""Ingredient mapping and quantity parsing.

Resolves free-text ingredient names to canonical ingredient IDs,
and parses Chinese-style quantity strings into numeric values.
"""
from __future__ import annotations

import re
from typing import Optional

from backend.app.ingestion.models import NormalizedIngredientStatus


class IngredientMapper:
    """Maps ingredient source names to canonical ingredient IDs.

    Resolution order:
      1. Source-specific override (exact match)
      2. Canonical ID (exact match, case-insensitive)
      3. Alias (exact match)
      4. Fuzzy / substring (future)
      5. UNRESOLVED
    """

    def __init__(
        self,
        canonical_ids: set[str],
        aliases: dict[str, list[str]],
        source_map: Optional[dict[str, str]] = None,
        role_hints: Optional[dict[str, list[str]]] = None,
    ) -> None:
        self._canonical_ids = {cid.lower() for cid in canonical_ids}
        self._source_map = source_map or {}
        # alias_text → canonical_id
        self._alias_to_id: dict[str, str] = {}
        for canonical_id, alias_list in aliases.items():
            for alias in alias_list:
                self._alias_to_id[alias] = canonical_id
        # canonical_id → role
        self._role_hints: dict[str, str] = {}
        if role_hints:
            for role, ids in role_hints.items():
                for cid in ids:
                    self._role_hints[cid] = role

    def map_ingredient(self, name: str) -> tuple[Optional[str], NormalizedIngredientStatus, float]:
        """Map a source ingredient name to (canonical_id, status, confidence).

        Returns (None, UNRESOLVED, 0.0) if no match found.
        """
        if not name:
            return None, NormalizedIngredientStatus.UNRESOLVED, 0.0

        # 1. Source-specific override
        if name in self._source_map:
            return self._source_map[name], NormalizedIngredientStatus.MANUAL_OVERRIDE, 1.0

        # 2. Exact canonical ID (case-insensitive)
        lower = name.lower()
        if lower in self._canonical_ids:
            return lower, NormalizedIngredientStatus.MAPPED, 1.0

        # 3. Alias match
        if name in self._alias_to_id:
            return self._alias_to_id[name], NormalizedIngredientStatus.MAPPED, 0.9

        # 4. No match
        return None, NormalizedIngredientStatus.UNRESOLVED, 0.0

    def get_role_hint(self, canonical_id: str) -> Optional[str]:
        """Return the role hint for a canonical ingredient, or None."""
        return self._role_hints.get(canonical_id)


class QuantityParser:
    """Parse Chinese-style quantity strings into (value, unit)."""

    # Chinese unit → canonical unit
    _UNIT_MAP = {
        "克": "g",
        "公斤": "kg",
        "斤": "kg",
        "两": "g",
        "毫升": "ml",
        "升": "l",
        "个": "piece",
        "只": "piece",
        "根": "piece",
        "块": "piece",
        "片": "piece",
        "颗": "piece",
        "棵": "piece",
        "把": "piece",
        "段": "piece",
        "碗": "bowl",
        "盘": "plate",
        "汤匙": "tbsp",
        "勺": "tbsp",
        "茶匙": "tsp",
        "滴": "drop",
    }

    # Ambiguous quantities → no numeric value
    _AMBIGUOUS = {"适量", "少许", "若干", "一些"}

    # Number pattern: digits, decimal, fraction
    _NUM_RE = re.compile(
        r"(\d+(?:\.\d+)?(?:/\d+(?:\.\d+)?)?)"
    )

    @classmethod
    def parse(cls, text: Optional[str]) -> tuple[Optional[float], Optional[str]]:
        """Parse quantity text into (value, unit).

        Returns (None, None) for ambiguous or unparseable quantities.
        """
        if not text:
            return None, None

        text = text.strip()

        # Check ambiguous
        for amb in cls._AMBIGUOUS:
            if amb in text:
                return None, None

        # Check range patterns like "2-3 个"
        if re.search(r"\d+\s*[-~]\s*\d+", text):
            return None, None

        # Extract number
        m = cls._NUM_RE.search(text)
        if not m:
            return None, None

        num_str = m.group(1)

        # Handle fraction
        if "/" in num_str:
            parts = num_str.split("/")
            try:
                value = float(parts[0]) / float(parts[1])
            except (ValueError, ZeroDivisionError):
                return None, None
        else:
            try:
                value = float(num_str)
            except ValueError:
                return None, None

        # Extract unit (text after the number)
        after_num = text[m.end():].strip()

        # Try Chinese unit match (longest first to avoid "l" matching before "ml")
        for zh_unit, canon_unit in sorted(cls._UNIT_MAP.items(), key=lambda x: -len(x[0])):
            if zh_unit in after_num:
                return value, canon_unit

        # Try direct English unit (longest first)
        for canon_unit in sorted(set(cls._UNIT_MAP.values()), key=len, reverse=True):
            if canon_unit in after_num:
                return value, canon_unit

        # No unit found — still return the value
        return value, None
