"""Main recommendation engine — orchestrates classifier + scorer."""
from collections import defaultdict
from types import SimpleNamespace

from sqlalchemy import inspect, text
from sqlalchemy.orm import Session, selectinload

from backend.app.domain.enums import AvailabilityStatus, IngredientRole
from backend.app.domain.localization import resolve_name
from backend.app.domain.models import (
    Dish,
    Ingredient,
    RecipeEquipment,
    RecipeIngredient,
    RecipeStep,
    RecipeStepText,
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
from backend.app.recommendation.dietary import EXCLUSION_LINKS, load_composition_evidence
from backend.app.recommendation.relevance import (
    FOOD_ROLES, PANTRY, SEASONING_IDS, coverage, effective_role, is_component,
    primary_requirements, selected_matches,
)
from backend.app.recommendation.scorer import ranking_key, relevance_key
from backend.app.recommendation.timing import total_time


class RecommendationEngine:
    def __init__(self, session: Session):
        self.session = session
        self._cache_ready = False
        self._ingredient_map: dict[str, Ingredient] = {}
        self._ancestor_map: dict[str, list[str]] = {}
        self._substitution_map: dict[tuple[str, str], Substitution] = {}
        self._snapshot: tuple[list, dict, dict, list] | None = None
        self._primary_by_variant: dict[int, tuple] | None = None
        self._requirement_index: dict[str, set[int]] | None = None
        self._variants_by_id: dict[int, SimpleNamespace] = {}
        self._dishes_by_id: dict[str, SimpleNamespace] = {}
        self._requirement_stats: dict[int, tuple[int, int]] = {}
        self._component_ids: frozenset[str] = frozenset()
        self._equivalent: dict[str, set[str]] = {}
        self._editorial_times: dict[int, tuple[int | None, tuple[int, int] | None]] | None = None
        self._profile_map: dict[str, list[str]] = {}
        self._known_allergens, self._unknown_composition = load_composition_evidence()

    def _ensure_cache(self) -> None:
        if self._cache_ready:
            return
        ingredients = self.session.query(Ingredient).all()
        self._ingredient_map = {i.id: i for i in ingredients}
        self._ancestor_map = build_ancestor_map(self._ingredient_map)

        subs = self.session.query(Substitution).all()
        self._substitution_map = {(s.from_ingredient_id, s.to_ingredient_id): s for s in subs}

        if inspect(self.session.connection()).has_table("ingredient_canonical_compatibility"):
            equivalent: dict[str, set[str]] = defaultdict(set)
            for legacy, canonical in self.session.execute(text(
                "SELECT legacy_id, canonical_id FROM ingredient_canonical_compatibility"
            )):
                equivalent[canonical].update((legacy, canonical))
            self._equivalent = {item: members for members in equivalent.values() for item in members}

        from backend.app.domain.models import SeasoningProfile
        profiles = self.session.query(SeasoningProfile).all()
        profile_map: dict[str, list[str]] = {}
        for sp in profiles:
            profile_map.setdefault(sp.availability, []).append(sp.ingredient_id)
        self._profile_map = profile_map
        self._cache_ready = True

    @classmethod
    def from_readonly_catalog(cls, session: Session) -> "RecommendationEngine":
        """Preload the immutable, versioned web catalog once per app lifespan."""
        engine = cls(session)
        engine._ensure_cache()
        recipe_variants = [SimpleNamespace(**row) for row in session.execute(text("SELECT id,dish_id,variant_type,difficulty,prep_minutes,cook_minutes FROM recipe_variants WHERE status='active' ORDER BY id")).mappings()]
        recipe_ingredients = defaultdict(list)
        for row in session.execute(text("SELECT i.recipe_id,i.id,i.ingredient_id,i.role,i.importance FROM recipe_ingredients i JOIN recipe_variants v ON v.id=i.recipe_id WHERE v.status='active' ORDER BY i.id")):
            recipe_ingredients[row[0]].append(SimpleNamespace(id=row[1],ingredient_id=row[2],role=row[3],importance=row[4]))
        recipe_equipment = defaultdict(list)
        for row in session.execute(text("SELECT e.recipe_id,e.equipment_id,e.relation,e.requirement_group FROM recipe_equipment e JOIN recipe_variants v ON v.id=e.recipe_id WHERE v.status='active' ORDER BY e.id")):
            recipe_equipment[row[0]].append(SimpleNamespace(equipment_id=row[1],relation=row[2],requirement_group=row[3]))
        dish_records = {identifier: SimpleNamespace(id=identifier,names=[]) for identifier in {v.dish_id for v in recipe_variants}}
        for row in session.execute(text("SELECT dish_id,locale,name,is_primary FROM dish_names ORDER BY id")):
            if row[0] in dish_records:
                dish_records[row[0]].names.append(SimpleNamespace(locale=row[1],name=row[2],is_primary=row[3]))
        dishes = [dish_records[key] for key in sorted(dish_records)]
        engine._snapshot = recipe_variants, recipe_ingredients, recipe_equipment, dishes
        engine._variants_by_id = {v.id: v for v in recipe_variants}
        engine._dishes_by_id = {d.id: d for d in dishes}
        engine._requirement_stats = {
            key: engine._summarize_requirements(items) for key, items in recipe_ingredients.items()
        }
        engine._primary_by_variant = {
            key: primary_requirements(items, engine._ancestor_map)
            for key, items in engine._snapshot[1].items()
        }
        index = defaultdict(set)
        for recipe_id, requirements in engine._primary_by_variant.items():
            for ingredient_id, _ in requirements:
                index[ingredient_id].add(recipe_id)
        engine._requirement_index = dict(index)
        engine._component_ids = frozenset(d.id for d in engine._snapshot[3]
                                          if is_component(resolve_name(d.names, "en", d.id)))
        tips = engine._read_editorial_times()
        engine._editorial_times = {v.id: total_time(v, tips.get(v.id)) for v in recipe_variants}
        if inspect(session.connection()).has_table("phase_ii_frozen_recipe"):
            for recipe_id, minutes in session.execute(text("SELECT recipe_id,total_minutes FROM phase_ii_frozen_recipe")):
                engine._editorial_times[recipe_id] = (minutes, None)
            engine._unknown_composition = engine._unknown_composition | frozenset(identifier for identifier in engine._ingredient_map if identifier.startswith(("flash:", "phase2:")))
        engine.session = None
        return engine

    def _summarize_requirements(self, ingredients):
        roles = tuple(effective_role(item) for item in ingredients)
        return roles.count(IngredientRole.SEASONING), sum(role in FOOD_ROLES for role in roles)

    def _read_editorial_times(self):
        return dict(self.session.query(RecipeStep.recipe_id, RecipeStepText.tips)
                    .join(RecipeStepText, RecipeStep.id == RecipeStepText.step_id)
                    .join(RecipeVariant, RecipeVariant.id == RecipeStep.recipe_id)
                    .filter(RecipeVariant.status == "active", RecipeStep.step_number == 1,
                            RecipeStepText.locale == "en").all())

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

    def recommend(self, request: RecommendationRequest, *, include_unavailable=True, explain=None, include_related=False, exclude_recipe_ids=frozenset()) -> RecommendationResult:
        self._ensure_cache()

        user_ingredient_ids = set(request.user_ingredients) | set(request.staple_ingredients) | PANTRY
        user_equipment_ids = set(request.user_equipment)
        locale = request.locale

        profile_ids = get_profile_ingredient_ids(
            request.seasoning_availability,
            request.custom_seasonings,
            self._profile_map,
        )

        def expand_equivalence(ids):
            return ids.union(*(self._equivalent.get(key, ()) for key in ids))

        dietary = expand_equivalence(set(request.dietary_exclusions))
        if dietary:
            # Diet restrictions follow raw catalog relationships even when
            # processing makes an item unsuitable as an availability match.
            changed = True
            while changed:
                children = {i for i, ingredient in self._ingredient_map.items()
                            if ingredient.parent_id in dietary or dietary.intersection(self._ancestor_map[i])}
                precautionary = set().union(*(EXCLUSION_LINKS.get(key, ()) for key in dietary))
                expanded = expand_equivalence(dietary | children | precautionary)
                changed = expanded != dietary
                dietary = expanded
        if dietary:
            selected_allergens = set().union(*(self._known_allergens.get(key, ()) for key in dietary))
            dietary.update(food for food, groups in self._known_allergens.items() if not groups.isdisjoint(selected_allergens))
            unknown_composition = expand_equivalence(set(self._unknown_composition))
        else:
            unknown_composition = set()
        excluded = expand_equivalence(set(request.excluded_ingredients) | dietary | unknown_composition)
        excluded.update(i for i, ancestors in self._ancestor_map.items()
                        if excluded.intersection(ancestors))
        user_ingredient_ids = expand_equivalence(user_ingredient_ids) - excluded
        profile_ids = expand_equivalence(profile_ids) - excluded
        explicit_foods = (set(request.user_ingredients or request.staple_ingredients) - excluded) - PANTRY
        session_foods = explicit_foods - SEASONING_IDS
        redundant = {parent for child in session_foods for parent in self._ancestor_map.get(child, ())}
        session_foods -= redundant
        selected, related_ids = selected_matches(session_foods, self._ancestor_map)
        for ingredient_id, inputs in list(selected.items()):
            for equivalent in self._equivalent.get(ingredient_id, ()):
                if equivalent not in excluded:
                    selected.setdefault(equivalent, set()).update(inputs)

        variants, ri_by_variant, re_by_variant, catalog_dishes = self._catalog_rows()
        components = self._component_ids if self._snapshot is not None else {
            d.id for d in catalog_dishes if is_component(resolve_name(d.names, "en", d.id))
        }
        if not include_unavailable and self._requirement_index is not None:
            recall_keys = selected.keys() | {
                required for required, substitute in self._substitution_map if substitute in session_foods
            }
            candidate_ids = set().union(*(self._requirement_index.get(key, ()) for key in recall_keys))
            variants = (self._variants_by_id[key] for key in sorted(candidate_ids))
            if explain is not None:
                for key in explain.keys() & self._variants_by_id.keys() - candidate_ids:
                    explain[key].update(stage="recall", reason="no_index_match")

        times = self._editorial_times
        tips = self._read_editorial_times() if times is None else {}
        excluded = frozenset(excluded)
        related_ids = frozenset(related_ids)
        by_dish = defaultdict(list)
        resolutions: dict = {}
        contextual = frozenset(required for (required, _), item in self._substitution_map.items() if item.context)
        for variant in variants:
            if variant.id in exclude_recipe_ids:
                continue
            trace = explain.get(variant.id) if explain is not None else None
            recipe_ingredients = ri_by_variant.get(variant.id, [])
            recipe_equipment = re_by_variant.get(variant.id, [])
            if dietary:
                if any(ri.ingredient_id in dietary for ri in recipe_ingredients):
                    if trace is not None:
                        trace.update(stage="filter", reason="dietary_exclusion")
                    continue
                if any(ri.ingredient_id in unknown_composition for ri in recipe_ingredients):
                    if trace is not None:
                        trace.update(stage="filter", reason="unverified_product_composition")
                    continue
            total_minutes, estimate = times[variant.id] if times is not None else total_time(variant, tips.get(variant.id))
            if ((request.filter_difficulty and variant.difficulty != request.filter_difficulty)
                or (request.max_minutes is not None and (total_minutes is None or total_minutes > request.max_minutes))
                or (request.filter_cuisines and variant.dish_id not in request.filter_cuisines)):
                if trace is not None:
                    trace.update(stage="filter", reason="explicit_filter", total_minutes=total_minutes,
                                 estimated_minutes=estimate, difficulty=variant.difficulty)
                continue
            contexts = frozenset({variant.dish_id, variant.variant_type, f"dish:{variant.dish_id}"})
            primary = (self._primary_by_variant.get(variant.id, ()) if self._primary_by_variant is not None
                       else primary_requirements(recipe_ingredients, self._ancestor_map))
            by_ingredient, exact = coverage(primary, session_foods, selected, self._substitution_map, contexts)
            used = set().union(*by_ingredient.values())
            hits = len(used)
            if trace is not None:
                trace.update(stage="recall", reason="candidate_index", matches=by_ingredient, exact=sorted(exact))
            if trace is not None and not hits:
                trace["reason"] = "no_relevant_food"
            if not include_unavailable and not hits:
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
                resolutions=resolutions,
                contextual=contextual,
            )

            if not hits:
                availability = AvailabilityStatus.NOT_AVAILABLE
            if trace is not None:
                trace.update(stage="classification", availability=availability.value,
                             missing_food=[m.ingredient_id for m in missing],
                             missing_seasonings=[m.ingredient_id for m in missing_seasonings],
                             missing_equipment=missing_equipment)
                if availability == AvailabilityStatus.NOT_AVAILABLE and hits:
                    trace["reason"] = "excluded_food_or_missing_food_budget_or_substitution"
            if availability == AvailabilityStatus.NOT_AVAILABLE and not include_unavailable:
                safety_conflict = any(ri.ingredient_id in excluded and effective_role(ri) not in (
                    IngredientRole.OPTIONAL, IngredientRole.GARNISH,
                ) for ri in recipe_ingredients)
                changes_recipe = any(s.substitution_quality == "CHANGES_RECIPE" for s in substitutions)
                related = include_related and hits and not safety_conflict and not changes_recipe
                if trace is not None:
                    trace["reason"] = ("excluded_ingredient" if safety_conflict else
                                       "substitution_changes_recipe" if changes_recipe else "missing_food_budget")
                if not related:
                    continue

            requirement_stats = self._requirement_stats.get(variant.id)
            if requirement_stats is None:
                requirement_stats = self._summarize_requirements(recipe_ingredients)
            seasoning_count, required_count = requirement_stats

            primary_ids = {i for i, role in primary if role == IngredientRole.CORE} or {i for i, _ in primary}
            missing_ids = {m.recipe_ingredient_id for m in missing}
            supporting = {
                item.ingredient_id: effective_role(item)
                for item in recipe_ingredients
                if item.ingredient_id in explicit_foods and item.ingredient_id not in used
                and item.id not in missing_ids
                and effective_role(item) not in (IngredientRole.OPTIONAL, IngredientRole.GARNISH)
            }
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
                total_minutes=total_minutes, estimated_minutes=estimate,
                prep_minutes=variant.prep_minutes, cook_minutes=variant.cook_minutes,
                difficulty=variant.difficulty,
                primary_matches=hits,
                exact_primary_matches=len(exact),
                component=variant.dish_id in components,
                used_selected_ids=tuple(sorted(used)),
                supporting_selected_ids=tuple(sorted(supporting)),
                required_supporting_matches=sum(role in FOOD_ROLES for role in supporting.values()),
                confirm_ingredient_ids=tuple(sorted({m.ingredient_id for m in missing} & related_ids)),
                utilization=hits / max(len(session_foods), 1),
                core_coverage=1 - len({m.ingredient_id for m in missing} & primary_ids) / max(len(primary_ids), 1),
                required_coverage=1 - len(missing) / max(required_count, 1),
                primary_missing=sum(m.ingredient_id in primary_ids for m in missing),
                missing_primary_ids=frozenset(m.ingredient_id for m in missing if m.ingredient_id in primary_ids),
                ordinary_missing=sum(ingredient_shortfall(ri, self._ancestor_map)
                                     for ri in recipe_ingredients
                                     if ri.id in missing_ids and ri.ingredient_id not in primary_ids),
            )

            # Keep the legacy numeric field as a missing-cost indicator.
            vr.score = -float(missing_weight)
            by_dish[variant.dish_id].append(vr)
            if trace is not None:
                trace.update(stage="ranking", ranking_key=ranking_key(vr, request.seasoning_preference),
                             selected_coverage=vr.utilization, supporting_selected=vr.supporting_selected_ids,
                             core_coverage=vr.core_coverage,
                             required_coverage=vr.required_coverage, reason="other_variant_or_group")

        groups: dict[AvailabilityStatus, list[DishRecommendation]] = {status: [] for status in AvailabilityStatus}
        def rank(variant):
            return ranking_key(variant, request.seasoning_preference)

        if self._snapshot is not None:
            catalog_dishes = (self._dishes_by_id[key] for key in sorted(by_dish))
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

        for status, dishes in groups.items():
            dishes.sort(key=lambda d: rank(d.selected_variant))
            if explain is not None:
                for position, dish in enumerate(dishes, 1):
                    trace = explain.get(dish.selected_variant.recipe_id)
                    if trace is not None:
                        trace.update(stage="result", rank=position, group=status.value, reason="shown")
        return RecommendationResult(
            can_cook_now=groups[AvailabilityStatus.CAN_COOK_NOW],
            add_few_ingredients=groups[AvailabilityStatus.ADD_FEW_INGREDIENTS],
            not_available=groups[AvailabilityStatus.NOT_AVAILABLE] if include_unavailable else [],
            related=groups[AvailabilityStatus.NOT_AVAILABLE] if include_related else [],
        )
