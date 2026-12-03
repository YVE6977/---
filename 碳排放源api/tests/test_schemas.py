from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from app.models.schemas import (
    AssessmentResponse,
    ChatMessageRequest,
    ChatMessageResponse,
    ChatSessionResponse,
    ChatStartRequest,
    ChatStartResponse,
    EmissionSourceResponse,
    ISO14064Category,
    MessageResponse,
    MessageRole,
)


UTC_NOW = datetime(2026, 12, 3, 1, 0, tzinfo=timezone.utc)


def test_valid_request_and_response_schemas_can_be_created() -> None:
    start_request = ChatStartRequest(message="請協助開始設備排放源盤查")
    message_request = ChatMessageRequest(session_id=1, content="我們有一台鍋爐")
    start_response = ChatStartResponse(session_id=1, created_at=UTC_NOW)
    message_response = ChatMessageResponse(
        session_id=1,
        content="請提供鍋爐使用的燃料資訊。",
        created_at=UTC_NOW,
    )

    assert start_request.message.startswith("請協助")
    assert message_request.session_id == 1
    assert start_response.created_at.tzinfo == timezone.utc
    assert message_response.role is MessageRole.ASSISTANT


def test_required_fields_are_rejected_when_missing() -> None:
    with pytest.raises(ValidationError):
        ChatStartRequest()
    with pytest.raises(ValidationError):
        ChatMessageRequest(content="缺少 session_id")
    with pytest.raises(ValidationError):
        EmissionSourceResponse(
            id=1,
            assessment_id=1,
            category=ISO14064Category.CATEGORY_1,
            created_at=UTC_NOW,
        )


@pytest.mark.parametrize("value", ["", "   ", "\t\n"])
def test_empty_strings_are_rejected(value: str) -> None:
    with pytest.raises(ValidationError):
        ChatMessageRequest(session_id=1, content=value)
    with pytest.raises(ValidationError):
        ChatStartRequest(message=value)


@pytest.mark.parametrize("value", [-0.01, 1.01, 2])
def test_confidence_must_be_between_zero_and_one(value: float) -> None:
    with pytest.raises(ValidationError):
        EmissionSourceResponse(
            id=1,
            assessment_id=1,
            name="鍋爐",
            category=ISO14064Category.CATEGORY_1,
            confidence=value,
            created_at=UTC_NOW,
        )


def test_role_and_category_must_use_supported_values() -> None:
    with pytest.raises(ValidationError):
        MessageResponse(
            id=1,
            session_id=1,
            role="system",
            content="不支援的角色",
            created_at=UTC_NOW,
        )
    with pytest.raises(ValidationError):
        EmissionSourceResponse(
            id=1,
            assessment_id=1,
            name="鍋爐",
            category="Scope 1",
            created_at=UTC_NOW,
        )


def test_response_schema_serializes_to_json() -> None:
    response = AssessmentResponse(
        id=1,
        session_id=1,
        status="draft",
        result={"confirmed": True},
        created_at=UTC_NOW,
        updated_at=UTC_NOW,
        emission_sources=[
            EmissionSourceResponse(
                id=1,
                assessment_id=1,
                name="鍋爐",
                category=ISO14064Category.CATEGORY_1,
                confidence=0.95,
                created_at=UTC_NOW,
            )
        ],
    )

    json_data = response.model_dump_json()

    assert '"session_id":1' in json_data
    assert '"category":"類別一：直接溫室氣體排放"' in json_data
    assert '"confirmed":true' in json_data


def test_chat_session_response_contains_message_records() -> None:
    response = ChatSessionResponse(
        session_id=1,
        created_at=UTC_NOW,
        updated_at=UTC_NOW,
        messages=[
            MessageResponse(
                id=1,
                session_id=1,
                role=MessageRole.USER,
                content="請開始盤查",
                created_at=UTC_NOW,
            )
        ],
    )

    assert response.messages[0].role is MessageRole.USER
