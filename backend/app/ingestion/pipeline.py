"""Ingestion pipeline orchestration.

Runs the full import flow: discover → parse → normalize → map → validate → (publish).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

from backend.app.ingestion.dish_matching import load_dish_overrides, match_dish
from backend.app.ingestion.mapping import IngredientMapper
from backend.app.ingestion.models import (
    NormalizedIngredientStatus,
    NormalizedRecipe,
    RecipeStatus,
)
from backend.app.ingestion.sources.howtocook import HowToCookImporter
from backend.app.ingestion.validation import validate_recipe

# Default paths for mapping data
_MAPPINGS_DIR = Path(__file__).resolve().parents[3] / "data" / "mappings"


@dataclass
class PipelineResult:
    """Aggregate result of a pipeline run."""

    discovered: int = 0
    parsed: int = 0
    parse_failed: int = 0
    valid: int = 0
    quarantined: int = 0
    rejected: int = 0
    skipped: int = 0
    published: int = 0
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    recipes: list[NormalizedRecipe] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _build_mapper(source_id: str = "howtocook") -> IngredientMapper:
    """Build an IngredientMapper from the mapping data files."""
    aliases_path = _MAPPINGS_DIR / "ingredient_aliases.json"
    aliases: dict[str, list[str]] = {}
    if aliases_path.exists():
        aliases = json.loads(aliases_path.read_text(encoding="utf-8"))

    canonical_ids = set(aliases.keys())

    source_map_path = _MAPPINGS_DIR / source_id / "ingredient_map.json"
    source_map: dict[str, str] = {}
    if source_map_path.exists():
        source_map = json.loads(source_map_path.read_text(encoding="utf-8"))

    role_hints_path = _MAPPINGS_DIR / "ingredient_role_hints.json"
    role_hints: dict[str, list[str]] = {}
    if role_hints_path.exists():
        role_hints = json.loads(role_hints_path.read_text(encoding="utf-8"))

    return IngredientMapper(
        canonical_ids=canonical_ids,
        aliases=aliases,
        source_map=source_map,
        role_hints=role_hints,
    )


def _map_recipe_ingredients(recipe: NormalizedRecipe, mapper: IngredientMapper) -> None:
    """Map all unresolved ingredients in a recipe using the mapper."""
    for ing in recipe.ingredients:
        if ing.status != NormalizedIngredientStatus.UNRESOLVED:
            continue

        canonical_id, status, confidence = mapper.map_ingredient(ing.source_name)
        ing.canonical_ingredient_id = canonical_id
        ing.status = status

        if canonical_id:
            role_hint = mapper.get_role_hint(canonical_id)
            if not ing.role_evidence and role_hint == "SEASONING":
                ing.role = role_hint


def run_pipeline(
    importer: HowToCookImporter,
    source_path: Path,
    session: Session,
    dry_run: bool = False,
    limit: Optional[int] = None,
    include: Optional[list[str]] = None,
    exclude: Optional[list[str]] = None,
    revision: str = "local",
    refresh: bool = False,
) -> PipelineResult:
    """Run the ingestion pipeline.

    Args:
        importer: Source-specific importer.
        source_path: Path to the source data directory.
        session: Database session (unused in dry-run).
        dry_run: If True, parse and validate but don't write to DB.
        limit: Maximum number of recipes to process.
        include: If set, only process recipes whose source_path is in this list.
        exclude: If set, skip recipes whose source_path is in this list.
    """
    result = PipelineResult()
    mapper = _build_mapper(importer.source_id)
    override_path = _MAPPINGS_DIR / importer.source_id / "recipe_overrides.json"
    corrections = json.loads(override_path.read_text()).get("ingredient_overrides", {}) if override_path.exists() else {}

    # 1. Discover
    raw_recipes = importer.discover(source_path, revision=revision)
    if include:
        raw_recipes = [r for r in raw_recipes if r.source_path in include]
    if exclude:
        raw_recipes = [r for r in raw_recipes if r.source_path not in exclude]
    if limit is not None:
        raw_recipes = raw_recipes[:limit]
    result.discovered = len(raw_recipes)

    # 2. Parse + Normalize + Map + Validate
    for raw in raw_recipes:
        parsed = importer.parse(raw)
        if parsed is None:
            result.parse_failed += 1
            continue

        norm = importer.normalize(parsed)
        norm.source_revision = raw.source_revision
        norm.source_path = raw.source_path
        norm.content_hash = raw.content_hash

        _map_recipe_ingredients(norm, mapper)

        correction = corrections.get(norm.source_path)
        if correction:
            from backend.app.ingestion.models import NormalizedIngredient
            for identifier, name in correction.get("add", {}).items():
                if not any(i.canonical_ingredient_id == identifier for i in norm.ingredients):
                    norm.ingredients.append(NormalizedIngredient(
                        source_name=name, canonical_ingredient_id=identifier,
                        status=NormalizedIngredientStatus.MANUAL_OVERRIDE))
            for ingredient in norm.ingredients:
                role = correction["roles"].get(ingredient.canonical_ingredient_id)
                if role:
                    ingredient.role = role
                    ingredient.role_evidence = correction["evidence"]
        # Try dish matching
        _match_dish(norm, importer.source_id, session)

        validate_recipe(norm)

        result.recipes.append(norm)

        if norm.status == RecipeStatus.QUARANTINED:
            result.quarantined += 1
        else:
            result.parsed += 1
            result.valid += 1

    # 3. Publish (unless dry-run)
    if not dry_run:
        pub_result = _publish_recipes(result.recipes, session, refresh=refresh)
        result.published = pub_result["published"]
        result.created = pub_result["created"]
        result.updated = pub_result["updated"]
        result.unchanged = pub_result["unchanged"]

    return result


def _match_dish(recipe: NormalizedRecipe, source_id: str, session: Session) -> None:
    """Try to match recipe to an existing dish."""
    from backend.app.domain.models import Dish, DishName

    overrides = load_dish_overrides(source_id)

    # Build existing dishes map
    dishes = session.query(Dish).all()
    existing: dict[str, list[str]] = {}
    for dish in dishes:
        names = [n.name for n in dish.names]
        existing[dish.id] = names

    dish_id = match_dish(recipe, existing, overrides)
    recipe.dish_candidate_id = dish_id


def _publish_recipes(
    recipes: list[NormalizedRecipe], session: Session, *, refresh: bool = False
) -> dict[str, int]:
    """Write validated recipes to the database with full provenance.

    Returns dict with published, created, updated, unchanged counts.
    """
    from backend.app.domain.models import (
        Dish,
        DishName,
        Equipment,
        Ingredient,
        IngredientName,
        RecipeEquipment,
        RecipeIngredient,
        RecipeIngredientText,
        RecipeSource,
        RecipeStep,
        RecipeStepText,
        RecipeVariant,
        RecipeVariantName,
    )

    stats = {"published": 0, "created": 0, "updated": 0, "unchanged": 0}

    # Ensure RecipeSource for this importer
    source = _ensure_recipe_source(session, "howtocook")

    for recipe in recipes:

        # Idempotency: check if this exact content already exists
        existing_variant = (
            session.query(RecipeVariant)
            .filter(
                RecipeVariant.source_id == source.id,
                True if refresh else RecipeVariant.source_content_hash == recipe.content_hash,
                RecipeVariant.source_path == recipe.source_path,
            )
            .first()
        )
        if recipe.status != RecipeStatus.PARSED:
            if refresh and existing_variant:
                existing_variant.status = "quarantined"
            continue
        if existing_variant and (not refresh or (
            existing_variant.source_revision == recipe.source_revision
            and existing_variant.source_content_hash == recipe.content_hash
            and existing_variant.status == "active"
        )):
            stats["unchanged"] += 1
            stats["published"] += 1
            continue

        # Resolve dish
        dish_id = recipe.dish_candidate_id
        if dish_id is None:
            dish_id = _create_dish(session, recipe.title)
        dish = session.get(Dish, dish_id)
        if dish is None:
            dish_id = _create_dish(session, recipe.title)

        # Create variant with PROVENANCE — do NOT invent missing data
        variant = RecipeVariant(
            dish_id=dish_id,
            variant_type="howtocook",
            servings=recipe.servings,       # NULL if unknown
            prep_minutes=recipe.prep_minutes,  # NULL if unknown
            cook_minutes=recipe.cook_minutes,  # NULL if unknown
            difficulty=recipe.difficulty,    # NULL if unknown
            source_id=source.id,
            source_recipe_id=recipe.source_path,
            source_url=f"https://github.com/Anduin2017/HowToCook/blob/{recipe.source_revision if recipe.source_revision != 'local' else 'master'}/{recipe.source_path}",
            source_revision=recipe.source_revision,
            source_path=recipe.source_path,
            source_content_hash=recipe.content_hash,
            status="active",
        )
        if existing_variant:
            for collection in ("names", "steps", "recipe_ingredients", "recipe_equipment"):
                getattr(existing_variant, collection).clear()
            session.flush()
            for column in RecipeVariant.__table__.columns:
                if column.name != "id":
                    setattr(existing_variant, column.name, getattr(variant, column.name))
            variant = existing_variant
        session.add(variant)
        session.flush()

        # Variant name
        session.add(RecipeVariantName(
            recipe_id=variant.id,
            locale="zh-CN",
            name=recipe.title,
            is_primary=True,
        ))

        # Steps — structural on RecipeStep, text on RecipeStepText
        for step in recipe.steps:
            rs = RecipeStep(
                recipe_id=variant.id,
                step_number=step.step_number,
            )
            session.add(rs)
            session.flush()
            session.add(RecipeStepText(
                step_id=rs.id,
                locale="zh-CN",
                instruction=step.instruction,
            ))

        # Ingredients
        for sort_order, ing in enumerate(recipe.ingredients, 1):
            canonical_id = ing.canonical_ingredient_id

            # Handle unresolved SEASONING: create placeholder ingredient
            if canonical_id is None and ing.role == "SEASONING":
                canonical_id = f"_unresolved:{ing.source_name}"
                _ensure_placeholder_ingredient(session, canonical_id, ing.source_name)

            if canonical_id is None:
                continue  # Skip unresolved CORE/REQUIRED (should be quarantined)

            # Ensure ingredient exists with name
            _ensure_ingredient_with_name(session, canonical_id)

            ri = RecipeIngredient(
                recipe_id=variant.id,
                ingredient_id=canonical_id,
                role=ing.role,
                quantity=ing.quantity,
                unit=ing.unit,
                importance=_role_to_importance(ing.role),
                sort_order=sort_order,
            )
            session.add(ri)
            session.flush()

            # Text for quantity and notes
            session.add(RecipeIngredientText(
                recipe_ingredient_id=ri.id,
                locale="zh-CN",
                quantity_text=ing.quantity_text,
            ))

        # Equipment
        from backend.app.ingestion.models import EquipmentRequirement
        requirements = recipe.equipment_requirements or [EquipmentRequirement(i, i) for i in recipe.equipment]
        for requirement in requirements:
            equip_id = requirement.equipment_id
            _ensure_equipment(session, equip_id, requirement.name_zh)
            session.add(RecipeEquipment(
                recipe_id=variant.id,
                equipment_id=equip_id,
                relation=requirement.relation,
                requirement_group=requirement.group,
            ))

        session.flush()
        stats["updated" if existing_variant else "created"] += 1
        stats["published"] += 1

    session.flush()
    return stats


def _ensure_recipe_source(session: Session, source_id: str) -> RecipeSource:
    """Get or create RecipeSource for the importer."""
    from backend.app.domain.models import RecipeSource

    source = session.query(RecipeSource).filter_by(name=source_id).first()
    if source is None:
        source = RecipeSource(
            name=source_id,
            url="https://github.com/Anduin2017/HowToCook",
            license="Unlicense",
            attribution="HowToCook (程序员做饭指南) by Anduin2017",
        )
        session.add(source)
        session.flush()
    return source


def _create_dish(session: Session, title: str) -> str:
    """Create a new dish with proper ID and name, or return existing."""
    from backend.app.domain.models import Dish, DishName

    dish_id = _make_dish_id(title)
    existing = session.get(Dish, dish_id)
    if existing:
        return dish_id

    dish = Dish(id=dish_id, cuisine_id="chinese")
    session.add(dish)
    session.flush()
    session.add(DishName(
        dish_id=dish_id,
        locale="zh-CN",
        name=title,
        is_primary=True,
    ))
    session.flush()
    return dish_id


def _ensure_ingredient_with_name(session: Session, ingredient_id: str) -> None:
    """Ensure ingredient exists with at least a zh-CN name."""
    from backend.app.domain.models import Ingredient, IngredientName

    existing = session.get(Ingredient, ingredient_id)
    if existing is not None:
        return

    session.add(Ingredient(id=ingredient_id))
    session.flush()
    # Use the ID as fallback name
    session.add(IngredientName(
        ingredient_id=ingredient_id,
        locale="zh-CN",
        name=ingredient_id,
        is_primary=True,
    ))
    session.flush()


def _ensure_placeholder_ingredient(
    session: Session, ingredient_id: str, source_name: str
) -> None:
    """Create a placeholder ingredient for unresolved mapping."""
    from backend.app.domain.models import Ingredient, IngredientName

    existing = session.get(Ingredient, ingredient_id)
    if existing is not None:
        return

    session.add(Ingredient(id=ingredient_id))
    session.flush()
    session.add(IngredientName(
        ingredient_id=ingredient_id,
        locale="zh-CN",
        name=f"[待映射] {source_name}",
        is_primary=True,
    ))
    session.flush()


def _ensure_equipment(session: Session, equip_id: str, name: str) -> None:
    """Ensure equipment exists."""
    from backend.app.domain.models import Equipment, EquipmentName

    existing = session.get(Equipment, equip_id)
    if existing is not None:
        return

    session.add(Equipment(id=equip_id))
    session.flush()
    session.add(EquipmentName(
        equipment_id=equip_id,
        locale="zh-CN",
        name=name,
        is_primary=True,
    ))
    session.flush()


def _make_dish_id(title: str) -> str:
    """Generate a stable dish ID from a Chinese title.

    Uses a deterministic hash to avoid collisions.
    """
    import hashlib
    import re

    # Try to keep readable ASCII parts
    clean = re.sub(r"[^\w\s]", "", title)
    clean = re.sub(r"\s+", "_", clean.strip())
    if clean and len(clean) >= 2:
        return clean.lower()

    # For Chinese-only titles, use hash
    h = hashlib.sha256(title.encode("utf-8")).hexdigest()[:12]
    return f"dish_{h}"


def _role_to_importance(role: str) -> int:
    """Map ingredient role to importance score (1-5)."""
    return {
        "CORE": 5,
        "REQUIRED": 4,
        "SEASONING": 2,
        "OPTIONAL": 1,
        "GARNISH": 1,
    }.get(role, 3)


def generate_report(result: PipelineResult) -> str:
    """Generate a human-readable report of the pipeline run."""
    lines: list[str] = []
    lines.append("📋 菜谱导入报告")
    lines.append(f"  发现菜谱: {result.discovered}")
    lines.append(f"  解析成功: {result.parsed}")
    lines.append(f"  解析失败: {result.parse_failed}")
    lines.append(f"  校验通过: {result.valid}")
    lines.append(f"  隔离待修: {result.quarantined}")
    lines.append(f"  跳过: {result.skipped}")
    lines.append(f"  已发布: {result.published}")
    if result.created or result.updated or result.unchanged:
        lines.append(f"    新建: {result.created}")
        lines.append(f"    更新: {result.updated}")
        lines.append(f"    未变: {result.unchanged}")

    # Accounting check
    terminal = result.parsed + result.parse_failed + result.quarantined + result.rejected + result.skipped
    if terminal == result.discovered:
        lines.append("  ✓ 匹配: 发现数 == 终态数")
    else:
        lines.append(f"  ✗ 不匹配: 发现 {result.discovered} != 终态 {terminal}")

    # Issues summary
    issue_count = sum(len(r.issues) for r in result.recipes)
    if issue_count:
        lines.append(f"\n⚠  共 {issue_count} 条校验提示:")
        for recipe in result.recipes:
            for issue in recipe.issues:
                lines.append(f"  [{issue.severity.value}] {recipe.title}: {issue.message}")

    if result.errors:
        lines.append(f"\n❌ 错误:")
        for err in result.errors:
            lines.append(f"  {err}")

    return "\n".join(lines)


def generate_json_report(result: PipelineResult) -> dict:
    """Generate a JSON-serializable report dict."""
    return {
        "discovered": result.discovered,
        "parsed": result.parsed,
        "parse_failed": result.parse_failed,
        "valid": result.valid,
        "quarantined": result.quarantined,
        "rejected": result.rejected,
        "skipped": result.skipped,
        "published": result.published,
        "created": result.created,
        "updated": result.updated,
        "unchanged": result.unchanged,
        "recipes": [
            {
                "title": r.title,
                "source_path": r.source_path,
                "status": r.status.value,
                "source_revision": r.source_revision,
                "source_hash": r.content_hash,
                "dish_id": r.dish_candidate_id,
                "role_evidence": {i.source_name: i.role_evidence for i in r.ingredients if i.role_evidence},
                "ingredient_count": len(r.ingredients),
                "step_count": len(r.steps),
                "issues": [
                    {"code": i.code, "severity": i.severity.value, "message": i.message}
                    for i in r.issues
                ],
            }
            for r in result.recipes
        ],
    }
