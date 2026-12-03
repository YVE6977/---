from pathlib import Path
from typing import Optional

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.database.connection import Base, get_db
from app.database.models import Assessment, EmissionSource, Session as ConversationSession
from app.main import app


@pytest.fixture
def assessment_client(tmp_path: Path):
    engine = create_engine(
        f"sqlite:///{(tmp_path / 'assessment.db').as_posix()}",
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "connect")
    def _enable_foreign_keys(dbapi_connection: object, connection_record: object) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = SessionLocal()

    def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as client:
        yield client, db
    app.dependency_overrides.clear()
    db.close()
    engine.dispose()


def create_session(db) -> int:
    session = ConversationSession()
    db.add(session)
    db.commit()
    return session.id


def source_payload(name: str, scope: str, category: Optional[str] = None) -> dict:
    payload = {
        "name": name,
        "description": f"{name} description",
        "ghg_scope": scope,
        "ghg_reasoning": "依組織邊界與活動性質判斷",
        "ghg_confidence": 0.8,
        "activity_data": {"suggested": "使用量", "unit": "kWh"},
        "pending_items": ["確認年度用量"],
        "evidence": {"basis": "使用者提供資訊"},
    }
    if category is not None:
        payload["iso_category"] = category
        payload["iso_reasoning"] = "依直接或間接排放性質判斷"
        payload["iso_confidence"] = 0.9
    return payload


def test_multiple_sources_and_two_standards_are_saved_and_queryable(assessment_client):
    client, db = assessment_client
    session_id = create_session(db)
    response = client.post(
        "/assessment/complete",
        json={
            "session_id": session_id,
            "organization_name": "測試企業",
            "organizational_boundary": "台灣廠區",
            "operational_control": "營運控制法",
            "sources": [
                source_payload("天然氣鍋爐", "Scope 1", "類別一：直接溫室氣體排放"),
                source_payload(
                    "外購電力", "Scope 2", "類別二：輸入能源間接溫室氣體排放"
                ),
                source_payload(
                    "商務旅行", "Scope 3", None
                ) | {
                    "ghg_scope3_category": "Category 6: Business Travel"
                },
            ],
        },
    )

    assert response.status_code == 201
    body = response.json()
    assert body["organization_name"] == "測試企業"
    assert len(body["emission_sources"]) == 3
    assert body["emission_sources"][0]["iso_category"] == "類別一：直接溫室氣體排放"
    assert body["emission_sources"][1]["ghg_scope"] == "Scope 2"
    assert body["emission_sources"][2]["ghg_scope3_category"] == "Category 6: Business Travel"
    assert db.query(Assessment).one().session_id == session_id
    assert db.query(EmissionSource).count() == 3

    queried = client.get(f"/assessment/{body['id']}")
    assert queried.status_code == 200
    assert len(queried.json()["emission_sources"]) == 3


def test_scope_one_and_two_cannot_have_scope_three_category(assessment_client):
    client, db = assessment_client
    session_id = create_session(db)
    response = client.post(
        "/assessment/complete",
        json={
            "session_id": session_id,
            "sources": [
                source_payload("外購電力", "Scope 2")
                | {"ghg_scope3_category": "Category 6: Business Travel"}
            ],
        },
    )
    assert response.status_code == 422
    assert db.query(Assessment).count() == 0


def test_uncertain_classification_can_be_saved_without_inventing_category(assessment_client):
    client, db = assessment_client
    session_id = create_session(db)
    response = client.post(
        "/assessment/complete",
        json={"session_id": session_id, "sources": [source_payload("待確認設備", "Scope 1")]},
    )

    assert response.status_code == 201
    source = response.json()["emission_sources"][0]
    assert source["iso_category"] is None
    assert source["pending_items"] == ["確認年度用量"]


def test_assessment_persists_display_and_verification_records(assessment_client):
    client, db = assessment_client
    session_id = create_session(db)
    response = client.post(
        "/assessment/complete",
        json={
            "session_id": session_id,
            "sources": [
                source_payload("天然氣鍋爐", "Scope 1", "類別一：直接溫室氣體排放")
                | {
                    "display_result": {
                        "emission_source_name": "天然氣鍋爐",
                        "judgment_status": "pending_confirmation",
                        "iso_category": "類別一：直接溫室氣體排放",
                        "ghg_scope": "Scope 1",
                        "pending_items": ["確認年度用量"],
                    },
                    "verification_record": {
                        "iso_reasoning": "組織控制下的燃料燃燒",
                        "standards_basis": ["ISO 14064-1:2018"],
                        "verification_result": "pending_confirmation",
                    },
                }
            ],
        },
    )

    assert response.status_code == 201
    stored = db.query(EmissionSource).one()
    assert stored.display_result["judgment_status"] == "pending_confirmation"
    assert stored.verification_record["iso_reasoning"] == "組織控制下的燃料燃燒"


def test_duplicate_completion_and_missing_assessment(assessment_client):
    client, db = assessment_client
    session_id = create_session(db)
    payload = {"session_id": session_id, "sources": [source_payload("設備", "Scope 1")]}

    assert client.post("/assessment/complete", json=payload).status_code == 201
    assert client.post("/assessment/complete", json=payload).status_code == 409
    assert client.get("/assessment/99999").status_code == 404
