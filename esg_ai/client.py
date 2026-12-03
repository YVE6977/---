"""OpenAI 呼叫與設定讀取。

設定讀取順序（先找到者為準）：
1. Streamlit secrets（Streamlit Cloud 的 App settings → Secrets，或本機 .streamlit/secrets.toml）
2. 系統環境變數
3. 本機 碳排放源api/.env（方便本機開發，不會上傳到 GitHub）
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from esg_ai.prompt import ESG_SYSTEM_PROMPT

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOCAL_ENV_FILES = [PROJECT_ROOT / ".env", PROJECT_ROOT / "碳排放源api" / ".env"]

DEFAULT_MODEL = "gpt-5.6-luna"
DEFAULT_MAX_TOKENS = 2000


class AIChatError(Exception):
    """可直接顯示給使用者的錯誤。"""


@dataclass(frozen=True)
class AIConfig:
    api_key: Optional[str]
    model: str
    vector_store_id: Optional[str]
    max_tokens: int

    @property
    def ready(self) -> bool:
        return bool(self.api_key)


def _read_env_file(path: Path) -> Dict[str, str]:
    values: Dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError:
        return values
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def _streamlit_secrets() -> Dict[str, Any]:
    try:
        import streamlit as st

        return dict(st.secrets)
    except Exception:
        # 沒有 secrets.toml 時 st.secrets 會拋例外，視為沒有設定
        return {}


def load_ai_config() -> AIConfig:
    sources: List[Dict[str, Any]] = [_streamlit_secrets(), dict(os.environ)]
    for env_file in LOCAL_ENV_FILES:
        sources.append(_read_env_file(env_file))

    def get(name: str) -> Optional[str]:
        for source in sources:
            value = source.get(name)
            if value not in (None, ""):
                return str(value).strip()
        return None

    try:
        max_tokens = int(get("MAX_TOKENS_PER_TURN") or DEFAULT_MAX_TOKENS)
    except ValueError:
        max_tokens = DEFAULT_MAX_TOKENS

    return AIConfig(
        api_key=get("OPENAI_API_KEY"),
        model=get("OPENAI_MODEL") or DEFAULT_MODEL,
        vector_store_id=get("OPENAI_VECTOR_STORE_ID"),
        max_tokens=min(max_tokens, DEFAULT_MAX_TOKENS),
    )


def _value(item: object, name: str, default: Any = None) -> Any:
    if isinstance(item, dict):
        return item.get(name, default)
    return getattr(item, name, default)


def _extract_sources(response: object) -> List[Dict[str, Any]]:
    """整理 File Search 命中的知識庫檔案（檔名＋片段）。"""
    sources: List[Dict[str, Any]] = []
    seen = set()
    for item in _value(response, "output", []) or []:
        if _value(item, "type") != "file_search_call":
            continue
        for result in _value(item, "results", []) or []:
            filename = _value(result, "filename") or _value(result, "file_id")
            text = _value(result, "text") or ""
            key = (filename, text[:80])
            if not filename or key in seen:
                continue
            seen.add(key)
            sources.append({"filename": filename, "text": text, "score": _value(result, "score")})
    return sources


def _parse_structured(output_text: str) -> Tuple[str, Optional[Dict[str, Any]]]:
    """系統提示要求在完成判斷時輸出 JSON；解析出給使用者看的 reply 與 display_result。"""
    text = output_text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("{"):] if "{" in text else text
    try:
        payload = json.loads(text)
    except (TypeError, ValueError):
        return output_text, None
    if not isinstance(payload, dict) or "display_result" not in payload:
        return output_text, None
    reply = payload.get("reply")
    if not isinstance(reply, str) or not reply.strip():
        reply = "已完成排放源初步判斷，請確認下方結果與待補充資訊。"
    display = payload.get("display_result")
    return reply.strip(), display if isinstance(display, dict) else None


def ask_ai(
    messages: List[Dict[str, str]],
    context: Optional[str] = None,
    config: Optional[AIConfig] = None,
) -> Dict[str, Any]:
    """送出完整對話紀錄，回傳 {"reply", "display_result", "sources"}。

    messages: [{"role": "user"|"assistant", "content": "..."}]
    context:  目前填報狀態等補充資訊，會附加在系統提示後面。
    """
    config = config or load_ai_config()
    if not config.ready:
        raise AIChatError("尚未設定 OPENAI_API_KEY，請在 Streamlit secrets 或 .env 中設定。")

    try:
        from openai import (
            APIConnectionError,
            APIError,
            APITimeoutError,
            AuthenticationError,
            BadRequestError,
            OpenAI,
            RateLimitError,
        )
    except ImportError as exc:  # pragma: no cover
        raise AIChatError("缺少 openai 套件，請執行 pip install -r requirements.txt。") from exc

    instructions = ESG_SYSTEM_PROMPT
    if context:
        instructions += "\n\n【目前系統填報狀態（供參考，非使用者發言）】\n" + context

    request: Dict[str, Any] = {
        "model": config.model,
        "instructions": instructions,
        "input": messages,
        "max_output_tokens": config.max_tokens,
    }
    if config.vector_store_id:
        request["tools"] = [{"type": "file_search", "vector_store_ids": [config.vector_store_id]}]
        request["include"] = ["file_search_call.results"]

    client = OpenAI(api_key=config.api_key, timeout=90)
    try:
        response = client.responses.create(**request)
    except AuthenticationError as exc:
        raise AIChatError("OpenAI API Key 驗證失敗，請確認金鑰是否正確。") from exc
    except RateLimitError as exc:
        raise AIChatError("AI 服務請求過多或額度不足，請稍後再試。") from exc
    except (APITimeoutError, APIConnectionError) as exc:
        raise AIChatError("目前無法連線至 OpenAI，請稍後再試。") from exc
    except BadRequestError as exc:
        message = getattr(exc, "message", "") or str(exc)
        raise AIChatError(f"AI 請求格式錯誤（請確認模型名稱與 Vector Store ID）：{message}") from exc
    except APIError as exc:
        raise AIChatError(f"AI 服務發生錯誤：{exc}") from exc

    output_text = getattr(response, "output_text", None)
    if not isinstance(output_text, str) or not output_text.strip():
        raise AIChatError("AI 沒有回傳內容，請換個方式再問一次。")

    reply, display_result = _parse_structured(output_text)
    return {"reply": reply, "display_result": display_result, "sources": _extract_sources(response)}
