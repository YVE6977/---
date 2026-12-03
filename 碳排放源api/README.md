# ESG AI 設備排放源辨識後端

以 Python、FastAPI 與 OpenAI Responses API 建立的 ESG 設備排放源辨識服務。目前已完成 FastAPI 專案骨架、服務健康檢查、SQLite 資料庫模組、Pydantic 資料驗證模型、AI 對話、知識庫，以及第一版 AI 雙標準排放源分類與盤查結果 API。

## 架構規劃

```text
app/
├── api/                 # HTTP 路由與 Pydantic request/response schema
│   └── routes/
│       ├── chat.py
│       ├── assessment.py
│       ├── health.py
│       └── knowledge.py
├── config/              # 環境變數與應用程式設定
├── database/            # SQLite engine、session 與 SQLAlchemy 資料表模型
│   ├── connection.py    # SQLite engine、SessionLocal、Base 與 get_db
│   └── models.py        # 對話、盤查與知識庫 ORM 模型
├── models/              # API 使用的 Pydantic 資料驗證模型
│   ├── __init__.py
│   └── schemas.py        # Request、Response 與欄位驗證規則
├── prompts/             # ESG system prompt 與結構化輸出規則
│   ├── __init__.py
│   └── esg_system_prompt.py
├── services/            # AI、知識庫、對話及排放源分類服務
│   ├── __init__.py
│   ├── ai_service.py    # OpenAI Responses API 與 File Search
│   ├── document_parser.py # PDF、DOCX、XLSX 文件解析
│   └── knowledge_service.py # 本機文件與 Vector Store 流程
tests/                   # API 與服務測試
scripts/
└── switch_vector_store.py # 帳號更換時的一次性 Vector Store 切換
alembic/                 # 正式資料庫 Migration
├── env.py
└── versions/001_initial_schema.py
    └── 002_result_separation.py
alembic.ini
```

### 分階段開發順序

1. FastAPI 專案骨架、設定與 `/health`（本階段）
2. SQLite 資料層：session、assessment、knowledge file 的持久化模型
3. 對話 API：`/chat/start`、`/chat/message`、`/chat/{session_id}`
4. ESG system prompt 與 AI service：單次最多 2000 tokens、每次一個主要問題、保留依據與待確認事項
5. 文件解析與知識庫：PDF/DOCX 解析、XLSX 以 Pandas 轉文字、Vector Store 上傳/查詢/刪除
6. 排放源分類與活動數據建議：六大類別逐一判斷，支援多個排放源
7. 完成盤查 API：`/assessment/complete`、`/assessment/{assessment_id}`
8. 整合測試、錯誤處理、文件範例與部署設定

未完成的路由不會在目前版本宣稱可用；目前已提供 `/health`、`/chat/*` 與 `/assessment/*` 路由。

## 目前開發狀態

### 已完成

- FastAPI 專案骨架與應用程式設定。
- `/health` 健康檢查 API。
- 健康檢查 API 的基本測試。
- SQLite + SQLAlchemy 資料庫連線模組與四個 ORM 模型。
- Session、Message、Assessment、EmissionSource 的關聯與資料庫測試。
- API Request / Response 的 Pydantic v2 Schema 與資料驗證測試。
- 初步 ESG AI 對話模組：`/chat/start`、`/chat/message`、`/chat/{session_id}`。
- SQLite 對話歷史保存與 OpenAI Responses API 串接。
- OpenAI 錯誤處理與 Mock 對話測試。
- `KnowledgeFile`、`KnowledgeStore` 知識庫持久化模型。
- PDF、DOCX、XLSX 文件解析與本機原始/處理後文件保存。
- OpenAI Vector Store 文件上傳、處理狀態確認、查詢與刪除流程。
- AI 對話的 File Search 工具整合。
- File Search 來源追溯：以 `openai_file_id` 對應資料庫 `KnowledgeFile`，回傳原始檔名與可取得的頁碼、工作表及檢索內容。
- AI 雙標準排放源辨識：每個排放源可分開保存 ISO 14064-1 與 GHG Protocol 分類、理由、信心程度、活動數據建議與待確認事項。
- Assessment 完成與查詢 API：`/assessment/complete`、`/assessment/{assessment_id}`。
- Alembic 正式 Migration：全新 SQLite 初始化與既有資料庫增量升級。
- Stage 8 Mock 整合流程測試與 OpenAI 逾時、Vector Store 建立競爭及失敗狀態處理補強。
- 前台 `display_result` 與後台 `verification_record` 分離保存；聊天只回傳前台結果。

