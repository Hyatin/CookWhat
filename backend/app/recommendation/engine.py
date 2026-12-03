"""Main recommendation engine — orchestrates classifier + scorer."""
from collections import defaultdict

from sqlalchemy.orm import Session, selectinload

from backend.app.domain.enums import (
    AvailabilityStatus,
    IngredientRole,
)
from backend.app.domain.localization import resolve_name
from backend.app.domain.models import (
    Dish,
    Ingredient,
    RecipeEquipment,
    RecipeIngredient,
    RecipeVariant,
    Substitution,
)
from backend.app.domain.schemas import (
    DishRecommendation,
    RecommendationRequest,
    RecommendationResult,
    VariantResult,
)
from backend.app.recommendation.classifier import (
    build_ancestor_map,
    classify_variant,
    get_profile_ingredient_ids,
)
from backend.app.recommendation.scorer import ranking_key


class RecommendationEngine:
    def __init__(self, session: Session):
        self.session = session
        self._ingredient_map: dict[str, Ingredient] | None = None
        self._ancestor_map: dict[str, list[str]] | None = None
        self._substitution_map: dict[tuple[str, str], Substitution] | None = None
        self._profile_map: dict[str, list[str]] | None = None

    def _ensure_cache(self) -> None:
        if self._ingredient_map is not None:
            return
        ingredients = self.session.query(Ingredient).all()
        self._ingredient_map = {i.id: i for i in ingredients}
        self._ancestor_map = build_ancestor_map(self._ingredient_map)

        subs = self.session.query(Substitution).all()
        self._substitution_map = {(s.from_ingredient_id, s.to_ingredient_id): s for s in subs}

        from backend.app.domain.models import SeasoningProfile
        profiles = self.session.query(SeasoningProfile).all()
        profile_map: dict[str, list[str]] = {}
        for sp in profiles:
            profile_map.setdefault(sp.availability, []).append(sp.ingredient_id)
        self._profile_map = profile_map

    def recommend(self, request: RecommendationRequest) -> RecommendationResult:
        self._ensure_cache()

        user_ingredient_ids = set(request.user_ingredients) | set(request.staple_ingredients)
        user_equipment_ids = set(request.user_equipment)
        locale = request.locale

        profile_ids = get_profile_ingredient_ids(
            request.seasoning_availability,
            request.custom_seasonings,
            self._profile_map,
        )

        excluded = set(request.excluded_ingredients)
        excluded.update(i for i, ancestors in self._ancestor_map.items()
                        if excluded.intersection(ancestors))
        user_ingredient_ids -= excluded
        profile_ids -= excluded
        session_foods = set(request.user_ingredients) - excluded

        # Get all active variants with their ingredients and equipment
        variants = (
            self.session.query(RecipeVariant)
            .filter(RecipeVariant.status == "active")
            .all()
        )

        # Preload all recipe ingredients and equipment in bulk
        variant_ids = [v.id for v in variants]
        all_ri = self.session.query(RecipeIngredient).filter(
            RecipeIngredient.recipe_id.in_(variant_ids)
        ).all()
        all_re = self.session.query(RecipeEquipment).filter(
            RecipeEquipment.recipe_id.in_(variant_ids)
        ).all()

        ri_by_variant: dict[int, list[RecipeIngredient]] = {}
        for ri in all_ri:
            ri_by_variant.setdefault(ri.recipe_id, []).append(ri)
        re_by_variant: dict[int, list[RecipeEquipment]] = {}
        for re_item in all_re:
            re_by_variant.setdefault(re_item.recipe_id, []).append(re_item)

        # Classify each variant
        by_dish = defaultdict(list)
        for variant in variants:
            recipe_ingredients = ri_by_variant.get(variant.id, [])
            recipe_equipment = re_by_variant.get(variant.id, [])

            (
                availability,
                matched,
                missing,
                missing_weight,
                substitutions,
                missing_seasonings,
                equipment_results,
                missing_equipment,
            ) = classify_variant(
                recipe_ingredients,
                recipe_equipment,
                user_ingredient_ids,
                user_equipment_ids,
                profile_ids,
                self._ingredient_map,
                self._ancestor_map,
                self._substitution_map,
                contexts=frozenset({variant.dish_id, variant.variant_type, f"dish:{variant.dish_id}"}),
                excluded_ids=frozenset(excluded),
            )

            # Count seasonings
            seasoning_count = sum(
                1 for ri in recipe_ingredients
                if ri.role == IngredientRole.SEASONING.value
            )

            total_minutes = None
            if variant.prep_minutes is not None and variant.cook_minutes is not None:
                total_minutes = variant.prep_minutes + variant.cook_minutes

            vr = VariantResult(
                recipe_id=variant.id,
                dish_id=variant.dish_id,
                variant_type=variant.variant_type,
                availability=availability,
                matched_ingredients=matched,
                missing_ingredients=missing,
                missing_weight=missing_weight,
                substitutions=substitutions,
                seasoning_count=seasoning_count,
                missing_seasonings=missing_seasonings,
                equipment_results=equipment_results,
                missing_equipment=missing_equipment,
                total_minutes=total_minutes,
                prep_minutes=variant.prep_minutes, cook_minutes=variant.cook_minutes,
                difficulty=variant.difficulty,
            )

            # Keep the legacy numeric field as a missing-cost indicator.
            vr.score = -float(missing_weight)
            by_dish[variant.dish_id].append(vr)

        groups = {status: [] for status in AvailabilityStatus}
        def rank(variant):
            return ranking_key(variant, request.seasoning_preference, session_foods)

        for dish in self.session.query(Dish).options(selectinload(Dish.names)):
            variants = by_dish.get(dish.id, [])
            for status in AvailabilityStatus:
                eligible = sorted((v for v in variants if v.availability == status), key=rank)
                if eligible:
                    groups[status].append(DishRecommendation(
                        dish.id, resolve_name(dish.names, locale, dish.id),
                        status, eligible[0], eligible,
                    ))
                    break

        for dishes in groups.values():
            dishes.sort(key=lambda d: rank(d.selected_variant))
        return RecommendationResult(
            can_cook_now=groups[AvailabilityStatus.CAN_COOK_NOW],
            add_few_ingredients=groups[AvailabilityStatus.ADD_FEW_INGREDIENTS],
            not_available=groups[AvailabilityStatus.NOT_AVAILABLE],
        )
