from collections.abc import Generator
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session as SQLAlchemySession, sessionmaker

from app.config.settings import get_settings

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _resolve_database_url(configured_url: str) -> str:
    """Use DATABASE_URL while making relative SQLite paths project-root based."""
    if not configured_url.startswith("sqlite:///"):
        return configured_url

    database_path = configured_url[len("sqlite:///") :]
    if database_path == ":memory:":
        return configured_url

    path = Path(database_path)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    path.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{path.as_posix()}"


DATABASE_URL = _resolve_database_url(get_settings().database_url)


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy ORM models."""


engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False},
)


@event.listens_for(engine, "connect")
def _enable_sqlite_foreign_keys(dbapi_connection: object, connection_record: object) -> None:
    """Enable SQLite foreign-key enforcement for the application engine."""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
)


def get_db() -> Generator[SQLAlchemySession, None, None]:
    """Yield a database session and close it after use."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
