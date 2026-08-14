from enum import Enum


class IngredientRole(str, Enum):
    CORE = "CORE"
    REQUIRED = "REQUIRED"
    SEASONING = "SEASONING"
    OPTIONAL = "OPTIONAL"
    GARNISH = "GARNISH"


class Difficulty(str, Enum):
    EASY = "EASY"
    NORMAL = "NORMAL"
    ADVANCED = "ADVANCED"


class SeasoningAvailability(str, Enum):
    BASIC = "BASIC"
    WELL_STOCKED = "WELL_STOCKED"
    CUSTOM = "CUSTOM"


class SeasoningPreference(str, Enum):
    NEUTRAL = "NEUTRAL"
    PREFER_FEWER = "PREFER_FEWER"


class EquipmentRelation(str, Enum):
    REQUIRED = "REQUIRED"
    PREFERRED = "PREFERRED"


class SubstitutionQuality(str, Enum):
    EQUIVALENT = "EQUIVALENT"
    GOOD = "GOOD"
    ACCEPTABLE = "ACCEPTABLE"
    CHANGES_RECIPE = "CHANGES_RECIPE"


class AvailabilityStatus(str, Enum):
    CAN_COOK_NOW = "CAN_COOK_NOW"
    ADD_FEW_INGREDIENTS = "ADD_FEW_INGREDIENTS"
    NOT_AVAILABLE = "NOT_AVAILABLE"


class MatchType(str, Enum):
    EXACT = "EXACT"
    HIERARCHY = "HIERARCHY"
    SUBSTITUTION = "SUBSTITUTION"
    MISSING = "MISSING"


# Importance defaults per role (application layer, not DB)
ROLE_DEFAULT_IMPORTANCE: dict[IngredientRole, int] = {
    IngredientRole.CORE: 5,
    IngredientRole.REQUIRED: 3,
    IngredientRole.SEASONING: 2,
    IngredientRole.OPTIONAL: 1,
    IngredientRole.GARNISH: 1,
}

# Substitution ranking penalties
SUBSTITUTION_PENALTY: dict[SubstitutionQuality, float] = {
    SubstitutionQuality.EQUIVALENT: 0.0,
    SubstitutionQuality.GOOD: 0.1,
    SubstitutionQuality.ACCEPTABLE: 0.3,
}

# ADD_FEW threshold: max missing_weight to qualify
ADD_FEW_THRESHOLD = 6

# Fallback locale order
DEFAULT_LOCALE = "zh-CN"
