from pathlib import Path

import pytest
from sqlalchemy import create_engine, event, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.database.connection import Base
from app.database.models import Assessment, EmissionSource, Message, Session


@pytest.fixture
def database_session(tmp_path: Path):
    database_path = tmp_path / "test_esg_database.db"
    test_engine = create_engine(
        f"sqlite:///{database_path.as_posix()}",
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(test_engine, "connect")
    def _enable_foreign_keys(dbapi_connection: object, connection_record: object) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(test_engine)
    TestSessionLocal = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    db = TestSessionLocal()
    try:
        yield db, test_engine
    finally:
        db.close()
        test_engine.dispose()


def test_database_and_all_tables_are_created(database_session) -> None:
    _, test_engine = database_session

    assert inspect(test_engine).get_table_names() == [
        "assessments",
        "emission_sources",
        "knowledge_files",
        "knowledge_stores",
        "messages",
        "sessions",
    ]


def test_can_create_and_query_session(database_session) -> None:
    db, _ = database_session

    session = Session()
    db.add(session)
    db.commit()

    queried_session = db.query(Session).one()
    assert queried_session.id == session.id
    assert queried_session.created_at.tzinfo is None or queried_session.created_at.tzinfo.utcoffset(queried_session.created_at) is not None


def test_session_can_have_multiple_messages(database_session) -> None:
    db, _ = database_session
    session = Session(messages=[Message(role="user", content="第一則")])
    session.messages.append(Message(role="assistant", content="第二則"))
    db.add(session)
    db.commit()

    queried_session = db.query(Session).one()
    assert len(queried_session.messages) == 2
    assert {message.content for message in queried_session.messages} == {"第一則", "第二則"}


def test_session_has_one_assessment_and_assessment_has_multiple_sources(
    database_session,
) -> None:
    db, _ = database_session
    session = Session(
        assessment=Assessment(
            status="in_progress",
            result={"confirmed": True},
            emission_sources=[
                EmissionSource(name="鍋爐", category="固定燃燒"),
                EmissionSource(name="公務車", category="移動燃燒"),
            ],
        )
    )
    db.add(session)
    db.commit()

    queried_session = db.query(Session).one()
    assert queried_session.assessment is not None
    assert queried_session.assessment.result == {"confirmed": True}
    assert len(queried_session.assessment.emission_sources) == 2

    db.add(Assessment(session_id=session.id, status="draft"))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_foreign_key_relationships_are_enforced(database_session) -> None:
    db, _ = database_session

    db.add(EmissionSource(assessment_id=999, name="無效來源", category="未知"))
    with pytest.raises(IntegrityError):
        db.commit()
