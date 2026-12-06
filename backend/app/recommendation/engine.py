"""Main recommendation engine — orchestrates classifier + scorer."""
from collections import defaultdict

from sqlalchemy.orm import Session, selectinload

from backend.app.domain.enums import AvailabilityStatus, IngredientRole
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
    ingredient_shortfall,
)
from backend.app.recommendation.config import ADD_FEW_THRESHOLD
from backend.app.recommendation.relevance import (
    COMPONENT_DISHES, FOOD_ROLES, PANTRY, SEASONING_IDS, coverage, effective_role,
    primary_requirements, selected_matches,
)
from backend.app.recommendation.scorer import ranking_key, relevance_key


class RecommendationEngine:
    def __init__(self, session: Session):
        self.session = session
        self._ingredient_map: dict[str, Ingredient] | None = None
        self._ancestor_map: dict[str, list[str]] | None = None
        self._substitution_map: dict[tuple[str, str], Substitution] | None = None
        self._snapshot = None
        self._primary_by_variant = None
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
        engine._primary_by_variant = {
            key: primary_requirements(items, engine._ancestor_map)
            for key, items in engine._snapshot[1].items()
        }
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

        user_ingredient_ids = set(request.user_ingredients) | set(request.staple_ingredients) | PANTRY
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
        session_foods = (set(request.user_ingredients or request.staple_ingredients) - excluded) - PANTRY - SEASONING_IDS
        redundant = {parent for child in session_foods for parent in self._ancestor_map.get(child, ())}
        session_foods -= redundant
        selected, related_ids = selected_matches(session_foods, self._ancestor_map)

        variants, ri_by_variant, re_by_variant, catalog_dishes = self._catalog_rows()

        # A requirement that has neither an exact/hierarchy match nor any
        # possible substitute contributes its full importance to missing weight.
        # Ignore substitution context here so only certain misses can prune.
        def possibly_available(ids):
            possible = ids.union(*(self._ancestor_map.get(key, ()) for key in ids))
            possible.update(required for required, substitute in self._substitution_map if substitute in ids)
            return possible

        possible_foods = possibly_available(user_ingredient_ids)

        excluded = frozenset(excluded)
        related_ids = frozenset(related_ids)
        by_dish = defaultdict(list)
        for variant in variants:
            recipe_ingredients = ri_by_variant.get(variant.id, [])
            recipe_equipment = re_by_variant.get(variant.id, [])
            contexts = frozenset({variant.dish_id, variant.variant_type, f"dish:{variant.dish_id}"})
            primary = (self._primary_by_variant.get(variant.id, ()) if self._primary_by_variant is not None
                       else primary_requirements(recipe_ingredients, self._ancestor_map))
            hits, exact = coverage(primary, session_foods, selected, self._substitution_map, contexts)
            if not include_unavailable:
                if not hits:
                    continue
                minimum_missing = sum(
                    ingredient_shortfall(ri, self._ancestor_map, related_ids)
                    for ri in recipe_ingredients
                    if effective_role(ri) in FOOD_ROLES and ri.ingredient_id not in possible_foods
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
                contexts=contexts,
                excluded_ids=excluded,
                related_ids=related_ids,
            )

            if not hits:
                availability = AvailabilityStatus.NOT_AVAILABLE
            if not include_unavailable and availability == AvailabilityStatus.NOT_AVAILABLE:
                continue

            # Count seasonings
            seasoning_count = sum(
                1 for ri in recipe_ingredients
                if effective_role(ri) == IngredientRole.SEASONING
            )

            total_minutes = None
            if variant.prep_minutes is not None and variant.cook_minutes is not None:
                total_minutes = variant.prep_minutes + variant.cook_minutes

            primary_ids = {i for i, role in primary if role == IngredientRole.CORE} or {i for i, _ in primary}
            missing_ids = {m.recipe_ingredient_id for m in missing}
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
                primary_matches=hits,
                exact_primary_matches=exact,
                component=variant.dish_id in COMPONENT_DISHES,
                primary_missing=sum(m.ingredient_id in primary_ids for m in missing),
                missing_primary_ids=frozenset(m.ingredient_id for m in missing if m.ingredient_id in primary_ids),
                ordinary_missing=sum(ingredient_shortfall(ri, self._ancestor_map)
                                     for ri in recipe_ingredients
                                     if ri.id in missing_ids and ri.ingredient_id not in primary_ids),
            )

            # Keep the legacy numeric field as a missing-cost indicator.
            vr.score = -float(missing_weight)
            by_dish[variant.dish_id].append(vr)

        groups = {status: [] for status in AvailabilityStatus}
        def rank(variant):
            return ranking_key(variant, request.seasoning_preference)

        for dish in catalog_dishes:
            variants = by_dish.get(dish.id, [])
            relevant = [v for v in variants if v.availability != AvailabilityStatus.NOT_AVAILABLE]
            if relevant:
                best = min(relevance_key(v) for v in relevant)
                variants = [v for v in relevant if relevance_key(v) == best]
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
