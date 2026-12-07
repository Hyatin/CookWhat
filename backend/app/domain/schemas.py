from dataclasses import dataclass, field

from backend.app.domain.enums import (
    AvailabilityStatus,
    Difficulty,
    MatchType,
    SeasoningPreference,
    SubstitutionQuality,
)


@dataclass
class IngredientMatch:
    ingredient_id: str
    match_type: MatchType
    matched_by: str | None = None  # e.g. substitution from_ingredient_id
    substitution_quality: SubstitutionQuality | None = None
    substitution_notes: str | None = None


@dataclass
class ResolvedIngredient:
    """Result of resolving a single recipe ingredient requirement."""
    recipe_ingredient_id: int
    ingredient_id: str
    role: str
    importance: int
    match: IngredientMatch | None = None  # None = MISSING


@dataclass
class ResolvedSeasoning:
    ingredient_id: str
    matched: bool
    match_type: MatchType | None = None
    matched_by: str | None = None


@dataclass
class EquipmentGroupResult:
    group: str | None  # None = independent
    satisfied: bool
    available_ids: list[str] = field(default_factory=list)
    required_ids: list[str] = field(default_factory=list)


@dataclass
class VariantResult:
    recipe_id: int
    dish_id: str
    variant_type: str
    availability: AvailabilityStatus
    matched_ingredients: list[IngredientMatch] = field(default_factory=list)
    missing_ingredients: list[ResolvedIngredient] = field(default_factory=list)
    missing_weight: int = 0
    substitutions: list[IngredientMatch] = field(default_factory=list)
    seasoning_count: int = 0
    missing_seasonings: list[ResolvedSeasoning] = field(default_factory=list)
    equipment_results: list[EquipmentGroupResult] = field(default_factory=list)
    missing_equipment: list[str] = field(default_factory=list)
    quantity_warnings: list[str] = field(default_factory=list)
    total_minutes: int | None = None
    estimated_minutes: tuple[int, int] | None = None
    prep_minutes: int | None = None
    cook_minutes: int | None = None
    difficulty: str | None = None
    score: float = 0.0
    used_selected_ids: tuple[str, ...] = ()
    supporting_selected_ids: tuple[str, ...] = ()
    required_supporting_matches: int = 0
    confirm_ingredient_ids: tuple[str, ...] = ()
    utilization: float = 0.0
    core_coverage: float = 0.0
    required_coverage: float = 0.0
    primary_matches: int = 0
    exact_primary_matches: int = 0
    component: bool = False
    primary_missing: int = 0
    missing_primary_ids: frozenset[str] = frozenset()
    ordinary_missing: int = 0


@dataclass
class DishRecommendation:
    dish_id: str
    dish_name: str
    availability: AvailabilityStatus
    selected_variant: VariantResult
    eligible_variants: list[VariantResult] = field(default_factory=list)


@dataclass
class RecommendationResult:
    can_cook_now: list[DishRecommendation] = field(default_factory=list)
    add_few_ingredients: list[DishRecommendation] = field(default_factory=list)
    not_available: list[DishRecommendation] = field(default_factory=list)
    related: list[DishRecommendation] = field(default_factory=list)


@dataclass
class RecommendationRequest:
    user_ingredients: list[str]  # ingredient IDs
    staple_ingredients: list[str] = field(default_factory=list)
    seasoning_availability: str = "BASIC"  # SeasoningAvailability value
    custom_seasonings: list[str] = field(default_factory=list)
    user_equipment: list[str] = field(default_factory=list)
    seasoning_preference: SeasoningPreference = SeasoningPreference.NEUTRAL
    locale: str = "zh-CN"
    excluded_ingredients: list[str] = field(default_factory=list)
    dietary_exclusions: list[str] = field(default_factory=list)
    max_minutes: int | None = None
    filter_difficulty: str | None = None
    filter_cuisines: frozenset[str] = frozenset()
