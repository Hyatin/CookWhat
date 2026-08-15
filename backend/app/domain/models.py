from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


# ---------------------------------------------------------------------------
# Ingredient
# ---------------------------------------------------------------------------


class Ingredient(Base):
    __tablename__ = "ingredients"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    parent_id: Mapped[str | None] = mapped_column(
        String(128), ForeignKey("ingredients.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc)
    )

    parent: Mapped["Ingredient | None"] = relationship(
        "Ingredient", remote_side="Ingredient.id", back_populates="children"
    )
    children: Mapped[list["Ingredient"]] = relationship(
        "Ingredient", back_populates="parent"
    )
    names: Mapped[list["IngredientName"]] = relationship(
        back_populates="ingredient", cascade="all, delete-orphan"
    )


class IngredientName(Base):
    __tablename__ = "ingredient_names"
    __table_args__ = (
        UniqueConstraint("ingredient_id", "locale", "name", name="uq_ing_name"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ingredient_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("ingredients.id", ondelete="CASCADE"), nullable=False
    )
    locale: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    ingredient: Mapped["Ingredient"] = relationship(back_populates="names")


# ---------------------------------------------------------------------------
# Cuisine
# ---------------------------------------------------------------------------


class Cuisine(Base):
    __tablename__ = "cuisines"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    parent_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("cuisines.id"), nullable=True
    )

    parent: Mapped["Cuisine | None"] = relationship(
        "Cuisine", remote_side="Cuisine.id", back_populates="children"
    )
    children: Mapped[list["Cuisine"]] = relationship(
        "Cuisine", back_populates="parent"
    )
    names: Mapped[list["CuisineName"]] = relationship(
        back_populates="cuisine", cascade="all, delete-orphan"
    )
    dishes: Mapped[list["Dish"]] = relationship(back_populates="cuisine")


class CuisineName(Base):
    __tablename__ = "cuisine_names"
    __table_args__ = (
        UniqueConstraint("cuisine_id", "locale", "name", name="uq_cuisine_name"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    cuisine_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("cuisines.id", ondelete="CASCADE"), nullable=False
    )
    locale: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    cuisine: Mapped["Cuisine"] = relationship(back_populates="names")


# ---------------------------------------------------------------------------
# Equipment
# ---------------------------------------------------------------------------


class Equipment(Base):
    __tablename__ = "equipment"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)

    names: Mapped[list["EquipmentName"]] = relationship(
        back_populates="equipment", cascade="all, delete-orphan"
    )
    recipe_equipment: Mapped[list["RecipeEquipment"]] = relationship(
        back_populates="equipment"
    )


class EquipmentName(Base):
    __tablename__ = "equipment_names"
    __table_args__ = (
        UniqueConstraint("equipment_id", "locale", "name", name="uq_equip_name"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    equipment_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("equipment.id", ondelete="CASCADE"), nullable=False
    )
    locale: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    equipment: Mapped["Equipment"] = relationship(back_populates="names")


# ---------------------------------------------------------------------------
# Substitution
# ---------------------------------------------------------------------------


class Substitution(Base):
    __tablename__ = "substitutions"
    __table_args__ = (
        UniqueConstraint(
            "from_ingredient_id",
            "to_ingredient_id",
            name="uq_substitution_direction",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    from_ingredient_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("ingredients.id"), nullable=False
    )
    to_ingredient_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("ingredients.id"), nullable=False
    )
    quality: Mapped[str] = mapped_column(String(32), nullable=False)
    ratio: Mapped[str | None] = mapped_column(String(32), nullable=True)
    context: Mapped[str | None] = mapped_column(String(256), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    from_ingredient: Mapped["Ingredient"] = relationship(
        foreign_keys=[from_ingredient_id]
    )
    to_ingredient: Mapped["Ingredient"] = relationship(
        foreign_keys=[to_ingredient_id]
    )


# ---------------------------------------------------------------------------
# Seasoning Profile
# ---------------------------------------------------------------------------


class SeasoningProfile(Base):
    __tablename__ = "seasoning_profiles"
    __table_args__ = (
        UniqueConstraint("availability", "ingredient_id", name="uq_seasoning_profile"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    availability: Mapped[str] = mapped_column(String(32), nullable=False)
    ingredient_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("ingredients.id"), nullable=False
    )

    ingredient: Mapped["Ingredient"] = relationship()


# ---------------------------------------------------------------------------
# Dish
# ---------------------------------------------------------------------------


class Dish(Base):
    __tablename__ = "dishes"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    cuisine_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("cuisines.id"), nullable=False
    )

    cuisine: Mapped["Cuisine"] = relationship(back_populates="dishes")
    names: Mapped[list["DishName"]] = relationship(
        back_populates="dish", cascade="all, delete-orphan"
    )
    variants: Mapped[list["RecipeVariant"]] = relationship(
        back_populates="dish", cascade="all, delete-orphan"
    )


class DishName(Base):
    __tablename__ = "dish_names"
    __table_args__ = (
        UniqueConstraint("dish_id", "locale", "name", name="uq_dish_name"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dish_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("dishes.id", ondelete="CASCADE"), nullable=False
    )
    locale: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    dish: Mapped["Dish"] = relationship(back_populates="names")


# ---------------------------------------------------------------------------
# Recipe Source
# ---------------------------------------------------------------------------


class RecipeSource(Base):
    __tablename__ = "recipe_sources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    license: Mapped[str | None] = mapped_column(String(128), nullable=True)
    attribution: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    variants: Mapped[list["RecipeVariant"]] = relationship(
        back_populates="source"
    )


# ---------------------------------------------------------------------------
# Recipe Variant
# ---------------------------------------------------------------------------


class RecipeVariant(Base):
    __tablename__ = "recipe_variants"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dish_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("dishes.id", ondelete="CASCADE"), nullable=False
    )
    variant_type: Mapped[str] = mapped_column(String(64), nullable=False)
    servings: Mapped[int | None] = mapped_column(Integer, nullable=True)
    prep_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cook_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    active_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    difficulty: Mapped[str | None] = mapped_column(String(16), nullable=True)
    source_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("recipe_sources.id"), nullable=True
    )
    source_recipe_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    source_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    source_revision: Mapped[str | None] = mapped_column(String(128), nullable=True)
    source_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    source_content_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)

    dish: Mapped["Dish"] = relationship(back_populates="variants")
    source: Mapped["RecipeSource | None"] = relationship(back_populates="variants")
    names: Mapped[list["RecipeVariantName"]] = relationship(
        back_populates="recipe", cascade="all, delete-orphan"
    )
    steps: Mapped[list["RecipeStep"]] = relationship(
        back_populates="recipe",
        cascade="all, delete-orphan",
        order_by="RecipeStep.step_number",
    )
    recipe_ingredients: Mapped[list["RecipeIngredient"]] = relationship(
        back_populates="recipe",
        cascade="all, delete-orphan",
        order_by="RecipeIngredient.sort_order",
    )
    recipe_equipment: Mapped[list["RecipeEquipment"]] = relationship(
        back_populates="recipe", cascade="all, delete-orphan"
    )


class RecipeVariantName(Base):
    __tablename__ = "recipe_variant_names"
    __table_args__ = (
        UniqueConstraint("recipe_id", "locale", "name", name="uq_rv_name"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    recipe_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("recipe_variants.id", ondelete="CASCADE"),
        nullable=False,
    )
    locale: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    recipe: Mapped["RecipeVariant"] = relationship(back_populates="names")


# ---------------------------------------------------------------------------
# Recipe Step
# ---------------------------------------------------------------------------


class RecipeStep(Base):
    __tablename__ = "recipe_steps"
    __table_args__ = (
        UniqueConstraint("recipe_id", "step_number", name="uq_recipe_step"),
        CheckConstraint("step_number >= 1", name="ck_step_number_positive"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    recipe_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("recipe_variants.id", ondelete="CASCADE"),
        nullable=False,
    )
    step_number: Mapped[int] = mapped_column(Integer, nullable=False)
    duration_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)

    recipe: Mapped["RecipeVariant"] = relationship(back_populates="steps")
    texts: Mapped[list["RecipeStepText"]] = relationship(
        back_populates="step", cascade="all, delete-orphan"
    )


class RecipeStepText(Base):
    __tablename__ = "recipe_step_texts"
    __table_args__ = (
        UniqueConstraint("step_id", "locale", name="uq_step_text_locale"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    step_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("recipe_steps.id", ondelete="CASCADE"),
        nullable=False,
    )
    locale: Mapped[str] = mapped_column(String(16), nullable=False)
    instruction: Mapped[str] = mapped_column(Text, nullable=False)
    tips: Mapped[str | None] = mapped_column(Text, nullable=True)

    step: Mapped["RecipeStep"] = relationship(back_populates="texts")


# ---------------------------------------------------------------------------
# Recipe Ingredient
# ---------------------------------------------------------------------------


class RecipeIngredient(Base):
    __tablename__ = "recipe_ingredients"
    __table_args__ = (
        UniqueConstraint("recipe_id", "sort_order", name="uq_ri_sort_order"),
        CheckConstraint("importance BETWEEN 1 AND 5", name="ck_importance_range"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    recipe_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("recipe_variants.id", ondelete="CASCADE"),
        nullable=False,
    )
    ingredient_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("ingredients.id"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    quantity: Mapped[float | None] = mapped_column(Float, nullable=True)
    unit: Mapped[str | None] = mapped_column(String(32), nullable=True)
    importance: Mapped[int] = mapped_column(Integer, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False)

    recipe: Mapped["RecipeVariant"] = relationship(back_populates="recipe_ingredients")
    ingredient: Mapped["Ingredient"] = relationship()
    texts: Mapped[list["RecipeIngredientText"]] = relationship(
        back_populates="recipe_ingredient", cascade="all, delete-orphan"
    )


class RecipeIngredientText(Base):
    __tablename__ = "recipe_ingredient_texts"
    __table_args__ = (
        UniqueConstraint("recipe_ingredient_id", "locale", name="uq_ri_text_locale"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    recipe_ingredient_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("recipe_ingredients.id", ondelete="CASCADE"),
        nullable=False,
    )
    locale: Mapped[str] = mapped_column(String(16), nullable=False)
    quantity_text: Mapped[str | None] = mapped_column(String(128), nullable=True)
    notes: Mapped[str | None] = mapped_column(String(256), nullable=True)

    recipe_ingredient: Mapped["RecipeIngredient"] = relationship(back_populates="texts")


# ---------------------------------------------------------------------------
# Recipe Equipment
# ---------------------------------------------------------------------------


class RecipeEquipment(Base):
    __tablename__ = "recipe_equipment"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    recipe_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("recipe_variants.id", ondelete="CASCADE"),
        nullable=False,
    )
    equipment_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("equipment.id"), nullable=False
    )
    relation: Mapped[str] = mapped_column(String(16), nullable=False)
    requirement_group: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )

    recipe: Mapped["RecipeVariant"] = relationship(back_populates="recipe_equipment")
    equipment: Mapped["Equipment"] = relationship(back_populates="recipe_equipment")