### 進行中

- 真實 OpenAI Vector Store 與參考文件的人工驗證。

### 尚未開始

- Streamlit 前端與自動化部署環境。

以上尚未開始的功能不代表目前版本已提供或可用。

## 已確認的架構決策

- 使用 SQLite + SQLAlchemy。
- 一個 Session 對應一份 Assessment。
- 一個 Assessment 可以包含多個 EmissionSource。
- 第一版以簡單、容易維護為優先。

上述決策已應用於目前的 SQLite 資料庫、對話、知識庫與 Assessment 模組；完整活動數據計算與前端仍未開始實作。

## 資料庫設計

- 使用 `.env` 的 `DATABASE_URL`；目前設定為 `sqlite:///./data/esg.db`，相對路徑會以專案根目錄解析，資料夾不存在時自動建立。
- `sessions` 與 `messages` 為一對多關係；刪除 Session 時會級聯刪除其訊息。
- `sessions` 與 `assessments` 為一對一關係，`assessments.session_id` 具唯一限制。
- `assessments` 與 `emission_sources` 為一對多關係；`result` 使用 JSON 欄位儲存結構化結果。
- 時間欄位由應用程式以 UTC 建立；目前資料表使用整數自增主鍵。
- `knowledge_files` 保存原始檔名、類型、大小、本機路徑、解析後文字路徑、OpenAI File ID、Vector Store ID、處理狀態與錯誤訊息。
- 處理後文字會保存 `KnowledgeFile ID`、原始檔名，以及 PDF 頁碼或 XLSX 工作表 marker，供檢索結果追溯。
- `knowledge_stores` 以單例資料列持久化系統使用的 Vector Store ID；資料庫已有 ID 時優先於 `.env`，`.env` 只有在資料庫尚無紀錄時才會被採用並保存，刪除最後一份文件不會刪除該 ID。
- `emission_sources` 分開保存 ISO 14064-1 與 GHG Protocol 欄位；`activity_data`、`pending_items`、`evidence` 使用 JSON 儲存結構化盤查資訊。
- 遠端或本機刪除部分失敗時保留 `KnowledgeFile`，狀態設為 `failed` 並在 `error_message` 記錄失敗階段與可重試資訊。

## 資料庫初始化與 Migration

正式資料庫由 Alembic 管理，不再依賴應用程式啟動時的 `create_all`。新環境或既有資料庫均使用：

```powershell
alembic upgrade head
```

`001_initial_schema` 會建立完整資料表；對既有 SQLite 資料庫採增量方式補齊 Stage 6/7 的雙標準分類欄位、JSON 欄位與索引，不會刪除或重建既有資料表。執行前請先備份正式資料庫；本專案驗證使用獨立暫存 SQLite 資料庫。

`002_result_separation` 會以增量方式在 `messages` 與 `emission_sources` 新增 `display_result`、`verification_record` JSON 欄位，保留既有資料。

若資料庫曾部分套用結果分離 migration，執行 `alembic upgrade head` 時會由 `003_reconcile_message_columns` 冪等確認 messages 的兩個 JSON 欄位存在，並保留既有資料。

查看目前資料庫版本：

```powershell
alembic current
```

## Pydantic Schema 設計

