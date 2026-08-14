"""Centralized recommendation configuration — no magic numbers elsewhere."""
from backend.app.domain.enums import SubstitutionQuality, ADD_FEW_THRESHOLD

# Substitution ranking penalties
SUBSTITUTION_PENALTY: dict[SubstitutionQuality, float] = {
    SubstitutionQuality.EQUIVALENT: 0.0,
    SubstitutionQuality.GOOD: 0.1,
    SubstitutionQuality.ACCEPTABLE: 0.3,
}

# Substitution qualities that can satisfy CAN_COOK_NOW
CAN_COOK_SUBSTITUTIONS = {
    SubstitutionQuality.EQUIVALENT,
    SubstitutionQuality.GOOD,
    SubstitutionQuality.ACCEPTABLE,
}

# Maximum missing_weight to qualify as ADD_FEW_INGREDIENTS
ADD_FEW_THRESHOLD = ADD_FEW_THRESHOLD

# Ranking weights
RANK_MISSING_WEIGHT = -1.0
RANK_SUBSTITUTION_PENALTY = -1.0
RANK_SEASONING_COUNT_NEUTRAL = 0.0
RANK_SEASONING_COUNT_PREFER_FEWER = -0.5
RANK_DIFFICULTY = -0.3
RANK_TOTAL_MINUTES = -0.01
RANK_EQUIPMENT_MATCH = 0.2
