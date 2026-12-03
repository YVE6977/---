from pathlib import Path
from threading import Lock
from typing import Optional, Tuple
from uuid import uuid4

from fastapi import UploadFile
from openai import APITimeoutError, APIConnectionError, APIError, AuthenticationError, BadRequestError, OpenAI
from openai import RateLimitError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session as DBSession

from app.config.settings import get_settings
from app.database.models import KnowledgeFile, KnowledgeStore, utc_now
from app.services.document_parser import ALLOWED_EXTENSIONS, DocumentParseError, parse_document


PROJECT_ROOT = Path(__file__).resolve().parents[2]
KNOWLEDGE_ROOT = PROJECT_ROOT / "data" / "knowledge_files"
ORIGINALS_ROOT = KNOWLEDGE_ROOT / "originals"
PROCESSED_ROOT = KNOWLEDGE_ROOT / "processed"


class KnowledgeServiceError(Exception):
    status_code = 502
    public_message = "知識庫服務目前無法處理請求。"


class KnowledgeValidationError(KnowledgeServiceError):
    status_code = 400


class KnowledgeConfigurationError(KnowledgeServiceError):
    status_code = 503
    public_message = "知識庫服務尚未設定 API Key。"


class KnowledgeRemoteError(KnowledgeServiceError):
    status_code = 502


