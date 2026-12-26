"""Public HTTP contracts. IDs are stable, labels follow the requested locale."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Locale = Literal["zh-CN", "en"]
Identifier = Annotated[str, Field(min_length=1, max_length=128)]
IdList = Annotated[list[Identifier], Field(max_length=128)]


class Query(BaseModel):
    model_config = ConfigDict(extra="forbid")
    locale: Locale = "zh-CN"
    user_ingredients: IdList
    staple_ingredients: IdList = []
    excluded_ingredients: IdList = []
    dietary_exclusions: IdList = []
    filter_cuisines: IdList = []
    user_equipment: IdList = []
    seasoning_availability: Literal["BASIC", "WELL_STOCKED", "CUSTOM"] = "BASIC"
    custom_seasonings: IdList = []
    seasoning_preference: Literal["NEUTRAL", "PREFER_FEWER"] = "NEUTRAL"
    use_saved_kitchen: bool = False
    max_minutes: Annotated[int, Field(ge=5, le=480)] | None = None
    filter_difficulty: Literal["EASY", "NORMAL", "ADVANCED"] | None = None
    sort_by: Literal["match", "missing_count", "total_minutes", "total_minutes_desc", "active_minutes"] = "match"
    offset: Annotated[int, Field(ge=0)] = 0
    limit: Annotated[int, Field(ge=1, le=100)] | None = None


class Item(BaseModel):
    id: str
    name: str


class CuisineChoice(Item):
    parent: str | None = None
    names: dict[Locale, str]


class DishImage(BaseModel):
    thumbnail: str
    detail: str
    source_url: str
    author: str
    license: str
    attribution: str


class EquipmentChoice(Item):
    category: str
    parent: str | None = None
    legacy_only: bool = False


class Search(BaseModel):
    status: Literal["exact", "ambiguous", "suggestions", "unknown"]
    items: list[Item]


class Profile(BaseModel):
    id: str
    ingredients: list[Item]


class Missing(Item):
    role: str


class EquipmentGroup(BaseModel):
    options: list[Item]
    satisfied: bool


class Swap(BaseModel):
    required: Item
    available: Item
    quality: str


class DetailSubstitution(Swap):
    ratio: str | None = None


class ReviewedRecipeContent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    description: dict[Locale, str] = Field(default_factory=dict)
    food_safety_notes: dict[Locale, list[str]] = Field(default_factory=dict)
    cooking_tips: dict[Locale, list[str]] = Field(default_factory=dict)


class Card(BaseModel):
    original_locale: str | None = None
    dish_id: str
    name: str
    recipe_id: int
    cuisine: str | None = None
    difficulty: str | None
    estimated_minutes: tuple[int, int] | None = None
    total_minutes: int | None
    active_minutes: int | None = None
    cuisine_id: str | None = None
    image: DishImage | None = None
    functional_tags: list[Item] = Field(default_factory=list)
    seasoning_count: int
    missing: list[Missing]
    missing_weight: int
    confirm_ingredients: list[Item] = Field(default_factory=list)
    used_selected: list[Item] = Field(default_factory=list)
    supporting_selected: list[Item] = Field(default_factory=list)
    allergen_status: Literal["unverified"] | None = None
    equipment_groups: list[EquipmentGroup]
    substitutions: list[Swap]


class Groups(BaseModel):
    can_cook_now: list[Card]
    add_few_ingredients: list[Card]
    related: list[Card] = Field(default_factory=list)


class PagedGroups(Groups):
    totals: dict[str, int]


class Component(Item):
    role: str
    quantity: float | None
    unit: str | None
    quantity_text: str | None
    notes: str | None = None


class Source(BaseModel):
    name: str
    attribution: str | None
    url: str | None
    license: str | None
    revision: str | None
    source_path: str | None = None
    content_hash: str | None = None


class Tool(Item):
    relation: str
    group: str | None


class Detail(BaseModel):
    original_locale: str | None = None
    recipe_id: int
    name: str
    variant: str
    servings: int | None
    requested_servings: int | None = None
    cuisine: str | None = None
    difficulty: str | None
    prep_minutes: int | None
    cook_minutes: int | None
    estimated_minutes: tuple[int, int] | None = None
    total_minutes: int | None
    active_minutes: int | None = None
    cuisine_id: str | None = None
    image: DishImage | None = None
    functional_tags: list[Item] = Field(default_factory=list)
    ingredients: list[Component]
    steps: list[str]
    step_tips: list[str | None] = []
    description: str | None = None
    food_safety_notes: list[str] = Field(default_factory=list)
    allergen_status: Literal["unverified"] = "unverified"
    known_allergen_groups: list[str] = Field(default_factory=list)
    cooking_tips: list[str] = Field(default_factory=list)
    substitutions: list[DetailSubstitution] = Field(default_factory=list)
    equipment: list[Tool]
    source: Source


class Health(BaseModel):
    status: str


class VisionStatus(BaseModel):
    available: bool
    provider: str | None
    experimental: bool


class Candidate(Item):
    confidence: float


class Box(BaseModel):
    x1: float
    y1: float
    x2: float
    y2: float


class Detection(BaseModel):
    status: str
    bbox: Box
    candidates: list[Candidate]


class Photo(BaseModel):
    provider: str
    experimental: bool
    detections: list[Detection]
