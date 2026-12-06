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
from backend.app.recommendation.config import ADD_FEW_THRESHOLD
from backend.app.recommendation.scorer import ranking_key


class RecommendationEngine:
    def __init__(self, session: Session):
        self.session = session
        self._ingredient_map: dict[str, Ingredient] | None = None
        self._ancestor_map: dict[str, list[str]] | None = None
        self._substitution_map: dict[tuple[str, str], Substitution] | None = None
        self._snapshot = None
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

    @classmethod
    def from_readonly_catalog(cls, session: Session) -> "RecommendationEngine":
        """Preload the immutable, versioned web catalog once per app lifespan."""
        engine = cls(session)
        engine._ensure_cache()
        engine._snapshot = engine._catalog_rows()
        engine.session = None
        return engine

    def _catalog_rows(self):
        if self._snapshot is not None:
            return self._snapshot
        active = RecipeVariant.status == "active"
        variants = self.session.query(RecipeVariant).filter(active).order_by(RecipeVariant.id).all()
        ingredients = self.session.query(RecipeIngredient).join(RecipeVariant).filter(active)
        equipment = self.session.query(RecipeEquipment).join(RecipeVariant).filter(active)
        ri_by_variant = defaultdict(list)
        re_by_variant = defaultdict(list)
        for requirement in ingredients.order_by(RecipeIngredient.id):
            ri_by_variant[requirement.recipe_id].append(requirement)
        for requirement in equipment.order_by(RecipeEquipment.id):
            re_by_variant[requirement.recipe_id].append(requirement)
        dishes = (
            self.session.query(Dish)
            .filter(self.session.query(RecipeVariant.id).filter(active, RecipeVariant.dish_id == Dish.id).exists())
            .options(selectinload(Dish.names)).order_by(Dish.id).all()
        )
        return variants, ri_by_variant, re_by_variant, dishes

    def recommend(self, request: RecommendationRequest, *, include_unavailable=True) -> RecommendationResult:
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

        variants, ri_by_variant, re_by_variant, catalog_dishes = self._catalog_rows()

        # A requirement that has neither an exact/hierarchy match nor any
        # possible substitute contributes its full importance to missing weight.
        # Ignore substitution context here so only certain misses can prune.
        def possibly_available(ids):
            possible = ids.union(*(self._ancestor_map.get(key, ()) for key in ids))
            possible.update(required for required, substitute in self._substitution_map if substitute in ids)
            return possible

        possible_foods = possibly_available(user_ingredient_ids)
        possible_seasonings = possibly_available(user_ingredient_ids | profile_ids)
        essential = {IngredientRole.CORE.value, IngredientRole.REQUIRED.value, IngredientRole.SEASONING.value}

        by_dish = defaultdict(list)
        for variant in variants:
            recipe_ingredients = ri_by_variant.get(variant.id, [])
            recipe_equipment = re_by_variant.get(variant.id, [])
            if not include_unavailable:
                minimum_missing = sum(
                    ri.importance if ri.ingredient_id not in (
                        possible_seasonings if ri.role == IngredientRole.SEASONING.value else possible_foods
                    ) else min(ri.importance, 0)
                    for ri in recipe_ingredients if ri.role in essential
                )
                if minimum_missing > ADD_FEW_THRESHOLD:
                    continue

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

            if not include_unavailable and availability == AvailabilityStatus.NOT_AVAILABLE:
                continue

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

        for dish in catalog_dishes:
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
