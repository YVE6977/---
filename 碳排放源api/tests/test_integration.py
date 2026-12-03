from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.api.routes import chat as chat_route
from app.database.connection import Base, get_db
from app.database.models import KnowledgeFile, KnowledgeStore
from app.main import app


def test_mocked_chat_knowledge_classification_and_assessment_flow(tmp_path: Path, monkeypatch) -> None:
    engine = create_engine(
        f"sqlite:///{(tmp_path / 'integration.db').as_posix()}",
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "connect")
    def _enable_foreign_keys(dbapi_connection: object, connection_record: object) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = session_factory()
    db.add_all(
        [
            KnowledgeStore(id=1, vector_store_id="vs_mock"),
            KnowledgeFile(
                original_filename="ISO 14064-1.pdf",
                file_type="pdf",
                file_size=100,
                original_path=str(tmp_path / "source.pdf"),
                processed_path=str(tmp_path / "source.txt"),
                openai_file_id="file_mock_iso",
                vector_store_id="vs_mock",
                status="completed",
            ),
        ]
    )
    db.commit()

    class FakeAIService:
        def __init__(self):
            pass

        def generate_reply(self, messages, vector_store_id=None):
            assert vector_store_id == "vs_mock"
            assert messages[-1]["role"] == "user"
            return (
                "請確認天然氣鍋爐的年度用量。",
                [{
                    "file_id": "file_mock_iso",
                    "text": "[頁碼 3] 類別一：直接溫室氣體排放",
                }],
            )

    monkeypatch.setattr(chat_route, "AIService", FakeAIService)

    def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as client:
            started = client.post("/chat/start", json={"message": "開始盤查"})
            assert started.status_code == 201
            session_id = started.json()["session_id"]

            replied = client.post(
                "/chat/message",
                json={"session_id": session_id, "content": "有一台天然氣鍋爐"},
            )
            assert replied.status_code == 200
            assert replied.json()["sources"][0]["filename"] == "ISO 14064-1.pdf"
            assert replied.json()["sources"][0]["page"] == 3

            completed = client.post(
                "/assessment/complete",
                json={
                    "session_id": session_id,
                    "organization_name": "測試企業",
                    "sources": [{
                        "name": "天然氣鍋爐",
                        "iso_category": "類別一：直接溫室氣體排放",
                        "iso_reasoning": "組織控制下的燃料燃燒",
                        "iso_confidence": 0.9,
                        "ghg_scope": "Scope 1",
                        "ghg_reasoning": "直接排放",
                        "ghg_confidence": 0.9,
                        "activity_data": {"unit": "Nm3"},
                        "pending_items": ["確認年度用量"],
                        "evidence": {"knowledge_file_id": 1},
                    }],
                },
            )
            assert completed.status_code == 201
            assessment_id = completed.json()["id"]
            queried = client.get(f"/assessment/{assessment_id}")
            assert queried.status_code == 200
            source = queried.json()["emission_sources"][0]
            assert source["iso_category"] == "類別一：直接溫室氣體排放"
            assert source["ghg_scope"] == "Scope 1"
            assert source["activity_data"]["unit"] == "Nm3"
    finally:
        app.dependency_overrides.clear()
        db.close()
        engine.dispose()
