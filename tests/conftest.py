import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from backend.app.domain.models import Base


@pytest.fixture()
def db_engine():
    """In-memory SQLite engine with FK enforcement."""
    engine = create_engine("sqlite:///:memory:", echo=False)

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_conn, connection_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys = ON")
        cursor.close()

    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture()
def db_session(db_engine):
    """Transactional session that rolls back after each test."""
    Session = sessionmaker(bind=db_engine)
    session = Session()
    yield session
    session.rollback()
    session.close()


@pytest.fixture
def databases(tmp_path):
    from sqlalchemy.orm import Session
    from backend.app.database.seed import seed_all

    recipes = tmp_path / "recipes.db"
    engine = create_engine(f"sqlite:///{recipes}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        seed_all(session)
        session.commit()
    engine.dispose()
    return recipes, tmp_path / "users.sqlite"
