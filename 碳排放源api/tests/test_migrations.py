from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text

alembic = pytest.importorskip("alembic")
from alembic import command
from alembic.config import Config


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def run_upgrade(database_path: Path) -> None:
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(PROJECT_ROOT / "alembic"))
    config.set_main_option("sqlalchemy.url", f"sqlite:///{database_path.as_posix()}")
    command.upgrade(config, "head")


def test_migration_initializes_all_tables_and_stage_6_7_columns(tmp_path: Path) -> None:
    database_path = tmp_path / "fresh.db"
    run_upgrade(database_path)

    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    inspector = inspect(engine)
    assert set(inspector.get_table_names()) >= {
        "alembic_version",
        "sessions",
        "messages",
        "assessments",
        "emission_sources",
        "knowledge_files",
        "knowledge_stores",
    }
    columns = {column["name"] for column in inspector.get_columns("emission_sources")}
    assert {
        "iso_category",
        "ghg_scope",
        "ghg_scope3_category",
        "activity_data",
        "pending_items",
        "evidence",
    } <= columns
    engine.dispose()


def test_migration_adds_missing_columns_without_rebuilding_legacy_data(tmp_path: Path) -> None:
    database_path = tmp_path / "legacy.db"
    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE sessions (id INTEGER PRIMARY KEY, created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL)"))
        connection.execute(text("CREATE TABLE assessments (id INTEGER PRIMARY KEY, session_id INTEGER NOT NULL UNIQUE, status VARCHAR(50) NOT NULL, result JSON, created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL)"))
        connection.execute(text("CREATE TABLE emission_sources (id INTEGER PRIMARY KEY, assessment_id INTEGER NOT NULL, name VARCHAR(255) NOT NULL, category VARCHAR(100) NOT NULL, description TEXT, reasoning TEXT, confidence FLOAT, created_at DATETIME NOT NULL)"))
        connection.execute(text("INSERT INTO sessions VALUES (7, '2026-01-01', '2026-01-01')"))
    engine.dispose()

    run_upgrade(database_path)

    upgraded = create_engine(f"sqlite:///{database_path.as_posix()}")
    with upgraded.connect() as connection:
        assert connection.execute(text("SELECT id FROM sessions")).scalar_one() == 7
    columns = {column["name"] for column in inspect(upgraded).get_columns("emission_sources")}
    assert "iso_category" in columns
    assert "ghg_scope" in columns
    upgraded.dispose()


def test_migration_preserves_legacy_messages_and_adds_result_columns(tmp_path: Path) -> None:
    database_path = tmp_path / "legacy_messages.db"
    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE sessions (id INTEGER PRIMARY KEY, created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL)"))
        connection.execute(text("CREATE TABLE messages (id INTEGER PRIMARY KEY, session_id INTEGER NOT NULL, role VARCHAR(50) NOT NULL, content TEXT NOT NULL, created_at DATETIME NOT NULL)"))
        connection.execute(text("INSERT INTO sessions VALUES (3, '2026-01-01', '2026-01-01')"))
        connection.execute(text("INSERT INTO messages VALUES (8, 3, 'user', '既有訊息', '2026-01-01')"))
    engine.dispose()

    run_upgrade(database_path)

    upgraded = create_engine(f"sqlite:///{database_path.as_posix()}")
    inspector = inspect(upgraded)
    columns = {column["name"] for column in inspector.get_columns("messages")}
    assert {"display_result", "verification_record"} <= columns
    with upgraded.connect() as connection:
        row = connection.execute(
            text("SELECT id, content, display_result, verification_record FROM messages")
        ).one()
    assert row.id == 8
    assert row.content == "既有訊息"
    assert row.display_result is None
    assert row.verification_record is None
    upgraded.dispose()
