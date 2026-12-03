from pathlib import Path
from types import SimpleNamespace

import pytest
from docx import Document
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.config.settings import get_settings
from app.database.connection import Base, get_db
from app.database.models import KnowledgeFile, KnowledgeStore
from app.main import app
from app.services import knowledge_service


class FakeOpenAIState:
    def __init__(self, fail_delete: bool = False, fail_file_delete: bool = False):
        self.fail_delete = fail_delete
        self.fail_file_delete = fail_file_delete
        self.created_store = False
        self.deleted_vector_file = False
        self.deleted_file = False
        self.expected_vector_store_id = "vs_test_1"


def make_fake_openai(state: FakeOpenAIState):
    class FakeFiles:
        def create(self, file, purpose):
            assert purpose == "assistants"
            assert file.read()
            return SimpleNamespace(id="file_test_1")

        def delete(self, file_id):
            if state.fail_file_delete:
                raise RuntimeError("OpenAI File delete failed")
            state.deleted_file = True

    class FakeVectorStoreFiles:
        def create_and_poll(self, vector_store_id, file_id):
            assert vector_store_id == state.expected_vector_store_id
            assert file_id == "file_test_1"
            return SimpleNamespace(id="vs_file_test_1", status="completed")

        def delete(self, vector_store_id, file_id):
            if state.fail_delete:
                raise RuntimeError("remote delete failed")
            state.deleted_vector_file = True

    class FakeVectorStores:
        def __init__(self):
            self.files = FakeVectorStoreFiles()

        def create(self, name):
            assert name
            state.created_store = True
            return SimpleNamespace(id="vs_test_1")

    class FakeOpenAI:
        def __init__(self, api_key):
            assert api_key == "test-key"
            self.files = FakeFiles()
            self.vector_stores = FakeVectorStores()

    return FakeOpenAI


@pytest.fixture
def knowledge_client(tmp_path: Path, monkeypatch):
    database_path = tmp_path / "test_knowledge.db"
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
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_VECTOR_STORE_ID", "")
    get_settings.cache_clear()
    monkeypatch.setattr(knowledge_service, "ORIGINALS_ROOT", tmp_path / "originals")
    monkeypatch.setattr(knowledge_service, "PROCESSED_ROOT", tmp_path / "processed")
    with TestClient(app) as client:
        yield client, db
    app.dependency_overrides.clear()
    get_settings.cache_clear()
    db.close()
    test_engine.dispose()


def create_docx_bytes(tmp_path: Path) -> bytes:
    path = tmp_path / "source.docx"
    document = Document()
    document.add_paragraph("設備盤查參考資料")
    document.save(path)
    return path.read_bytes()


