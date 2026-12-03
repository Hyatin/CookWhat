"""Ingestion pipeline data models.

These are intermediate representations used during recipe import.
They are separate from the canonical domain models in backend.app.domain.models.
"""
from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import Optional


# -----------------------------------------------------------------------
# Enums
# -----------------------------------------------------------------------


class NormalizedIngredientStatus(str, enum.Enum):
    """Resolution status for an ingredient after mapping."""

    UNRESOLVED = "UNRESOLVED"
    MAPPED = "MAPPED"
    MANUAL_OVERRIDE = "MANUAL_OVERRIDE"


class ValidationSeverity(str, enum.Enum):
    """Severity of a validation issue."""

    ERROR = "ERROR"
    WARNING = "WARNING"


class RecipeStatus(str, enum.Enum):
    """Lifecycle status of a recipe during ingestion."""

    RAW = "RAW"
    PARSED = "PARSED"
    QUARANTINED = "QUARANTINED"


# -----------------------------------------------------------------------
# Raw recipe (from source discovery)
# -----------------------------------------------------------------------


@dataclass
class RawRecipe:
    """A recipe file as discovered in the source, before parsing."""

    source_id: str
    source_revision: str
    source_path: str
    raw_title: str
    raw_content: str
    content_hash: str
    raw_sections: dict[str, str] = field(default_factory=dict)


# -----------------------------------------------------------------------
# Parsed recipe (after source-specific parsing)
# -----------------------------------------------------------------------


@dataclass
class ParsedIngredientLine:
    """A single ingredient line as parsed from source text."""

    name: str
    quantity_text: Optional[str] = None
    optional_marker: bool = False
    role: Optional[str] = None
    source_text: str = ""


@dataclass
class ParsedStep:
    """A single recipe step as parsed from source text."""

    step_number: int
    instruction: str


@dataclass(frozen=True)
class EquipmentRequirement:
    equipment_id: str
    name_zh: str
    relation: str = "REQUIRED"
    group: Optional[str] = None


@dataclass
class ParsedRecipe:
    """Structured data extracted from a raw recipe by a source parser."""

    title: str
    ingredient_lines: list[ParsedIngredientLine] = field(default_factory=list)
    steps: list[ParsedStep] = field(default_factory=list)
    equipment_lines: list[str] = field(default_factory=list)
    equipment_requirements: list[EquipmentRequirement] = field(default_factory=list)
    description: str = ""
    difficulty_raw: Optional[str] = None
    calories_raw: Optional[str] = None
    servings_raw: Optional[str] = None
    tags: list[str] = field(default_factory=list)


# -----------------------------------------------------------------------
# Normalized recipe (after mapping and normalization)
# -----------------------------------------------------------------------


@dataclass
class NormalizedIngredient:
    """An ingredient after normalization and mapping attempt."""

    source_name: str
    canonical_ingredient_id: Optional[str] = None
    role: str = "REQUIRED"
    role_evidence: str = ""
    source_text: str = ""
    status: NormalizedIngredientStatus = NormalizedIngredientStatus.UNRESOLVED
    quantity_text: Optional[str] = None
    quantity: Optional[float] = None
    unit: Optional[str] = None


@dataclass
class NormalizedStep:
    """A recipe step after normalization."""

    step_number: int
    instruction: str


@dataclass
class ValidationIssue:
    """A single validation finding."""

    code: str
    message: str
    severity: ValidationSeverity = ValidationSeverity.WARNING


@dataclass
class NormalizedRecipe:
    """A recipe fully normalized and ready for validation / publishing."""

    source_id: str
    source_revision: str
    source_path: str
    content_hash: str
    title: str
    ingredients: list[NormalizedIngredient] = field(default_factory=list)
    steps: list[NormalizedStep] = field(default_factory=list)
    equipment: list[str] = field(default_factory=list)
    equipment_requirements: list[EquipmentRequirement] = field(default_factory=list)
    description: str = ""
    difficulty: Optional[str] = None
    prep_minutes: Optional[int] = None
    cook_minutes: Optional[int] = None
    servings: Optional[int] = None
    calories: Optional[int] = None
    tags: list[str] = field(default_factory=list)
    status: RecipeStatus = RecipeStatus.RAW
    issues: list[ValidationIssue] = field(default_factory=list)
    dish_candidate_id: Optional[str] = None