- `ChatStartRequest` / `ChatStartResponse`：開始對話的訊息，以及回傳 Session 識別碼與建立時間。
- `ChatMessageRequest` / `ChatMessageResponse`：接收使用者訊息，以及回傳 AI 回覆內容。
- `ChatMessageResponse.display_result`：前台可用的簡易排放源判斷結果；後台 `verification_record` 不會放入聊天 API 回應。
- `ChatSessionResponse`：回傳 Session 基本資料與訊息紀錄。
- `AssessmentResponse`：回傳盤查評估資料、JSON 結果與排放源清單。
- `EmissionSourceResponse`：回傳排放源名稱、ISO 14064-1 六大類別、說明、判斷理由與 0–1 信心程度。
- `KnowledgeFileResponse`：回傳知識庫文件公開 metadata，不回傳本機絕對路徑或 API Key。
- `ChatSource`：回傳原始文件名稱、`KnowledgeFile` ID、OpenAI File ID、可取得的頁碼、工作表名稱、檢索內容與 `source_complete` 狀態。
- `AssessmentCompleteRequest` / `AssessmentCompleteResponse`：保存與回傳組織邊界、營運控制及雙標準排放源清單。
- 所有回應時間欄位統一轉換為 UTC；Schema 使用 `from_attributes` 支援由 ORM 物件建立回應。

## AI 對話 API

| 方法 | 路徑 | 用途 |
| --- | --- | --- |
| `POST` | `/chat/start` | 建立 Session，並保存初始使用者訊息。 |
| `POST` | `/chat/message` | 讀取 SQLite 對話歷史，呼叫 OpenAI Responses API，保存使用者訊息與 AI 回覆。 |
| `GET` | `/chat/{session_id}` | 依建立時間順序回傳完整對話紀錄。 |

## Assessment API

| 方法 | 路徑 | 用途 |
| --- | --- | --- |
| `POST` | `/assessment/complete` | 保存組織邊界、營運控制與多筆排放源的 ISO 14064-1 / GHG Protocol 雙標準結果。 |
| `GET` | `/assessment/{assessment_id}` | 查詢完整盤查結果與所有排放源。 |

每個排放源的 ISO 類別與 GHG Scope／Scope 3 Category 分開保存；Scope 1、Scope 2 不接受 Scope 3 Category。資訊不足時可保留空分類並以 `pending_items` 表示待確認事項。

對話模組每次都從 SQLite 讀取完整歷史，不使用 OpenAI Conversations API，也不新增 OpenAI Conversation ID。AI 回覆上限為 2,000 output tokens；歷史過長導致供應商拒絕請求時會回傳安全錯誤，不會靜默丟棄訊息。

有 `KnowledgeStore.id=1` 時，對話會將該 Vector Store 加入 Responses API 的 `file_search` 工具；沒有目前啟用的 ID 時，維持原本的對話流程。聊天不再從最新 `KnowledgeFile` 推斷 Vector Store，避免帳號切換後誤用舊文件所屬的 ID。

來源解析同時檢查 `file_search_call.results` 與 message output annotations；若沒有來源標註或解析不完整，會回傳空來源或 `source_complete=false`，不自行產生引用。

## 文件解析與知識庫 API

| 方法 | 路徑 | 用途 |
| --- | --- | --- |
| `POST` | `/knowledge/upload` | 驗證並保存 PDF、DOCX、XLSX，解析成 UTF-8 文字，上傳並等待 Vector Store 處理完成。 |
| `GET` | `/knowledge/files` | 查詢文件名稱、類型、大小、狀態與時間。 |
| `DELETE` | `/knowledge/files/{file_id}` | 依序移除 Vector Store 文件、OpenAI File 與本機文件；部分失敗會保留含失敗階段的 `failed` 紀錄，可供後續重試。 |

上傳檔案會以 UUID 檔名保存於 `data/knowledge_files/originals/`，解析後文字保存於 `data/knowledge_files/processed/`。允許的副檔名為 PDF、DOCX、XLSX，預設大小上限為 20 MB，可由 `KNOWLEDGE_MAX_UPLOAD_SIZE_MB` 調整。系統會驗證檔案簽章，不接受僅靠 Content-Type 宣稱的錯誤格式。

PDF 會保留頁碼；DOCX 會保留段落、標題與表格；XLSX 會讀取所有工作表並保留工作表名稱、欄位與資料對應。圖片型 PDF 暫不提供 OCR，無法擷取文字時會標記為失敗。

## OpenAI 設定

