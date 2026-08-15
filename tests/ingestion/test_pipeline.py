"""Pipeline tests — dry-run, publish, idempotency."""
import pytest
from pathlib import Path
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from backend.app.domain.models import (
    Base, Dish, RecipeVariant, RecipeIngredient, RecipeStep,
)
from backend.app.database.seed import seed_all
from backend.app.ingestion.pipeline import run_pipeline, generate_report
from backend.app.ingestion.sources.howtocook import HowToCookImporter

FIXTURES_DIR = Path(__file__).resolve().parents[2] / "data" / "fixtures" / "howtocook"


@pytest.fixture()
def seeded_session():
    """In-memory DB with M0 seed data."""
    engine = create_engine("sqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _):
        dbapi_conn.cursor().execute("PRAGMA foreign_keys = ON")

    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    seed_all(session)
    return session


@pytest.fixture()
def importer():
    return HowToCookImporter()


# -----------------------------------------------------------------------
# Dry-run: no DB mutation
# -----------------------------------------------------------------------

class TestDryRun:
    def test_dry_run_no_db_mutation(self, seeded_session, importer):
        """Dry-run must not modify the database."""
        # Record DB state before
        dishes_before = seeded_session.query(Dish).count()
        variants_before = seeded_session.query(RecipeVariant).count()
        ingredients_before = seeded_session.query(RecipeIngredient).count()
        steps_before = seeded_session.query(RecipeStep).count()

        # Run dry-run
        result = run_pipeline(
            importer=importer,
            source_path=FIXTURES_DIR,
            session=seeded_session,
            dry_run=True,
        )

        # DB state must be unchanged
        assert seeded_session.query(Dish).count() == dishes_before
        assert seeded_session.query(RecipeVariant).count() == variants_before
        assert seeded_session.query(RecipeIngredient).count() == ingredients_before
        assert seeded_session.query(RecipeStep).count() == steps_before

    def test_dry_run_returns_results(self, seeded_session, importer):
        """Dry-run should return parsed results."""
        result = run_pipeline(
            importer=importer,
            source_path=FIXTURES_DIR,
            session=seeded_session,
            dry_run=True,
        )
        assert result.discovered >= 4
        assert result.parsed >= 4
        assert result.valid > 0

    def test_dry_run_accounting(self, seeded_session, importer):
        """discovered = parsed + parse_failed + quarantined + rejected + skipped."""
        result = run_pipeline(
            importer=importer,
            source_path=FIXTURES_DIR,
            session=seeded_session,
            dry_run=True,
        )
        terminal = result.parsed + result.parse_failed + result.quarantined + result.rejected + result.skipped
        assert terminal == result.discovered


# -----------------------------------------------------------------------
# Report generation
# -----------------------------------------------------------------------

class TestReport:
    def test_generate_report_contains_stats(self, seeded_session, importer):
        """Report should contain key statistics."""
        result = run_pipeline(
            importer=importer,
            source_path=FIXTURES_DIR,
            session=seeded_session,
            dry_run=True,
        )
        report = generate_report(result)
        assert "发现菜谱" in report
        assert "解析成功" in report
        assert "校验" in report

    def test_report_accounting_check(self, seeded_session, importer):
        """Report should show matching terminal sum."""
        result = run_pipeline(
            importer=importer,
            source_path=FIXTURES_DIR,
            session=seeded_session,
            dry_run=True,
        )
        report = generate_report(result)
        assert "✓ 匹配" in report


# -----------------------------------------------------------------------
# Limit and filtering
# -----------------------------------------------------------------------

class TestFiltering:
    def test_limit(self, seeded_session, importer):
        """Limit should cap the number of processed recipes."""
        result = run_pipeline(
            importer=importer,
            source_path=FIXTURES_DIR,
            session=seeded_session,
            dry_run=True,
            limit=2,
        )
        assert result.discovered == 2

    def test_include_filter(self, seeded_session, importer):
        """Include should filter to specific source paths."""
        result = run_pipeline(
            importer=importer,
            source_path=FIXTURES_DIR,
            session=seeded_session,
            dry_run=True,
            include=["dishes/vegetable_dish/tomato_scrambled_eggs.md"],
        )
        assert result.discovered == 1
        if result.recipes:
            assert "西红柿" in result.recipes[0].title
