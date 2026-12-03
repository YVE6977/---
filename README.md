# ESG 碳盤查填報系統（Streamlit）

## 專案結構

```
報告用/
├── app.py                       # Streamlit 主程式（Streamlit Cloud 的 Main file）
├── esg_ai/                      # AI 客服小幫手模組
│   ├── client.py                #   讀取金鑰設定、呼叫 OpenAI Responses API + File Search
│   └── prompt.py                #   ISO 14064-1 盤查系統提示
├── data/資料庫.xlsx              # 運輸排放係數資料
├── requirements.txt             # Streamlit Cloud 安裝的套件
├── .streamlit/
│   ├── config.toml
│   └── secrets.toml.example     # 金鑰設定範本（真正的 secrets.toml 不上傳）
└── 碳排放源api/                  # FastAPI 後端（選用，Streamlit 不需要它也能跑 AI）
```

Streamlit 版的 AI 小幫手會直接呼叫 OpenAI，不用另外啟動 FastAPI 後端。它使用的知識庫（Vector Store）和後端是同一個。

## 本機執行

```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
streamlit run app.py
```

本機會依序從這些地方讀取金鑰：`.streamlit/secrets.toml` → 環境變數 → `碳排放源api/.env`。如果你已經有 `碳排放源api/.env`，就不用另外設定。

## 部署到 Streamlit Cloud

1. 把專案推到 GitHub（`.gitignore` 已排除 `.env`、`secrets.toml`、`.venv`、`*.db`，金鑰不會上傳）。
2. 到 <https://share.streamlit.io> → **Create app** → 選擇 repo 與分支，**Main file path** 填 `app.py`。
3. 在 **Advanced settings → Python version** 選 3.12。
4. 在 **Secrets** 貼上以下內容（填入你自己的值）：

   ```toml
   OPENAI_API_KEY = "sk-..."
   OPENAI_MODEL = "gpt-5.6-luna"
   OPENAI_VECTOR_STORE_ID = "vs_..."
   ```

5. 按 **Deploy**。之後如果要改金鑰，到 App 的 **Settings → Secrets** 修改即可，不用重新部署。