`.env.example` 僅提供設定格式，請在本機 `.env` 或環境變數中設定：

```env
OPENAI_API_KEY=你的 API Key
OPENAI_MODEL=gpt-5.6-luna
OPENAI_VECTOR_STORE_ID=
MAX_TOKENS_PER_TURN=2000
KNOWLEDGE_MAX_UPLOAD_SIZE_MB=20
```

API Key 不會寫入程式碼、日誌或 API 回應。未設定 API Key 時，聊天端點會回傳 `503`，但服務仍可啟動且 `/health` 正常運作。

第一次建立知識庫時，若 `KnowledgeStore` 尚無 `id=1` 紀錄，才會使用 `OPENAI_VECTOR_STORE_ID`；若該設定也留空，第一次成功上傳文件會建立 Vector Store，並將 ID 保存於 `knowledge_stores`。資料庫已有 ID 時，資料庫 ID 優先於 `.env`。

### 更換 OpenAI 帳號時切換 Vector Store

更換 API Key 後，不要直接讓新帳號沿用舊帳號的 Vector Store ID。先備份 `data/esg.db`，確認 `.env` 已設定新帳號的 `OPENAI_API_KEY`，再執行一次性切換腳本：

```powershell
python scripts/switch_vector_store.py --confirm SWITCH_VECTOR_STORE
```

腳本會使用目前 `.env` 的 API Key 建立新的 Vector Store，並更新 `KnowledgeStore.id=1`。舊的 `KnowledgeFile`、原始檔案路徑、OpenAI File ID、舊 Vector Store 與資料庫紀錄都不會刪除。切換成功後，使用新帳號重新上傳需要保留的 PDF；新上傳文件會使用新的 `KnowledgeStore` ID，聊天也會使用同一個目前 ID。

若建立或資料庫更新失敗，腳本會回報失敗，不會宣稱切換成功。腳本不會自動重新上傳舊文件，需由管理者逐份重新上傳。

## API 測試範例（PowerShell）

啟動服務：

```powershell
Copy-Item .env.example .env
# 編輯 .env 填入 OPENAI_API_KEY 與 OPENAI_MODEL
uvicorn app.main:app --reload
```

建立對話：

```powershell
$start = Invoke-RestMethod -Method Post `
  -Uri http://127.0.0.1:8000/chat/start `
  -ContentType "application/json" `
  -Body '{"message":"請開始設備排放源盤查"}'
$sessionId = $start.session_id
```

傳送訊息：

```powershell
Invoke-RestMethod -Method Post `
  -Uri http://127.0.0.1:8000/chat/message `
  -ContentType "application/json" `
  -Body (@{ session_id = $sessionId; content = "我們有一台使用天然氣的鍋爐" } | ConvertTo-Json)
```

查詢歷史：

```powershell
Invoke-RestMethod -Method Get `
  -Uri "http://127.0.0.1:8000/chat/$sessionId"
```

上傳文件：

```powershell
Invoke-RestMethod -Method Post `
  -Uri http://127.0.0.1:8000/knowledge/upload `
  -Form @{ file = Get-Item .\reference.docx }
```

也可在 Swagger UI `http://127.0.0.1:8000/docs` 使用 `POST /knowledge/upload` 的檔案選擇器測試。

上述呼叫會使用真實 OpenAI API，可能產生費用；一般 pytest 不會呼叫真實 API。

## 安裝與啟動

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
alembic upgrade head
uvicorn app.main:app --reload
```

啟動後可使用：

- Swagger UI：`http://127.0.0.1:8000/docs`
- ReDoc：`http://127.0.0.1:8000/redoc`
- 健康檢查：`GET http://127.0.0.1:8000/health`

健康檢查回應範例：

```json
{
  "status": "ok",
  "service": "ESG AI 設備排放源辨識服務",
  "version": "0.1.0",
  "timestamp": "2026-12-01T08:00:00+00:00"
}
```

## 測試

```powershell
pytest
```

目前測試涵蓋健康檢查 API、SQLite 資料庫模組、Pydantic Schema、Mock AI 對話 API、文件解析、Mock 知識庫 API、Assessment API、Alembic Migration 與整合流程；一般 pytest 不會呼叫真實 OpenAI API。