class KnowledgeService:
    _vector_store_lock = Lock()

    def __init__(self) -> None:
        self.settings = get_settings()

    def _client(self) -> OpenAI:
        if not self.settings.openai_api_key:
            raise KnowledgeConfigurationError
        return OpenAI(api_key=self.settings.openai_api_key)

    def _save_upload(self, upload: UploadFile, suffix: str) -> Tuple[Path, int]:
        ORIGINALS_ROOT.mkdir(parents=True, exist_ok=True)
        max_bytes = self.settings.knowledge_max_upload_size_mb * 1024 * 1024
        destination = ORIGINALS_ROOT / f"{uuid4().hex}{suffix}"
        total = 0
        try:
            with destination.open("wb") as output:
                while True:
                    chunk = upload.file.read(1024 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > max_bytes:
                        raise KnowledgeValidationError("文件大小超過允許上限。")
                    output.write(chunk)
        except KnowledgeServiceError:
            destination.unlink(missing_ok=True)
            raise
        except Exception as exc:
            destination.unlink(missing_ok=True)
            raise KnowledgeValidationError("文件無法保存。") from exc
        if total == 0:
            destination.unlink(missing_ok=True)
            raise KnowledgeValidationError("不可上傳空白文件。")
        return destination, total

    def _get_or_create_vector_store(self, db: DBSession, client: OpenAI) -> str:
        with self._vector_store_lock:
            stored = db.scalar(select(KnowledgeStore).where(KnowledgeStore.id == 1))
            if stored:
                # The database is the durable source of truth once an ID exists.
                return stored.vector_store_id

            configured_id = self.settings.openai_vector_store_id
            if configured_id:
                stored = KnowledgeStore(id=1, vector_store_id=configured_id)
                db.add(stored)
                try:
                    db.commit()
                except SQLAlchemyError as exc:
                    db.rollback()
                    raise KnowledgeServiceError from exc
                return configured_id

            try:
                vector_store = client.vector_stores.create(name="ESG AI 知識庫")
            except Exception as exc:
                raise self._map_remote_error(exc) from exc
            vector_store_id = getattr(vector_store, "id", None)
            if not vector_store_id:
                raise KnowledgeRemoteError
            stored = KnowledgeStore(id=1, vector_store_id=vector_store_id)
            db.add(stored)
            try:
                db.commit()
            except SQLAlchemyError as exc:
                db.rollback()
                raise KnowledgeServiceError from exc
            return vector_store_id

    @staticmethod
    def _map_remote_error(error: Exception) -> KnowledgeServiceError:
        if isinstance(error, AuthenticationError):
            return KnowledgeRemoteError()
        if isinstance(error, RateLimitError):
            mapped = KnowledgeRemoteError()
            mapped.status_code = 429
            mapped.public_message = "OpenAI 服務目前請求過多，請稍後再試。"
            return mapped
        if isinstance(error, APIConnectionError):
            mapped = KnowledgeRemoteError()
            mapped.status_code = 503
            mapped.public_message = "目前無法連線至 OpenAI 服務，請稍後再試。"
            return mapped
        if isinstance(error, APITimeoutError):
            mapped = KnowledgeRemoteError()
            mapped.status_code = 503
            mapped.public_message = "OpenAI 服務逾時，請稍後再試。"
            return mapped
        if isinstance(error, BadRequestError):
            mapped = KnowledgeRemoteError()
            mapped.public_message = "OpenAI 無法處理這份文件。"
            return mapped
        if isinstance(error, APIError):
            return KnowledgeRemoteError()
        return KnowledgeRemoteError()

    def _upload_to_openai(
        self, client: OpenAI, vector_store_id: str, processed_path: Path
    ) -> Tuple[str, object]:
        uploaded_file_id: Optional[str] = None
        try:
            with processed_path.open("rb") as processed_file:
                uploaded = client.files.create(file=processed_file, purpose="assistants")
            openai_file_id = getattr(uploaded, "id", None)
            if not openai_file_id:
                raise KnowledgeRemoteError
            uploaded_file_id = openai_file_id
            vector_file = client.vector_stores.files.create_and_poll(
                vector_store_id=vector_store_id,
                file_id=openai_file_id,
            )
        except KnowledgeServiceError:
            raise
        except Exception as exc:
            mapped = self._map_remote_error(exc)
            setattr(mapped, "remote_file_id", uploaded_file_id)
            raise mapped from exc
        if getattr(vector_file, "status", None) != "completed":
            error = KnowledgeRemoteError()
            setattr(error, "remote_file_id", uploaded_file_id)
            raise error
        return openai_file_id, vector_file

    def _mark_failed(self, db: DBSession, record: KnowledgeFile, error: KnowledgeServiceError) -> None:
        record.status = "failed"
        record.error_message = error.public_message
        record.updated_at = utc_now()
        db.add(record)
        db.commit()

    def upload(self, db: DBSession, upload: UploadFile) -> KnowledgeFile:
        original_filename = Path(upload.filename or "").name
        suffix = Path(original_filename).suffix.lower()
        if not original_filename or suffix not in ALLOWED_EXTENSIONS:
            raise KnowledgeValidationError("僅支援 PDF、DOCX、XLSX 文件。")

        original_path, file_size = self._save_upload(upload, suffix)
        record = KnowledgeFile(
            original_filename=original_filename,
            file_type=suffix.lstrip("."),
            file_size=file_size,
            original_path=str(original_path),
            status="processing",
        )
        try:
            db.add(record)
            db.commit()
            db.refresh(record)
        except SQLAlchemyError as exc:
            db.rollback()
            original_path.unlink(missing_ok=True)
            raise KnowledgeServiceError from exc

        try:
            parsed = parse_document(original_path)
            PROCESSED_ROOT.mkdir(parents=True, exist_ok=True)
            processed_path = PROCESSED_ROOT / f"{original_path.stem}.txt"
            processed_path.write_text(
                f"KnowledgeFile ID: {record.id}\n"
                f"原始檔案名稱: {original_filename}\n"
                f"文件類型: {parsed.file_type}\n\n{parsed.text}\n",
                encoding="utf-8",
            )
            record.processed_path = str(processed_path)
            db.commit()

            client = self._client()
            vector_store_id = self._get_or_create_vector_store(db, client)
            record.vector_store_id = vector_store_id
            db.commit()
            openai_file_id, _ = self._upload_to_openai(client, vector_store_id, processed_path)
            record.openai_file_id = openai_file_id
            record.vector_store_id = vector_store_id
            record.status = "completed"
            record.error_message = None
            record.updated_at = utc_now()
            db.commit()
            db.refresh(record)
            return record
        except DocumentParseError as exc:
            error = KnowledgeValidationError(str(exc))
        except KnowledgeServiceError as exc:
            error = exc
        except (OSError, SQLAlchemyError) as exc:
            error = KnowledgeServiceError()
            db.rollback()
        try:
            remote_file_id = getattr(error, "remote_file_id", None)
            if remote_file_id and not record.openai_file_id:
                record.openai_file_id = remote_file_id
            self._mark_failed(db, record, error)
        except SQLAlchemyError as exc:
            db.rollback()
            raise KnowledgeServiceError from exc
        raise error

    def list_files(self, db: DBSession):
        return db.scalars(select(KnowledgeFile).order_by(KnowledgeFile.created_at.desc())).all()

    def delete(self, db: DBSession, file_id: int) -> None:
        record = db.get(KnowledgeFile, file_id)
        if record is None:
            raise KnowledgeValidationError("找不到指定的知識庫文件。")
        record.status = "deleting"
        record.error_message = None
        record.updated_at = utc_now()
        db.commit()
        deletion_stage = "Vector Store 文件"
        try:
            if record.vector_store_id and record.openai_file_id:
                client = self._client()
                client.vector_stores.files.delete(
                    vector_store_id=record.vector_store_id,
                    file_id=record.openai_file_id,
                )
                deletion_stage = "OpenAI File"
                client.files.delete(record.openai_file_id)
            deletion_stage = "本機文件"
            for path_value in (record.original_path, record.processed_path):
                if path_value:
                    Path(path_value).unlink(missing_ok=True)
            db.delete(record)
            db.commit()
        except KnowledgeServiceError as exc:
            mapped_error = exc
            db.rollback()
            record.status = "failed"
            record.error_message = f"{deletion_stage}刪除失敗：{mapped_error.public_message}"
            record.updated_at = utc_now()
            db.add(record)
            db.commit()
            raise mapped_error from exc
        except Exception as exc:
            db.rollback()
            record.status = "failed"
            mapped_error = self._map_remote_error(exc)
            record.error_message = f"{deletion_stage}刪除失敗：{mapped_error.public_message}"
            record.updated_at = utc_now()
            db.add(record)
            db.commit()
            raise mapped_error from exc
