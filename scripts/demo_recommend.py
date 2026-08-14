#!/usr/bin/env python3
"""CookWhat M0 Demo — 使用现有食材发现能做什么菜。

用法:
    python scripts/demo_recommend.py 番茄 鸡蛋
    python scripts/demo_recommend.py --locale en tomato egg
    python scripts/demo_recommend.py --profile WELL_STOCKED 鸡胸肉 花生 干辣椒
"""
import argparse
import sys
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from backend.app.domain.models import Base, Ingredient, IngredientName
from backend.app.domain.enums import DEFAULT_LOCALE, AvailabilityStatus, SeasoningPreference
from backend.app.domain.schemas import RecommendationRequest
from backend.app.database.seed import seed_all
from backend.app.recommendation.engine import RecommendationEngine


def build_session():
    engine = create_engine("sqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _):
        dbapi_conn.cursor().execute("PRAGMA foreign_keys = ON")

    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    seed_all(session)
    return session


def resolve_input_names_to_ids(session, names: list[str], locale: str) -> list[str]:
    """Resolve user-entered ingredient names (any locale) to canonical IDs."""
    ingredients = session.query(Ingredient).all()
    all_names = session.query(IngredientName).all()

    # Build lookup: name → ingredient_id (case-insensitive)
    name_lookup: dict[str, str] = {}
    for n in all_names:
        name_lookup[n.name.lower()] = n.ingredient_id
    for ing in ingredients:
        name_lookup[ing.id.lower()] = ing.id

    result = []
    for name in names:
        key = name.lower()
        if key in name_lookup:
            result.append(name_lookup[key])
        else:
            print(f"  ⚠ 未识别的食材: {name}")
    return result


def main():
    parser = argparse.ArgumentParser(description="CookWhat M0 Demo")
    parser.add_argument("ingredients", nargs="+", help="食材名称")
    parser.add_argument("--locale", default=DEFAULT_LOCALE, help="语言 (默认 zh-CN)")
    parser.add_argument("--profile", default="BASIC",
                        choices=["BASIC", "WELL_STOCKED", "CUSTOM"],
                        help="调味料 profile")
    parser.add_argument("--custom-seasonings", nargs="*", default=[],
                        help="CUSTOM profile 的调味料 ID 列表")
    parser.add_argument("--equipment", nargs="*", default=["wok", "saucepan", "frying_pan"],
                        help="可用设备 ID 列表")
    parser.add_argument("--prefer-fewer", action="store_true",
                        help="优先推荐少调味料的菜")
    args = parser.parse_args()

    session = build_session()
    engine = RecommendationEngine(session)

    user_ids = resolve_input_names_to_ids(session, args.ingredients, args.locale)
    if not user_ids:
        print("未识别任何有效食材，退出。")
        return

    preference = SeasoningPreference.PREFER_FEWER if args.prefer_fewer else SeasoningPreference.NEUTRAL

    request = RecommendationRequest(
        user_ingredients=user_ids,
        seasoning_availability=args.profile,
        custom_seasonings=args.custom_seasonings,
        user_equipment=args.equipment,
        seasoning_preference=preference,
        locale=args.locale,
    )

    result = engine.recommend(request)

    # Display results
    locale_label = args.locale
    print(f"\n{'='*40}")
    print(f"  你的食材: {', '.join(args.ingredients)}")
    print(f"  调味料: {args.profile}")
    print(f"  设备: {', '.join(args.equipment)}")
    print(f"{'='*40}\n")

    if result.can_cook_now:
        print("🍳 现在就能做\n")
        for i, dish in enumerate(result.can_cook_now, 1):
            v = dish.selected_variant
            sub_info = ""
            if v.substitutions:
                sub_names = [s.ingredient_id for s in v.substitutions]
                sub_info = f"  (替代: {', '.join(sub_names)})"
            print(f"  {i}. {dish.dish_name}")
            print(f"     {v.difficulty} | {v.total_minutes} 分钟 | {v.seasoning_count} 种调料{sub_info}")
            if v.missing_seasonings:
                print(f"     ⚠ 可能缺少: {', '.join(m.ingredient_id for m in v.missing_seasonings)}")
            print()

    if result.add_few_ingredients:
        print("🛒 补一点就能做\n")
        for i, dish in enumerate(result.add_few_ingredients, 1):
            v = dish.selected_variant
            missing_ids = [m.ingredient_id for m in v.missing_ingredients]
            missing_seasoning_ids = [m.ingredient_id for m in v.missing_seasonings]
            missing_eq = v.missing_equipment
            all_missing = missing_ids + missing_seasoning_ids
            print(f"  {i}. {dish.dish_name}")
            print(f"     {v.difficulty} | {v.total_minutes} 分钟 | {v.seasoning_count} 种调料")
            if all_missing:
                print(f"     缺少: {', '.join(all_missing)}")
            if missing_eq:
                print(f"     缺设备: {', '.join(missing_eq)}")
            print()

    if not result.can_cook_now and not result.add_few_ingredients:
        print("😢 暂无推荐，试试添加更多食材？\n")


if __name__ == "__main__":
    main()
