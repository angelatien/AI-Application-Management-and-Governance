# research-app

把一份多步驟的研究流程（SOP）交給模型執行的服務。範例 SOP 是「標的 A vs 標的 B 季度法說比較」：抓資料、摘要、分類、交叉比對、擷取財測、產出比較表，最後輸出 Excel 與簡報。

> 範例用的公司與數字都是虛構的示意資料（`backend/seed/data`）。

## 為什麼需要它

一個 Agent 流程通常不只呼叫模型一次。步驟一多，就會遇到幾個管理上的問題：

- 某一步的輸出失控，把整次執行的 token 吃光，事後才發現。
- 很多人同時按下執行，費用和模型的流量上限一起被衝破。
- 流程寫死在程式裡，業務單位想調整步驟或提示詞，就得請工程師改程式重新部署。

這個元件把這三件事變成可以設定、可以檢查的規則。

## 治理設計

- **三層 token 上限**

  | 層級 | 設定位置 | 超過時 |
  |---|---|---|
  | 每一步的軟上限 `soft_limit` | SOP 的步驟 | 記一次警示，繼續執行 |
  | 每一步的硬上限 `hard_limit` | SOP 的步驟 | 立刻中止，已完成的產出保留 |
  | 單次執行總預算 `budget` | SOP | 立刻中止，已完成的產出保留 |

  另外有平台層的每日總量 `DAILY_TOKEN_BUDGET`（以 UTC 換日）：當天用量達到上限後，不再接受新的執行。

- **同時執行數與排隊數分開限制**：`MAX_CONCURRENT_RUNS` 個 worker 從佇列取工作；排隊中的執行超過 `MAX_QUEUED_RUNS` 時直接回 429，不會無限堆積。

- **SOP 是資料，不是程式**：每份 SOP 是 `backend/sops/` 裡的一個 JSON 檔，記錄步驟順序、提示詞、用哪一級模型和各項上限。管理端 API 可以新增、修改、停用，存檔時就檢查格式、工具名稱和必要參數，不用等到執行才出錯。

- **模型用「層級」指定**：步驟寫 small／medium／advanced，實際對應哪個部署由環境變數決定。之後換模型不用逐一修改 SOP；需要時也可以直接指定部署名稱。

- **每次執行都帶著使用者身分**：執行時送出 OpenTelemetry GenAI 格式的遙測，整次執行一個 span、每個步驟一個 span，記錄使用者、模型和 token 數。欄位名稱跟用量儀表板一致，所以 [`foundry-usage-dashboard`](../foundry-usage-dashboard) 可以直接讀到這個服務的用量。

- **中斷有紀錄**：服務重啟時，原本執行到一半的工作會標記為 `interrupted`，不會永遠停在「執行中」。

## 執行流程

1. `POST /api/runs` 依序檢查：SOP 是否啟用、今日總量是否已滿、排隊是否已滿。通過後建立執行紀錄並放進佇列。
2. worker 取出工作，由 `engine.execute_run` 依序執行每個步驟。前面步驟的輸出可以在後面步驟的提示詞裡用 `{步驟id}` 引用。
3. 每個步驟結束就結算 token、估算成本、判斷是否超過上限，並把進度透過 `GET /api/runs/{id}/events`（Server-Sent Events）即時送給前端。
4. 產出的檔案放在該次執行的資料夾，從 `GET /api/runs/{id}/artifacts/{filename}` 下載。

步驟有三種：

| 種類 | 說明 | 範例 |
|---|---|---|
| `model` | 呼叫模型 | 摘要、分類、交叉比對 |
| `tool` | 執行程式，不呼叫模型 | `fetch_reports` 抓文件、`export_files` 輸出 Excel 與簡報 |
| `tool+model` | 先呼叫模型取得數字，再交給程式計算 | `valuation_model`：EPS × 本益比情境 |

## 程式結構

```
backend/
  app/
    main.py        API、佇列與 worker
    engine.py      逐步執行、token 結算、上限判斷
    sop.py         SOP 格式與驗證、提示詞佔位符
    sop_store.py   SOP 檔案的讀寫
    models.py      執行紀錄（存成 JSON 檔）
    llm.py         模型呼叫、列舉 Foundry 上的部署、離線假模型
    tools.py       工具步驟
    usage.py       每日總量計數
    events.py      把執行進度送到 SSE
    telemetry.py   OpenTelemetry 設定
    kb.py          knowledge-base 的呼叫端
    config.py      設定與模型價格表
  sops/            SOP 定義
  seed/            範例文件，以及把文件寫進 knowledge-base 的腳本
  smoke_test.py    離線端到端測試
```

## 本機執行

不需要 Azure 帳號。`FAKE_MODELS=1` 時模型回覆固定的示意內容。

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # 預設 FAKE_MODELS=1
uvicorn app.main:app --reload --port 8002
```

測試：

```bash
python smoke_test.py
```

`fetch_reports` 預設讀 `seed/data` 裡的本地檔案。要改成從 [`knowledge-base`](../knowledge-base) 讀取，先啟動 knowledge-base，執行 `python seed/seed_kb.py` 寫入範例文件，再把 `.env` 的 `KB_BASE_URL` 設為它的位址。

## 接上 Foundry

`.env` 設 `FAKE_MODELS=0` 和 `FOUNDRY_OPENAI_ENDPOINT`。認證用 `DefaultAzureCredential`，不使用 API key；執行身分需要該 Foundry 資源的 Cognitive Services OpenAI User 角色。

新模型的單價不在 `config.py` 的價格表時，成本會用 `default` 單價估算，可以用 `MODEL_PRICES_JSON` 補上。

## 寫 SOP 時要注意的事

- `{步驟id}` 只能引用排在前面的步驟。其他大括號會原樣送給模型，所以提示詞裡可以直接寫 JSON 範例。
- 兩個工具對輸入格式有要求：

  | 工具 | 讀取的輸入 | 需要的格式 |
  |---|---|---|
  | `export_files` | id 為 `comparison_analysis` 的步驟；沒有時用上一步的輸出 | `{"rows": [{"item","a","b","verdict"}], "analysis": "…"}` |
  | `valuation_model` | 本步驟自己的提示詞輸出 | `{"eps_a": 數字, "eps_b": 數字, "narrative_a": "…", "narrative_b": "…"}` |

- 模型常常在 JSON 外面多包一層 code fence，兩個工具都會先去掉再解析。
- gpt-5 系列的推理 token 也算在硬上限裡。上限設太低時，步驟會以「用完 token 上限」失敗，不會回傳空白。
