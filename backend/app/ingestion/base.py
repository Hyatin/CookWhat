"""Base importer interface — source-agnostic pipeline contract."""
from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from backend.app.ingestion.models import (
    NormalizedRecipe,
    ParsedRecipe,
    RawRecipe,
)


class RecipeSourceImporter(ABC):
    """Abstract base for recipe source importers.

    Pipeline: discover → parse → normalize
    """

    source_id: str

    @abstractmethod
    def discover(self, source_path: Path) -> list[RawRecipe]:
        """Find all recipe files in the source and return RawRecipe objects."""
        ...

    @abstractmethod
    def parse(self, raw: RawRecipe) -> ParsedRecipe | None:
        """Parse a single raw recipe into structured ParsedRecipe.

        Returns None only if the file is not a recipe (e.g. README).
        Raises or returns a ParsedRecipe with issues for malformed recipes.
        """
        ...

    @abstractmethod
    def normalize(self, parsed: ParsedRecipe) -> NormalizedRecipe:
        """Normalize a parsed recipe into canonical domain representation.

        Unresolved fields should be left as None/UNRESOLVED, not invented.
        """
        ...
