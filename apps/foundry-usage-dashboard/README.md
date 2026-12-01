# foundry-usage-dashboard

把 Microsoft Foundry 的遙測資料整理成「誰用了多少、花了多少、走了哪些流程」的用量儀表板。

目前放上來的是後端（FastAPI + KQL 查詢層），前端整理中。

## 它回答哪些治理問題

| 問題 | 對應 API |
|---|---|
| 整體用量與成本是多少？ | `/api/overview`：活躍使用者、執行次數、成功率、token、估計成本、平均延遲 |
| 每個人用了多少？ | `/api/users`：每位使用者的執行次數、token、估計成本、常用 Agent |
| 使用者怎麼使用 Agent？ | `/api/workflows`：使用者 → Agent → 工具 → 結果的路徑與各步驟延遲 |
| 某一次執行花在哪裡？ | `/api/runs`、`/api/runs/{id}`：每個步驟的 token 與預算上限對照 |
| 實際問了什麼？ | `/api/conversations`：提示與回應內容（需額外權限，見下方） |
| 遙測資料裡到底有沒有使用者身分？ | `/api/diagnose`：檢查實際存在哪些欄位 |

## 資料來源

Foundry 專案連接 Application Insights 之後，Agent 的每次執行會以 OpenTelemetry GenAI 格式寫入 Log Analytics。後端用 KQL 查詢這些資料，再整理成前端需要的形狀。

```
backend/app/
├── main.py          API 端點
├── kql.py           KQL 查詢範本（遙測欄位說明在檔案開頭）
├── azure_client.py  Log Analytics 查詢（DefaultAzureCredential）
├── services.py      資料整形：路徑圖、排行、成本估算
├── demo_data.py     未設定 workspace 時使用的展示資料
└── config.py        設定、模型價格表、SOP 步驟與預算定義
```

## 設計重點

- **使用者歸因**：GenAI 遙測本身沒有「終端使用者」欄位，查詢時依序嘗試 `UserId`、`UserAuthenticatedId`、`enduser.id`、`gen_ai.user.id`，都沒有才歸為 `unknown`。實際驗證後發現 `enduser.id` 會被寫進 `UserAuthenticatedId` 欄位，而不是屬性包。
- **成本估算**：遙測只有 token 數，沒有金額。成本由後端依模型價格表換算，價格可用 `MODEL_PRICES_JSON` 覆寫。
- **預算上限**：每個 SOP 的總預算與每一步的 token 上限不存在於遙測，是儀表板這一側的定義（`SOP_CONFIG_JSON`）。
- **對話內容的權限**：提示與回應原文存放在 `AppGenAIContent` 資料表，讀取需要 Privileged Monitoring Data Reader 角色；只有 Log Analytics Reader 時，後端會退回只讀 span 上的資料。
- **展示模式**：沒有設定 workspace 時自動使用固定種子產生的展示資料，資料形狀與 KQL 查詢結果相同，所以整形邏輯只有一套。

## 環境變數

| 變數 | 用途 |
|---|---|
| `LOG_ANALYTICS_WORKSPACE_ID` | Log Analytics workspace ID；留空則使用展示資料 |
| `AZURE_CLIENT_ID` | 選用，user-assigned managed identity 的 client ID |
| `MODEL_PRICES_JSON` | 選用，覆寫模型價格表 |
| `SOP_CONFIG_JSON` | 選用，覆寫 SOP 步驟、預算與模型分級 |

## 本機執行

```bash
cd backend
pip install -r requirements.txt
uvicorn app.main:app --reload
```

不設定任何環境變數即可用展示資料啟動，API 文件在 `http://localhost:8000/docs`。