def test_upload_creates_store_and_completed_knowledge_file(
    knowledge_client, monkeypatch, tmp_path: Path
) -> None:
    client, db = knowledge_client
    state = FakeOpenAIState()
    monkeypatch.setattr(knowledge_service, "OpenAI", make_fake_openai(state))
    document_bytes = create_docx_bytes(tmp_path)

    response = client.post(
        "/knowledge/upload",
        files={"file": ("reference.docx", document_bytes, "application/octet-stream")},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["original_filename"] == "reference.docx"
    assert body["status"] == "completed"
    assert state.created_store is True
    assert db.query(KnowledgeStore).one().vector_store_id == "vs_test_1"
    record = db.query(KnowledgeFile).one()
    assert record.openai_file_id == "file_test_1"
    assert Path(record.original_path).exists()
    assert Path(record.processed_path).exists()
    processed_text = Path(record.processed_path).read_text(encoding="utf-8")
    assert f"KnowledgeFile ID: {record.id}" in processed_text
    assert "原始檔案名稱: reference.docx" in processed_text


def test_database_vector_store_id_wins_over_environment_value(
    knowledge_client, monkeypatch
) -> None:
    _, db = knowledge_client
    db.add(KnowledgeStore(id=1, vector_store_id="vs_database"))
    db.commit()
    monkeypatch.setenv("OPENAI_VECTOR_STORE_ID", "vs_environment")
    get_settings.cache_clear()
    state = FakeOpenAIState()
    monkeypatch.setattr(knowledge_service, "OpenAI", make_fake_openai(state))

    vector_store_id = knowledge_service.KnowledgeService()._get_or_create_vector_store(
        db, make_fake_openai(state)("test-key")
    )

    assert vector_store_id == "vs_database"
    assert state.created_store is False
    assert db.query(KnowledgeStore).one().vector_store_id == "vs_database"


def test_environment_vector_store_id_is_persisted_when_database_is_empty(
    knowledge_client, monkeypatch
) -> None:
    _, db = knowledge_client
    monkeypatch.setenv("OPENAI_VECTOR_STORE_ID", "vs_environment")
    get_settings.cache_clear()
    state = FakeOpenAIState()
    monkeypatch.setattr(knowledge_service, "OpenAI", make_fake_openai(state))

    vector_store_id = knowledge_service.KnowledgeService()._get_or_create_vector_store(
        db, make_fake_openai(state)("test-key")
    )

    assert vector_store_id == "vs_environment"
    assert state.created_store is False
    assert db.query(KnowledgeStore).one().vector_store_id == "vs_environment"


def test_upload_uses_existing_current_vector_store_and_keeps_old_file_records(
    knowledge_client, monkeypatch, tmp_path: Path
) -> None:
    client, db = knowledge_client
    old_record = KnowledgeFile(
        original_filename="old.pdf",
        file_type="pdf",
        file_size=1,
        original_path="old.pdf",
        status="completed",
        openai_file_id="file_old",
        vector_store_id="vs_old_account",
    )
    db.add_all([old_record, KnowledgeStore(id=1, vector_store_id="vs_new_account")])
    db.commit()

    state = FakeOpenAIState()
    state.expected_vector_store_id = "vs_new_account"
    monkeypatch.setattr(knowledge_service, "OpenAI", make_fake_openai(state))
    response = client.post(
        "/knowledge/upload",
        files={"file": ("new.docx", create_docx_bytes(tmp_path), "application/octet-stream")},
    )

    assert response.status_code == 201
    new_record = db.query(KnowledgeFile).filter_by(original_filename="new.docx").one()
    assert new_record.vector_store_id == "vs_new_account"
    assert db.get(KnowledgeFile, old_record.id) is not None
    assert state.created_store is False


def test_list_and_delete_knowledge_file_process_remote_and_local_cleanup(
    knowledge_client, monkeypatch, tmp_path: Path
) -> None:
    client, db = knowledge_client
    state = FakeOpenAIState()
    monkeypatch.setattr(knowledge_service, "OpenAI", make_fake_openai(state))
    response = client.post(
        "/knowledge/upload",
        files={"file": ("reference.docx", create_docx_bytes(tmp_path), "text/plain")},
    )
    file_id = response.json()["id"]
    record = db.get(KnowledgeFile, file_id)
    original_path = Path(record.original_path)
    processed_path = Path(record.processed_path)

    listed = client.get("/knowledge/files")
    deleted = client.delete(f"/knowledge/files/{file_id}")

    assert listed.status_code == 200
    assert listed.json()[0]["original_filename"] == "reference.docx"
    assert deleted.status_code == 200
    assert state.deleted_vector_file is True
    assert state.deleted_file is True
    assert not original_path.exists()
    assert not processed_path.exists()
    assert db.get(KnowledgeFile, file_id) is None


def test_remote_delete_failure_keeps_failed_database_record(
    knowledge_client, monkeypatch, tmp_path: Path
) -> None:
    client, db = knowledge_client
    state = FakeOpenAIState()
    monkeypatch.setattr(knowledge_service, "OpenAI", make_fake_openai(state))
    response = client.post(
        "/knowledge/upload",
        files={"file": ("reference.docx", create_docx_bytes(tmp_path), "text/plain")},
    )
    file_id = response.json()["id"]
    state.fail_delete = True

    deleted = client.delete(f"/knowledge/files/{file_id}")

    assert deleted.status_code == 502
    record = db.get(KnowledgeFile, file_id)
    assert record is not None
    assert record.status == "failed"
    assert record.error_message


def test_openai_file_delete_failure_keeps_retryable_record(
    knowledge_client, monkeypatch, tmp_path: Path
) -> None:
    client, db = knowledge_client
    state = FakeOpenAIState(fail_file_delete=True)
    monkeypatch.setattr(knowledge_service, "OpenAI", make_fake_openai(state))
    response = client.post(
        "/knowledge/upload",
        files={"file": ("reference.docx", create_docx_bytes(tmp_path), "text/plain")},
    )
    file_id = response.json()["id"]
    record_before_delete = db.get(KnowledgeFile, file_id)

    deleted = client.delete(f"/knowledge/files/{file_id}")

    assert deleted.status_code == 502
    record = db.get(KnowledgeFile, file_id)
    assert record is not None
    assert record.status == "failed"
    assert "OpenAI File" in record.error_message
    assert record.openai_file_id == record_before_delete.openai_file_id
    assert record.vector_store_id == record_before_delete.vector_store_id
    assert Path(record.original_path).exists()
    assert Path(record.processed_path).exists()


def test_invalid_upload_is_not_marked_completed(knowledge_client) -> None:
    client, db = knowledge_client

    response = client.post(
        "/knowledge/upload",
        files={"file": ("invalid.pdf", b"not a pdf", "application/pdf")},
    )

    assert response.status_code == 400
    record = db.query(KnowledgeFile).one()
    assert record.status == "failed"
    assert record.error_message
