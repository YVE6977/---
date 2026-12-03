"""One-time maintenance command for switching to a new account's Vector Store."""

import argparse
from pathlib import Path
import sys
from typing import Optional


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from openai import OpenAI  # noqa: E402

from app.config.settings import get_settings  # noqa: E402
from app.database.connection import SessionLocal  # noqa: E402
from app.database.models import KnowledgeStore  # noqa: E402


CONFIRMATION_TEXT = "SWITCH_VECTOR_STORE"


def switch_vector_store(confirmation: str, client: Optional[OpenAI] = None) -> str:
    """Create and persist a new Vector Store after explicit confirmation.

    Existing KnowledgeFile rows and remote resources are intentionally untouched.
    The client argument exists only to support isolated Mock tests.
    """
    if confirmation != CONFIRMATION_TEXT:
        raise ValueError(
            f"請使用 --confirm {CONFIRMATION_TEXT} 明確確認切換操作。"
        )

    settings = get_settings()
    if not settings.openai_api_key:
        raise RuntimeError("OPENAI_API_KEY 未設定，無法建立新的 Vector Store。")

    openai_client = client or OpenAI(api_key=settings.openai_api_key)
    try:
        vector_store = openai_client.vector_stores.create(name="ESG AI 知識庫")
        vector_store_id = getattr(vector_store, "id", None)
        if not vector_store_id:
            raise RuntimeError("OpenAI 未回傳新的 Vector Store ID。")
    except Exception as exc:
        raise RuntimeError(f"建立新的 Vector Store 失敗：{exc}") from exc

    db = SessionLocal()
    try:
        store = db.get(KnowledgeStore, 1)
        if store is None:
            db.add(KnowledgeStore(id=1, vector_store_id=vector_store_id))
        else:
            store.vector_store_id = vector_store_id
        db.commit()
    except Exception as exc:
        db.rollback()
        raise RuntimeError(
            "新的 Vector Store 已建立，但資料庫更新失敗；請保留新 ID 並人工處理，未宣稱切換成功。"
        ) from exc
    finally:
        db.close()

    return vector_store_id


def main() -> int:
    parser = argparse.ArgumentParser(
        description="建立新的 Vector Store 並切換目前 KnowledgeStore。"
    )
    parser.add_argument(
        "--confirm",
        required=True,
        help=f"必須明確指定 {CONFIRMATION_TEXT}。",
    )
    args = parser.parse_args()
    try:
        vector_store_id = switch_vector_store(args.confirm)
    except Exception as exc:
        print(f"Vector Store 切換失敗：{exc}", file=sys.stderr)
        return 1

    print("Vector Store 切換成功。")
    print(f"目前 KnowledgeStore 已更新為：{vector_store_id}")
    print("舊 KnowledgeFile、舊 OpenAI 文件與舊 Vector Store 均未刪除。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