## 測試紀錄

- `tests/test_health.py`：1 passed。
- `/health`：測試通過。
- `tests/test_database.py`：資料庫建立、Session/Message、Assessment/EmissionSource 關聯、外鍵與知識庫資料表測試。
- `tests/test_schemas.py`：合法資料、必填欄位、空字串、confidence、role、category 與 JSON 序列化測試。
- `tests/test_chat.py`：Session 建立、訊息保存、歷史查詢、404、AI 失敗與缺少 API Key 測試，使用 Mock Responses API。
- `tests/test_document_parser.py`：PDF 頁碼、DOCX 段落與表格、XLSX 多工作表、錯誤格式與空白文件測試。
- `tests/test_knowledge.py`：文件上傳、Vector Store 建立與持久化、文件清單、刪除及遠端失敗狀態測試。
- `tests/test_assessment.py`：多排放源、ISO/GHG 雙標準、Scope 3 類別限制、待確認事項、活動數據、重複完成與查詢測試。
- 前台/後台結果分離測試：確認聊天只回傳 `display_result`，而完整 `verification_record` 保存於 SQLite 的 Message 或 EmissionSource。
- `tests/test_migrations.py`：獨立暫存資料庫的全新初始化，以及既有資料庫增量升級保留資料測試；需安裝 Alembic。
- `tests/test_integration.py`：Mock File Search、對話、來源追溯、雙標準排放源與 Assessment 查詢的完整流程測試。
- Vector Store ID 測試：確認資料庫既有 ID 優先於環境設定，以及空資料庫會將環境設定 ID 持久化。
- 遠端刪除可靠性測試：確認 OpenAI File 刪除失敗時保留資料庫紀錄、本機路徑與遠端 ID。
- AI File Search 整合測試：確認有完成文件時會傳入 `file_search` 工具。
- 來源追溯測試：確認相同原始檔名可由不同 OpenAI File ID 對應不同 `KnowledgeFile`，並解析 File Search results、annotations、PDF 頁碼與空來源。
- Mock 測試：已執行，未呼叫真實 OpenAI API。
- 真實 OpenAI API / Vector Store 測試：未執行，避免上傳真實文件或產生 API 費用。
- Stage 8 Migration、整合與錯誤處理程式已完成；本機現有 `.venv` 仍指向不存在的 Python 3.12，完整 pytest 需先重建環境並安裝 `requirements.txt`。
- Stage 8 真實 API 最小驗收：已執行 1 次唯讀 Vector Store 清單請求，OpenAI 回應 HTTP 401 Unauthorized；依限制停止，未執行檢索、端到端流程或任何遠端資源異動。Token 使用量與成本：無法取得。
- Stage 8 真實 API 重試驗收：共執行 3 次唯讀請求；成功取得既有 Vector Store、列出 2 筆 `completed` 文件，並完成 1 次 Responses API File Search。File Search 回傳 `file_search_call.results`，包含 `ISO14064-1_課堂筆記.pdf` 與 `GHG_Protocol_摘要.pdf` 的名稱及內容；本次結果未提供可驗證 PDF 頁碼，且 Vector Store 僅有 2 筆文件，未符合原先預期的 3 份 PDF。最後回應因 `max_output_tokens` 狀態為 `incomplete`，但檢索結果已取得。Token 使用量為 3,354（第 3 次請求回傳值）；API 使用成本：無法取得。
- 由於已達 3 次 API 上限，未執行汽油車輛雙標準分類與端到端流程；未修改程式、未新增隔離資料、未修改正式資料庫，也未異動遠端資源。
- 先前完整測試紀錄：34 passed，另有 6 個相依套件 deprecation warning。
- 本次修復後 pytest：尚未能執行；既有 `.venv` 指向不存在的 Python 3.12，系統 Python 又缺少 SSL，無法建立可安裝依賴的測試環境。已完成本次修改檔案的 AST 語法檢查。
- 第六、七階段本次 pytest：尚未能執行，原因同上；新增程式與測試已完成 AST 語法檢查。
