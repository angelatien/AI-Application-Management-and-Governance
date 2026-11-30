# AI Application Management and Governance

企業導入 AI Agent 之後，接下來的問題通常不是「模型夠不夠聰明」，而是：

- **誰在用、用了多少？** 每位使用者、每個 Agent 的 token 與成本能不能被看見？
- **出問題找誰？** Agent 的每一次呼叫能不能追溯到觸發它的人？
- **怎麼控制風險？** 公開入口如何限流？工作流程如何設定預算上限？

這個專案以 Microsoft Foundry 為平台，實作幾個 AI 應用治理的元件，並記錄過程中發現的平台限制。

> 本專案的觀念部分參考 Microsoft 官方「企業 AI 應用管理與治理」教材；投影片屬於原作者，不收錄於本 repo。

## 專案組成

| 元件 | 說明 | 狀態 |
|---|---|---|
| [`apps/agent01-public-chat`](apps/agent01-public-chat) | 公開聊天入口：以 Managed Identity 代理呼叫 Foundry Agent，依 IP 限流，並自行記錄使用者身分與 token 用量 | ✅ |
| `apps/foundry-usage-dashboard` | 用量儀表板：以 KQL 查詢遙測資料，呈現每位使用者／Agent 的 token、成本與工作流程 | 整理中 |
| `apps/knowledge-base` | 知識庫快取：PostgreSQL + pgvector，含 TTL 與 stale-while-revalidate | 整理中 |
| `apps/research-app` | SOP 執行服務：拖拉式 SOP 編輯器、每日 token 預算、worker pool | 整理中 |

## 治理問題與對應設計

（整理中：可觀測性、使用者歸因、成本與預算控管、Agent 身分與權限）

## 發現與限制

- Foundry 的 GenAI span 不會記錄呼叫者身分，而且與觸發它的請求分屬不同 trace，無法靠 trace context 關聯。因此逐使用者的用量歸因必須由應用端自行記錄（詳見 `apps/agent01-public-chat/app/main.py` 開頭說明）。

## 想進一步探討的問題

（整理中）

## 安全說明

所有金鑰、連線字串、訂閱 ID 與服務網址都以環境變數提供，不放進 repo。
