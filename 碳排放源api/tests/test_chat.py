import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.config.settings import get_settings
from app.api.routes.chat import _resolve_sources
from app.database.connection import Base, get_db
from app.database.models import (
    KnowledgeFile,
    KnowledgeStore,
    Message,
    Session as ConversationSession,
)
from app.main import app
from app.services import ai_service
from app.services.ai_service import _extract_sources


@pytest.fixture
def chat_client(tmp_path: Path):
    database_path = tmp_path / "test_chat.db"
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

    def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    get_settings.cache_clear()
    with TestClient(app) as client:
        yield client, db
    app.dependency_overrides.clear()
    get_settings.cache_clear()
    db.close()
    test_engine.dispose()


def _enable_test_openai(monkeypatch, output_text: str = "請提供設備使用的燃料資訊。"):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_MODEL", "test-model")
    get_settings.cache_clear()
    captured = {}

    class FakeResponses:
        def create(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(output_text=output_text)

    class FakeOpenAI:
        def __init__(self, api_key: str):
            assert api_key == "test-key"
            self.responses = FakeResponses()

    monkeypatch.setattr(ai_service, "OpenAI", FakeOpenAI)
    return captured


def test_can_create_new_session_and_store_initial_message(chat_client) -> None:
    client, db = chat_client

    response = client.post("/chat/start", json={"message": "請開始設備盤查"})

    assert response.status_code == 201
    body = response.json()
    assert body["session_id"] > 0
    assert body["created_at"].endswith(("+00:00", "Z"))
    messages = db.query(Message).all()
    assert [(message.role, message.content) for message in messages] == [
        ("user", "請開始設備盤查")
    ]


def test_can_send_message_and_store_user_and_ai_messages(chat_client, monkeypatch) -> None:
    client, db = chat_client
    captured = _enable_test_openai(monkeypatch)
    start_response = client.post("/chat/start", json={"message": "我們要盤查一台鍋爐"})
    session_id = start_response.json()["session_id"]

    response = client.post(
        "/chat/message",
        json={"session_id": session_id, "content": "它使用天然氣。"},
    )

    assert response.status_code == 200
    assert response.json()["content"] == "請提供設備使用的燃料資訊。"
    assert response.json()["role"] == "assistant"
    assert captured["model"] == "test-model"
    assert captured["max_output_tokens"] == 2000
    assert captured["input"] == [
        {"role": "user", "content": "我們要盤查一台鍋爐"},
        {"role": "user", "content": "它使用天然氣。"},
    ]
    assert [message.role for message in db.query(Message).order_by(Message.id)] == [
        "user",
        "user",
        "assistant",
    ]


def test_chat_returns_display_result_and_stores_verification_record_only_backend(
    chat_client, monkeypatch
) -> None:
    client, db = chat_client
    output = json.dumps(
        {
            "reply": "已完成初步判斷，請確認年度用量。",
            "display_result": {
                "emission_source_name": "天然氣鍋爐",
                "judgment_status": "pending_confirmation",
                "iso_category": "類別一：直接溫室氣體排放",
                "ghg_scope": "Scope 1",
                "activity_data": {"unit": "Nm3"},
                "pending_items": ["確認年度用量"],
            },
            "verification_record": {
                "iso_reasoning": "組織控制下的燃料燃燒",
                "iso_confidence": 0.9,
                "ghg_reasoning": "直接排放",
                "ghg_confidence": 0.9,
                "standards_basis": ["ISO 14064-1:2018"],
                "document_references": [{"filename": "reference.pdf", "page": 3}],
                "citation_evidence": [{"text": "固定燃燒"}],
                "verification_result": "pending_confirmation",
                "judgment_log": [{"step": "boundary_check"}],
            },
        }
    )
    _enable_test_openai(monkeypatch, output_text=output)
    session_id = client.post(
        "/chat/start", json={"message": "我們有一台天然氣鍋爐"}
    ).json()["session_id"]

    response = client.post(
        "/chat/message", json={"session_id": session_id, "content": "請判斷它的排放分類"}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["display_result"]["emission_source_name"] == "天然氣鍋爐"
    assert "verification_record" not in body
    assistant = db.query(Message).filter(Message.role == "assistant").one()
    assert assistant.verification_record["iso_reasoning"] == "組織控制下的燃料燃燒"
    history = client.get(f"/chat/{session_id}").json()
    assert "verification_record" not in history["messages"][-1]


def test_can_query_complete_chat_history_in_creation_order(chat_client, monkeypatch) -> None:
    client, _ = chat_client
    _enable_test_openai(monkeypatch, output_text="請提供每月使用量。")
    session_id = client.post(
        "/chat/start", json={"message": "我們有一台空壓機"}
    ).json()["session_id"]
    client.post(
        "/chat/message",
        json={"session_id": session_id, "content": "它使用電力。"},
    )

    response = client.get(f"/chat/{session_id}")

    assert response.status_code == 200
    assert [message["content"] for message in response.json()["messages"]] == [
        "我們有一台空壓機",
        "它使用電力。",
        "請提供每月使用量。",
    ]


def test_missing_session_returns_404(chat_client) -> None:
    client, _ = chat_client

    message_response = client.post(
        "/chat/message", json={"session_id": 999, "content": "測試訊息"}
    )
    history_response = client.get("/chat/999")

    assert message_response.status_code == 404
    assert history_response.status_code == 404


def test_openai_failure_keeps_user_message_without_fake_ai_reply(
    chat_client, monkeypatch
) -> None:
    client, db = chat_client
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    get_settings.cache_clear()

    class FailingResponses:
        def create(self, **kwargs):
            raise RuntimeError("simulated provider failure")

    class FailingOpenAI:
        def __init__(self, api_key: str):
            self.responses = FailingResponses()

    monkeypatch.setattr(ai_service, "OpenAI", FailingOpenAI)
    session_id = client.post(
        "/chat/start", json={"message": "請開始盤查"}
    ).json()["session_id"]

    response = client.post(
        "/chat/message", json={"session_id": session_id, "content": "測試連線"}
    )

    assert response.status_code == 502
    assert response.json()["detail"] == "AI 服務目前無法處理請求。"
    assert [message.role for message in db.query(Message).order_by(Message.id)] == [
        "user",
        "user",
    ]


def test_missing_api_key_does_not_break_health_or_startup(chat_client, monkeypatch) -> None:
    client, _ = chat_client
    # Override a possible local .env value without exposing or using it.
    monkeypatch.setenv("OPENAI_API_KEY", "")
    get_settings.cache_clear()
    session_id = client.post(
        "/chat/start", json={"message": "請開始盤查"}
    ).json()["session_id"]

    chat_response = client.post(
        "/chat/message", json={"session_id": session_id, "content": "下一步？"}
    )
    health_response = client.get("/health")

    assert chat_response.status_code == 503
    assert chat_response.json()["detail"] == "AI 服務尚未設定 API Key。"
    assert health_response.status_code == 200


def test_chat_uses_file_search_when_completed_knowledge_exists(chat_client, monkeypatch) -> None:
    client, db = chat_client
    captured = _enable_test_openai(monkeypatch)
    session_id = client.post(
        "/chat/start", json={"message": "請使用參考資料協助盤查"}
    ).json()["session_id"]
    db.add(
        KnowledgeStore(id=1, vector_store_id="vs_new_account")
    )
    db.add(
        KnowledgeFile(
            original_filename="reference.docx",
            file_type="docx",
            file_size=10,
            original_path="reference.docx",
            processed_path="reference.txt",
            openai_file_id="file_test_1",
            vector_store_id="vs_old_account",
            status="completed",
        )
    )
    db.commit()

    response = client.post(
        "/chat/message",
        json={"session_id": session_id, "content": "文件中提到什麼燃料？"},
    )

    assert response.status_code == 200
    assert captured["tools"] == [
        {"type": "file_search", "vector_store_ids": ["vs_new_account"]}
    ]
    assert captured["include"] == ["file_search_call.results"]


def test_file_search_results_and_annotations_are_extracted() -> None:
    response = SimpleNamespace(
        output=[
            SimpleNamespace(
                type="file_search_call",
                results=[
                    SimpleNamespace(
                        file_id="file_result",
                        filename="processed-result.txt",
                        text="[頁碼 3]\n燃料資訊",
                    )
                ],
            ),
            SimpleNamespace(
                type="message",
                content=[
                    SimpleNamespace(
                        annotations=[
                            SimpleNamespace(
                                type="file_citation",
                                file_id="file_annotation",
                                filename="processed-annotation.txt",
                            )
                        ]
                    )
                ],
            ),
        ]
    )

    sources = _extract_sources(response)

    assert sources[0]["file_id"] == "file_result"
    assert sources[0]["text"] == "[頁碼 3]\n燃料資訊"
    assert sources[1]["file_id"] == "file_annotation"


def test_sources_without_annotations_are_empty() -> None:
    assert _extract_sources(SimpleNamespace(output=[])) == []


def test_same_original_filename_maps_to_distinct_knowledge_files(chat_client) -> None:
    _, db = chat_client
    db.add_all(
        [
            KnowledgeFile(
                original_filename="相同名稱.pdf",
                file_type="pdf",
                file_size=1,
                original_path="one.pdf",
                processed_path="one.txt",
                openai_file_id="file_one",
                vector_store_id="vs_test",
                status="completed",
            ),
            KnowledgeFile(
                original_filename="相同名稱.pdf",
                file_type="pdf",
                file_size=1,
                original_path="two.pdf",
                processed_path="two.txt",
                openai_file_id="file_two",
                vector_store_id="vs_test",
                status="completed",
            ),
        ]
    )
    db.commit()

    sources = _resolve_sources(
        [
            {"file_id": "file_one", "text": "[頁碼 1]\n第一份"},
            {"file_id": "file_two", "text": "[頁碼 2]\n第二份"},
        ],
        db,
    )

    assert sources[0]["knowledge_file_id"] != sources[1]["knowledge_file_id"]
    assert sources[0]["page"] == 1
    assert sources[1]["page"] == 2
