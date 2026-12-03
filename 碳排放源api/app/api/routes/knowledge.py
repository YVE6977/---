from typing import List

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session as DBSession

from app.database.connection import get_db
from app.models.schemas import KnowledgeFileResponse
from app.services.knowledge_service import KnowledgeService, KnowledgeServiceError


router = APIRouter(prefix="/knowledge", tags=["knowledge"])


@router.post(
    "/upload",
    response_model=KnowledgeFileResponse,
    status_code=status.HTTP_201_CREATED,
    summary="上傳知識庫文件",
)
def upload_knowledge_file(
    file: UploadFile = File(...),
    db: DBSession = Depends(get_db),
) -> KnowledgeFileResponse:
    try:
        record = KnowledgeService().upload(db, file)
    except KnowledgeServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.public_message) from exc
    return KnowledgeFileResponse.model_validate(record)


@router.get(
    "/files",
    response_model=List[KnowledgeFileResponse],
    summary="查詢知識庫文件",
)
def list_knowledge_files(db: DBSession = Depends(get_db)) -> List[KnowledgeFileResponse]:
    try:
        records = KnowledgeService().list_files(db)
        return [KnowledgeFileResponse.model_validate(record) for record in records]
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=500, detail="資料庫操作失敗。") from exc


@router.delete(
    "/files/{file_id}",
    summary="刪除知識庫文件",
)
def delete_knowledge_file(
    file_id: int,
    db: DBSession = Depends(get_db),
) -> dict:
    try:
        KnowledgeService().delete(db, file_id)
    except KnowledgeServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.public_message) from exc
    return {"file_id": file_id, "detail": "文件已刪除。"}
