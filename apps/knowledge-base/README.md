# knowledge-base

Agent 抓回來的外部資料的共用快取層。Agent 要抓資料前先查這裡：有而且還沒過期就直接回傳，沒有或過期才真的去抓，抓完再寫回來。

## 為什麼需要它

Agent 每抓一次外部資料都要花 token 和時間。同一份資料被不同人重複詢問時，如果每次都重新抓，成本會跟著使用量等比例增加，而且沒有人知道哪些花費其實可以省下來。

這個元件處理兩件事：

- **省成本**：相同或語意相近的查詢共用同一份資料。
- **留紀錄**：每次查詢是「用了舊資料」還是「重新抓了一次」都會記下來，之後可以回頭檢討更新頻率設得合不合理。

## 查詢流程

`orchestrator.get_or_fetch` 依序做這幾件事：

1. 用 `(category, source_key)` 精確比對。`source_key` 來自正規化後的網址，沒有網址時用查詢文字產生。
2. 沒比對到，就把查詢文字轉成 embedding，在同一個類別裡做 cosine 相似度搜尋（pgvector HNSW index）。
3. 找到而且沒過期：直接回傳，不呼叫 Agent。
4. 找到但已過期：先回傳現有的舊內容，同時在背景重新抓取（stale-while-revalidate），呼叫端不用等。
5. 完全沒找到：同步呼叫該類別註冊的 Agent 抓取，寫入後回傳。

每次查詢的結果都寫進 `fetch_log`，可以統計各類別的命中率與過期率。

## 治理設計

- **更新頻率是資料，不是程式碼**：每個知識類別的 TTL 存在 `knowledge_categories.ttl_seconds`，可以用 `PATCH /api/knowledge/categories/{slug}` 調整，不用改程式重新部署。`schema.sql` 內建三個範例：

  | 類別 | TTL | 說明 |
  |---|---|---|
  | `stock-prices` | 1 小時 | 時效性高的資料 |
  | `regulations` | 30 天 | 法規變動慢 |
  | `company-profile` | 90 天 | 公司登記等靜態資料 |

- **每筆資料可以追溯到是哪一次 Agent 執行抓的**：重新抓取時，會把 Foundry 那次執行的 `run.id` 存進 `fetch_log.agent_run_id`。用量儀表板拿同一個 run id 呼叫 `GET /api/knowledge/activity?run_id=...`，就能在對話紀錄上標示這次回答是知識庫命中還是新抓的。
- **抓取方式可以替換**：`scraper_interface.py` 定義 `ScraperAgent` 介面，每個類別可以註冊不同的實作。內建的 `foundry_agent_scraper.py` 用 Foundry 上的 Agent 當預設抓取者，認證走 `DefaultAzureCredential`。

## 程式結構

```
backend/app/
├── schema.sql             PostgreSQL + pgvector 資料表定義
├── config.py              環境變數設定
├── db.py / models.py      SQLAlchemy 連線與 ORM models
├── embeddings.py          embedding provider（OpenAI／Azure OpenAI／離線測試用 fake）
├── dedup.py               查重：精確 key 比對＋語意相似度
├── ttl.py                 過期判斷與更新寫回
├── scraper_interface.py   抓取介面與註冊
├── foundry_agent_scraper.py  以 Foundry Agent 實作的抓取者
├── orchestrator.py        核心流程
└── main.py                FastAPI 端點
```

## API

| 端點 | 用途 |
|---|---|
| `POST /api/knowledge/query` | 查詢；必要時觸發抓取 |
| `POST /api/knowledge/ingest` | 直接寫入一筆資料 |
| `GET /api/knowledge/entries/{id}` | 讀取單筆 |
| `POST /api/knowledge/entries/{id}/refresh` | 強制重新抓取單筆 |
| `GET` / `POST` / `PATCH /api/knowledge/categories` | 管理類別與 TTL |
| `GET /api/knowledge/activity?run_id=` | 查某次 Agent 執行對應的查詢結果 |

## 本機執行

```bash
docker compose up -d          # Postgres 開在 localhost:55432，自動套用 schema.sql
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# .env 的 DATABASE_URL 改成 postgresql+psycopg://kb:kb@localhost:55432/knowledge_base
uvicorn app.main:app --reload --port 8001
```

沒有 OpenAI 或 Azure OpenAI 金鑰時，把 `EMBEDDING_PROVIDER` 設成 `fake` 可以先跑通流程。fake embedding 的語意不準，只適合測試。

`backend/smoke_test.py` 用假的抓取者走完整條路徑（未命中 → 抓取 → 命中 → 過期後背景更新 → run id 查詢），不需要 Azure 憑證：

```bash
python smoke_test.py
```

## 部署

`deploy/` 裡有三支腳本，部署目標是 Azure Container Apps。執行前先填好腳本開頭的 `EDIT THESE` 區塊。

| 腳本 | 用途 |
|---|---|
| `deploy.sh` | 建立 PostgreSQL（啟用 pgvector 並套用 `schema.sql`）、Managed Identity 和 Container App。資料庫連線字串與金鑰存成 secret |
| `enable-auth.sh` | 選用。開啟 Entra ID 驗證，沒帶有效 token 的請求一律回 401 |
| `setup-frontend-auth.sh` | 選用。建立儀表板前端取得 token 需要的應用程式註冊與權限範圍 |

Managed Identity 對 Foundry 專案的存取權需要手動授予，`deploy.sh` 結束時會印出步驟。

## 已知限制

- **run id 的對應還沒用真實流量驗證**：儀表板是用遙測裡的 `gen_ai.response.id` 去對應 `agent_run_id`，Foundry 實際寫出的屬性名稱是否一致，還需要確認。
- **API 沒有內建驗證**：CORS 只能擋瀏覽器，擋不住直接呼叫。部署時需要在前面加 Entra ID 驗證；儀表板前端已經支援帶 token 呼叫（設定 `VITE_MSAL_CLIENT_ID`、`VITE_MSAL_TENANT_ID`、`VITE_KNOWLEDGE_BASE_API_SCOPE` 後啟用）。
- 資料表用 `schema.sql` 建立，還沒有 migration 工具。
- 沒有批次重新整理的工具，只有查詢時觸發與單筆強制更新。
