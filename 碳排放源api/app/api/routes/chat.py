import logging
import re
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session as DBSession

from app.database.connection import get_db
from app.database.models import (
    KnowledgeFile,
    KnowledgeStore,
    Message,
    Session as ConversationSession,
)
from app.models.schemas import (
    ChatMessageRequest,
    ChatMessageResponse,
    ChatSessionResponse,
    ChatStartRequest,
    ChatStartResponse,
    MessageResponse,
    MessageRole,
)
from app.services.ai_service import AIService, AIServiceError


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/chat", tags=["chat"])


def _get_session_or_404(session_id: int, db: DBSession) -> ConversationSession:
    conversation = db.get(ConversationSession, session_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="找不到指定的 Session。")
    return conversation


def _history_for_response(conversation: ConversationSession) -> List[MessageResponse]:
    messages = sorted(conversation.messages, key=lambda message: (message.created_at, message.id))
    return [MessageResponse.model_validate(message) for message in messages]


def _history_for_openai(conversation: ConversationSession) -> List[Dict[str, str]]:
    messages = sorted(conversation.messages, key=lambda message: (message.created_at, message.id))
    return [{"role": message.role, "content": message.content} for message in messages]


def _active_vector_store_id(db: DBSession) -> Optional[str]:
    store = db.get(KnowledgeStore, 1)
    return store.vector_store_id if store else None


def _resolve_sources(
    raw_sources: List[Dict[str, object]], db: DBSession
) -> List[Dict[str, object]]:
    """Map provider file IDs back to local KnowledgeFile records."""
    resolved: List[Dict[str, object]] = []
    for raw_source in raw_sources:
        source = dict(raw_source)
        file_id = source.get("file_id")
        record = None
        if isinstance(file_id, str):
            record = db.scalar(
                select(KnowledgeFile).where(KnowledgeFile.openai_file_id == file_id)
            )

        text = source.get("text")
        text_value = text if isinstance(text, str) else None
        page = source.get("page")
        if not isinstance(page, int) and text_value:
            page_match = re.search(r"\[頁碼\s+(\d+)\]", text_value)
            page = int(page_match.group(1)) if page_match else None
        sheet_name = source.get("sheet_name")
        if not isinstance(sheet_name, str) and text_value:
            sheet_match = re.search(r"\[工作表:\s*(.*?)\]", text_value)
            sheet_name = sheet_match.group(1).strip() if sheet_match else None

        if record is not None:
            source["knowledge_file_id"] = record.id
            source["filename"] = record.original_filename
            if record.file_type == "pdf" and page is None:
                source["source_complete"] = False
            elif record.file_type == "xlsx" and not sheet_name:
                source["source_complete"] = False
            else:
                source["source_complete"] = True
        else:
            source["source_complete"] = False
        source["page"] = page if isinstance(page, int) else None
        source["sheet_name"] = sheet_name if isinstance(sheet_name, str) else None
        resolved.append(source)
    return resolved


@router.post(
    "/start",
    response_model=ChatStartResponse,
    status_code=status.HTTP_201_CREATED,
    summary="開始盤查對話",
)
def start_chat(request: ChatStartRequest, db: DBSession = Depends(get_db)) -> ChatStartResponse:
    conversation = ConversationSession()
    conversation.messages.append(Message(role=MessageRole.USER.value, content=request.message))
    try:
        db.add(conversation)
        db.commit()
        db.refresh(conversation)
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail="資料庫操作失敗。") from exc

    return ChatStartResponse(session_id=conversation.id, created_at=conversation.created_at)


@router.post(
    "/message",
    response_model=ChatMessageResponse,
    summary="傳送盤查訊息",
)
def send_chat_message(
    request: ChatMessageRequest,
    db: DBSession = Depends(get_db),
) -> ChatMessageResponse:
    conversation = _get_session_or_404(request.session_id, db)

    user_message = Message(
        session_id=conversation.id,
        role=MessageRole.USER.value,
        content=request.content,
    )
    try:
        # Commit first so the user's message remains available if the provider fails.
        db.add(user_message)
        db.commit()
        db.refresh(user_message)
        db.refresh(conversation)
    except SQLAlchemyError as exc:
        logger.exception("Failed to save user message to database")
        db.rollback()
        raise HTTPException(status_code=500, detail="資料庫操作失敗。") from exc

    try:
        history = _history_for_openai(conversation)
        ai_service = AIService()
        reply, sources = ai_service.generate_reply(history, _active_vector_store_id(db))
        sources = _resolve_sources(sources, db)
    except AIServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.public_message) from exc
    except HTTPException:
        raise
    except Exception:
        logger.exception("Unexpected error while processing chat AI request")
        raise

    assistant_message = Message(
        session_id=conversation.id,
        role=MessageRole.ASSISTANT.value,
        content=reply,
        display_result=getattr(ai_service, "last_display_result", None),
        verification_record=getattr(ai_service, "last_verification_record", None),
    )
    try:
        db.add(assistant_message)
        db.commit()
        db.refresh(assistant_message)
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail="AI 回覆儲存失敗。") from exc

    return ChatMessageResponse(
        session_id=conversation.id,
        role=MessageRole.ASSISTANT,
        content=assistant_message.content,
        created_at=assistant_message.created_at,
        sources=sources,
        display_result=getattr(ai_service, "last_display_result", None),
    )


@router.get(
    "/{session_id}",
    response_model=ChatSessionResponse,
    summary="查詢盤查對話",
)
def get_chat_session(
    session_id: int,
    db: DBSession = Depends(get_db),
) -> ChatSessionResponse:
    conversation = _get_session_or_404(session_id, db)
    return ChatSessionResponse(
        session_id=conversation.id,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        messages=_history_for_response(conversation),
    )
