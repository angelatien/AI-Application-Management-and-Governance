# agent01-public-chat

一個不需登入的公開聊天頁，背後是 Microsoft Foundry 上的 Agent。

## 為什麼需要它

Foundry Agent 的端點只接受 Microsoft Entra ID 驗證，沒有匿名或 API key 選項。這個服務持有一個 user-assigned managed identity（在專案上具 Foundry User 角色），代替瀏覽器端的使用者呼叫 Agent。

## 治理設計

- **限流**：任何人都能呼叫，所以依 client IP 限制頻率（預設 `20/hour`，可用 `RATE_LIMIT` 調整）。
- **輸入限制**：訊息最長 2000 字、名稱最長 40 字，並移除控制字元。
- **使用者歸因**：Foundry 本身的 span 不帶呼叫者身分，因此本服務自行建立一個與 Foundry GenAI span 欄位一致的 OpenTelemetry span，把 `enduser.id` 與回應中的 token 用量寫在同一個 span 上，供用量儀表板讀取。

## 環境變數

| 變數 | 用途 |
|---|---|
| `FOUNDRY_ACCOUNT` / `FOUNDRY_PROJECT` / `FOUNDRY_AGENT` | Foundry 資源、專案與 Agent 名稱 |
| `APPLICATIONINSIGHTS_CONNECTION_STRING` | 遙測；未設定時只做本機 log |
| `RATE_LIMIT` | 限流設定，預設 `20/hour` |

## 本機執行

```bash
pip install -r requirements.txt
uvicorn app.main:app --reload
```
