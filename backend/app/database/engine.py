from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from backend.app.domain.models import Base

_DEFAULT_DB_PATH = Path(__file__).resolve().parents[3] / "data" / "cookwhat.db"


def _build_url(db_path: Path | str | None = None) -> str:
    path = Path(db_path) if db_path else _DEFAULT_DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{path}"


def create_db(db_path: Path | str | None = None) -> tuple:
    """Create engine + session factory with FK enforcement enabled."""
    url = _build_url(db_path)
    engine = create_engine(url, echo=False)

    # Enable foreign key enforcement for SQLite
    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_conn, connection_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys = ON")
        cursor.close()

    SessionLocal = sessionmaker(bind=engine)
    return engine, SessionLocal


def init_db(engine) -> None:
    """Create all tables."""
    Base.metadata.create_all(engine)


def get_session(SessionLocal) -> Session:
    return SessionLocal()
