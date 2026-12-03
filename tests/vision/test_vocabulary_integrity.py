"""Tests for Vision Vocabulary integrity — canonical ID validation and M2.1 corrections."""

import json
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event, text

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "vision"


@pytest.fixture(scope="module")
def canonical_ids():
    """Load all canonical ingredient IDs from the published database."""
    db_path = Path(__file__).resolve().parent.parent.parent / "data" / "cookwhat.db"
    if not db_path.exists():
        pytest.skip("Published database not found")
    engine = create_engine(f"sqlite:///{db_path}")

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _):
        dbapi_conn.cursor().execute("PRAGMA foreign_keys = ON")

    with engine.connect() as conn:
        rows = conn.execute(text("SELECT id FROM ingredients")).fetchall()
    return set(r[0] for r in rows)


@pytest.fixture(scope="module")
def vocabulary_data():
    """Load vocabulary.json."""
    path = DATA_DIR / "vocabulary.json"
    with open(path) as f:
        return json.load(f)


@pytest.fixture(scope="module")
def all_vision_ingredient_ids(vocabulary_data):
    """Extract all ingredient IDs from the vision vocabulary."""
    ids = set()
    for cat_name, cat_data in vocabulary_data["categories"].items():
        ingredients = cat_data.get("ingredients", [])
        for item in ingredients:
            if isinstance(item, str):
                ids.add(item)
            elif isinstance(item, dict) and "id" in item:
                ids.add(item["id"])
    return ids


class TestVocabularyCanonicalIDs:
    """Vision vocabulary ingredient IDs must exist in the canonical ontology."""

    def test_all_vision_ids_in_canonical(
        self, all_vision_ingredient_ids, canonical_ids
    ):
        """Every vision-enabled ingredient ID must exist in the canonical 424 ontology."""
        missing = all_vision_ingredient_ids - canonical_ids
        assert not missing, (
            f"Vision vocabulary contains IDs not in canonical ontology: {missing}"
        )

    def test_vocabulary_based_on_full_ontology(self, vocabulary_data):
        """Vocabulary must reference the full canonical ontology, not just seed subset."""
        # The canonical DB has 424 ingredients; seed has ~82
        # Vision vocabulary should be audited against the full set
        source = vocabulary_data.get("canonical_source", "")
        assert "cookwhat.db" in source, (
            f"Vocabulary should reference canonical DB, got: {source}"
        )

    def test_canonical_ingredient_count_reported(self, vocabulary_data):
        """Vocabulary must report the canonical ingredient count."""
        count = vocabulary_data.get("canonical_ingredient_count", 0)
        assert count >= 424, (
            f"Expected canonical count >= 424, got {count}"
        )

    def test_no_auto_create_behavior(self):
        """Vision code must never auto-create new canonical ingredients."""
        # Check provider code for create_ingredient patterns
        provider_dir = (
            Path(__file__).resolve().parent.parent.parent
            / "backend"
            / "app"
            / "vision"
        )
        for py_file in provider_dir.rglob("*.py"):
            content = py_file.read_text()
            # Should not contain patterns that create ingredients
            assert "create_ingredient" not in content.lower(), (
                f"Found 'create_ingredient' in {py_file}"
            )
            assert "new Ingredient" not in content, (
                f"Found 'new Ingredient' in {py_file}"
            )
            assert "Ingredient(" not in content or "ingredient_id" in content, (
                f"Suspicious Ingredient creation in {py_file}"
            )


class TestVocabularyStructure:
    """Vision vocabulary structural checks."""

    def test_has_visual_category(self, vocabulary_data):
        categories = vocabulary_data["categories"]
        assert "visual" in categories
        assert "ambiguous" in categories
        assert "packaged_or_liquid" in categories
        assert "not_visual" in categories
        assert "abstract_parent" in categories

    def test_visual_ingredients_have_prompts(self, vocabulary_data):
        """Every visual ingredient must have at least one prompt."""
        visual = vocabulary_data["categories"]["visual"]
        for item in visual["ingredients"]:
            assert isinstance(item, dict), f"Expected dict, got: {item}"
            assert "id" in item
            assert "prompts" in item
            assert len(item["prompts"]) >= 1, (
                f"{item['id']} has no prompts"
            )

    def test_packaged_excluded_from_detection(self, vocabulary_data):
        """Packaged ingredients should be strings (not dicts with prompts)."""
        packaged = vocabulary_data["categories"]["packaged_or_liquid"]
        for item in packaged["ingredients"]:
            assert isinstance(item, str), (
                f"Packaged ingredient should be string ID: {item}"
            )

    def test_version_is_2(self, vocabulary_data):
        """Vocabulary should be v2 (based on full ontology)."""
        assert vocabulary_data["version"].startswith("2."), (
            f"Expected version 2.x, got {vocabulary_data['version']}"
        )
