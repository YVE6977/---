import json
import logging
from typing import Any, Dict, List, Optional, Tuple

from openai import APITimeoutError, APIConnectionError, APIError, AuthenticationError, BadRequestError
from openai import OpenAI, RateLimitError
from pydantic import ValidationError

from app.config.settings import get_settings
from app.models.schemas import DisplayResult, VerificationRecord
from app.prompts.esg_system_prompt import ESG_SYSTEM_PROMPT


logger = logging.getLogger(__name__)


def _value(item: object, name: str, default: Any = None) -> Any:
    if isinstance(item, dict):
        return item.get(name, default)
    return getattr(item, name, default)


def _source_from_item(item: object, source_type: str) -> Optional[Dict[str, object]]:
    attributes = _value(item, "attributes", {}) or {}
    source: Dict[str, object] = {"source_type": source_type}
    for field in ("file_id", "filename", "text", "page", "sheet_name"):
        value = _value(item, field)
        if value is not None:
            source[field] = value
    if isinstance(attributes, dict):
        for field in ("knowledge_file_id", "original_filename", "page", "sheet_name"):
            value = attributes.get(field)
            if value is not None:
                source[field] = value
    content = _value(item, "content")
    if isinstance(content, str) and content and "text" not in source:
        source["text"] = content
    return source if any(key in source for key in ("file_id", "filename", "text")) else None


def _extract_sources(response: object) -> List[Dict[str, object]]:
    """Extract File Search results and message annotations defensively."""
    sources: List[Dict[str, object]] = []
    output = _value(response, "output", []) or []
    for item in output:
        item_type = _value(item, "type")
        if item_type == "file_search_call":
            for result in _value(item, "results", []) or []:
                source = _source_from_item(result, "file_search_result")
                if source and source not in sources:
                    sources.append(source)

        content_items = _value(item, "content", []) or []
        for content in content_items:
            annotations = _value(content, "annotations", []) or []
            for annotation in annotations:
                annotation_type = _value(annotation, "type")
                if annotation_type not in {"file_citation", "file_citation_annotation"}:
                    continue
                source = _source_from_item(annotation, "message_annotation")
                if source and source not in sources:
                    sources.append(source)
    return sources


def _parse_structured_result(output_text: str) -> Tuple[str, Optional[Dict[str, object]], Optional[Dict[str, object]]]:
    """Parse the optional AI JSON envelope without exposing its audit record."""
    try:
        payload = json.loads(output_text)
    except (TypeError, json.JSONDecodeError):
        return output_text, None, None
    if not isinstance(payload, dict) or "display_result" not in payload:
        return output_text, None, None

    try:
        display = DisplayResult.model_validate(payload["display_result"])
        verification_data = payload.get("verification_record") or {}
        verification = VerificationRecord.model_validate(verification_data)
    except (ValidationError, TypeError, ValueError):
        return output_text, None, None
    reply = payload.get("reply")
    if not isinstance(reply, str) or not reply.strip():
        reply = "已完成排放源初步判斷，請確認畫面上的結果與待補充資訊。"
    return (
        reply.strip(),
        display.model_dump(mode="json"),
        verification.model_dump(mode="json"),
    )


class AIServiceError(Exception):
    """Safe, user-facing error raised by the AI service."""

    status_code = 502
    public_message = "AI 服務目前無法處理請求。"


class AIServiceConfigurationError(AIServiceError):
    status_code = 503
    public_message = "AI 服務尚未設定 API Key。"


class AIServiceAuthenticationError(AIServiceError):
    public_message = "AI 服務驗證失敗，請稍後再試。"


class AIServiceRateLimitError(AIServiceError):
    status_code = 429
    public_message = "AI 服務目前請求過多，請稍後再試。"


class AIServiceConnectionError(AIServiceError):
    status_code = 503
    public_message = "目前無法連線至 AI 服務，請稍後再試。"


class AIServiceRequestError(AIServiceError):
    status_code = 400
    public_message = "AI 服務無法處理這段對話內容，請稍後再試。"


class AIServiceResponseError(AIServiceError):
    public_message = "AI 服務回傳了無效結果，請稍後再試。"


class AIService:
    """Thin wrapper around the OpenAI Responses API."""

    def __init__(self) -> None:
        settings = get_settings()
        if not settings.openai_api_key:
            raise AIServiceConfigurationError
        self._settings = settings
        self._client = OpenAI(api_key=settings.openai_api_key)
        self.last_display_result: Optional[Dict[str, object]] = None
        self.last_verification_record: Optional[Dict[str, object]] = None

    def generate_reply(
        self,
        messages: List[Dict[str, str]],
        vector_store_id: Optional[str] = None,
    ) -> Tuple[str, List[Dict[str, object]]]:
        """Generate a reply from the complete SQLite-backed message history."""
        try:
            request = {
                "model": self._settings.openai_model,
                "instructions": ESG_SYSTEM_PROMPT,
                "input": messages,
                "max_output_tokens": min(self._settings.max_tokens_per_turn, 2000),
            }
            if vector_store_id:
                request["tools"] = [
                    {"type": "file_search", "vector_store_ids": [vector_store_id]}
                ]
                request["include"] = ["file_search_call.results"]
            response = self._client.responses.create(**request)
        except AuthenticationError as exc:
            logger.exception("OpenAI Responses API authentication failed")
            raise AIServiceAuthenticationError from exc
        except RateLimitError as exc:
            logger.exception("OpenAI Responses API rate limit failure")
            raise AIServiceRateLimitError from exc
        except APITimeoutError as exc:
            logger.exception("OpenAI Responses API request timed out")
            raise AIServiceConnectionError from exc
        except APIConnectionError as exc:
            logger.exception("OpenAI Responses API connection failure")
            raise AIServiceConnectionError from exc
        except BadRequestError as exc:
            logger.exception("OpenAI Responses API bad request")
            raise AIServiceRequestError from exc
        except APIError as exc:
            logger.exception("OpenAI Responses API failure")
            raise AIServiceError from exc
        except Exception as exc:
            # Keep unexpected provider/client errors away from the API response.
            logger.exception("Unexpected error while calling OpenAI Responses API")
            raise AIServiceError from exc

        output_text = getattr(response, "output_text", None)
        if not isinstance(output_text, str) or not output_text.strip():
            raise AIServiceResponseError
        reply, display_result, verification_record = _parse_structured_result(output_text.strip())
        self.last_display_result = display_result
        self.last_verification_record = verification_record
        return reply, _extract_sources(response)
