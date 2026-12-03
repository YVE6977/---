from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config.settings import get_settings
from app.database.connection import Base
from app.database.models import KnowledgeFile, KnowledgeStore
from scripts import switch_vector_store


class FakeVectorStores:
    def create(self, name: str):
        assert name
        return SimpleNamespace(id="vs_new_account")


class FakeOpenAI:
    def __init__(self):
        self.vector_stores = FakeVectorStores()


def test_switch_updates_current_store_and_preserves_old_records(tmp_path: Path, monkeypatch):
    engine = create_engine(f"sqlite:///{(tmp_path / 'switch.db').as_posix()}")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = session_factory()
    db.add_all(
        [
            KnowledgeStore(id=1, vector_store_id="vs_old_account"),
            KnowledgeFile(
                original_filename="old.pdf",
                file_type="pdf",
                file_size=1,
                original_path="old.pdf",
                status="completed",
                openai_file_id="file_old",
                vector_store_id="vs_old_account",
            ),
        ]
    )
    db.commit()
    db.close()

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    get_settings.cache_clear()
    monkeypatch.setattr(switch_vector_store, "SessionLocal", session_factory)

    new_id = switch_vector_store.switch_vector_store(
        switch_vector_store.CONFIRMATION_TEXT,
        client=FakeOpenAI(),
    )

    verify = session_factory()
    assert new_id == "vs_new_account"
    assert verify.get(KnowledgeStore, 1).vector_store_id == "vs_new_account"
    assert verify.query(KnowledgeFile).one().vector_store_id == "vs_old_account"
    verify.close()
    engine.dispose()
    get_settings.cache_clear()
