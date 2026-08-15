"""Main recommendation engine — orchestrates classifier + scorer."""
from sqlalchemy.orm import Session

from backend.app.domain.enums import (
    AvailabilityStatus,
    IngredientRole,
    SeasoningPreference,
)
from backend.app.domain.localization import resolve_name
from backend.app.domain.models import (
    Dish,
    Equipment,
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
from backend.app.recommendation.scorer import score_variant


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
        variant_results: dict[int, VariantResult] = {}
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
            )

            # Count seasonings
            seasoning_count = sum(
                1 for ri in recipe_ingredients
                if ri.role == IngredientRole.SEASONING.value
            )

            total_minutes = (variant.prep_minutes or 0) + (variant.cook_minutes or 0)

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
                difficulty=variant.difficulty,
            )

            # Score
            vr.score = score_variant(
                vr, request.seasoning_preference, len(user_ingredient_ids),
            )

            variant_results[variant.id] = vr

        # Aggregate by dish
        dishes = self.session.query(Dish).all()
        dish_map = {d.id: d for d in dishes}

        can_cook: list[DishRecommendation] = []
        add_few: list[DishRecommendation] = []
        not_avail: list[DishRecommendation] = []

        for dish in dishes:
            dish_variants = [
                vr for vr in variant_results.values()
                if vr.dish_id == dish.id
            ]
            if not dish_variants:
                continue

            # Pick best variant by score among eligible
            # Separate by availability status
            can_now = [v for v in dish_variants if v.availability == AvailabilityStatus.CAN_COOK_NOW]
            near = [v for v in dish_variants if v.availability == AvailabilityStatus.ADD_FEW_INGREDIENTS]

            if can_now:
                best = max(can_now, key=lambda v: v.score)
                dish_name = resolve_name(dish.names, locale, dish.id)
                dr = DishRecommendation(
                    dish_id=dish.id,
                    dish_name=dish_name,
                    availability=AvailabilityStatus.CAN_COOK_NOW,
                    selected_variant=best,
                    eligible_variants=can_now,
                )
                can_cook.append(dr)
            elif near:
                best = max(near, key=lambda v: v.score)
                dish_name = resolve_name(dish.names, locale, dish.id)
                dr = DishRecommendation(
                    dish_id=dish.id,
                    dish_name=dish_name,
                    availability=AvailabilityStatus.ADD_FEW_INGREDIENTS,
                    selected_variant=best,
                    eligible_variants=near,
                )
                add_few.append(dr)
            else:
                best = max(dish_variants, key=lambda v: v.score)
                dish_name = resolve_name(dish.names, locale, dish.id)
                dr = DishRecommendation(
                    dish_id=dish.id,
                    dish_name=dish_name,
                    availability=AvailabilityStatus.NOT_AVAILABLE,
                    selected_variant=best,
                    eligible_variants=dish_variants,
                )
                not_avail.append(dr)

        # Sort within groups by score descending
        can_cook.sort(key=lambda d: d.selected_variant.score, reverse=True)
        add_few.sort(key=lambda d: d.selected_variant.score, reverse=True)

        return RecommendationResult(
            can_cook_now=can_cook,
            add_few_ingredients=add_few,
            not_available=not_avail,
        )
