# AI Application Management and Governance

企業導入 AI Agent 之後，接下來的問題通常不是「模型夠不夠聰明」，而是：

- **誰在用、用了多少？** 每位使用者、每個 Agent 的 token 與成本能不能被看見？
- **出問題找誰？** Agent 的每一次呼叫能不能追溯到觸發它的人？
- **怎麼控制風險？** 公開入口如何限流？工作流程如何設定預算上限？

這個專案以 Microsoft Foundry 為平台，實作幾個 AI 應用治理的元件，並記錄過程中發現的平台限制。

> 治理觀念參考 Microsoft Agent 365 與 Microsoft Foundry 的官方文件。

## 專案組成

| 元件 | 說明 | 狀態 |
|---|---|---|
| [`apps/agent01-public-chat`](apps/agent01-public-chat) | 公開聊天入口：以 Managed Identity 代理呼叫 Foundry Agent，依 IP 限流，並自行記錄使用者身分與 token 用量 | ✅ |
| [`apps/foundry-usage-dashboard`](apps/foundry-usage-dashboard) | 用量儀表板：以 KQL 查詢遙測資料，呈現每位使用者／Agent 的 token、成本與工作流程 | ✅ |
| [`apps/knowledge-base`](apps/knowledge-base) | 知識庫快取：PostgreSQL + pgvector，含 TTL 與 stale-while-revalidate | ✅ |
| [`apps/research-app`](apps/research-app) | SOP 執行服務：拖拉式 SOP 編輯器、每日 token 預算、worker pool | 後端 ✅，前端整理中 |

## 治理問題與對應設計

（整理中：可觀測性、使用者歸因、成本與預算控管、Agent 身分與權限）

## 發現與限制

### 平台會記錄 Agent 用了多少，但不會記錄是誰用的

原本的設計是：使用者在聊天頁輸入名字，聊天入口把名字一起傳給 Foundry 上的 Agent，之後再從 Foundry 的監控紀錄算出每個人用了多少 token。

實際查詢監控資料後發現行不通：

1. Foundry 的紀錄有 token 用量和模型名稱，但沒有呼叫者是誰，傳過去的名字也沒有被記下來。
2. Foundry 會為 Agent 另外開一組新的紀錄，跟聊天入口的紀錄沒有共同編號，無法對起來。

因此改由聊天入口自己記錄：收到 Agent 回覆時，把「是誰」和「這次用了多少 token」寫在同一筆紀錄裡，欄位格式跟 Foundry 一致，讓用量儀表板可以直接讀取（技術細節見 `apps/agent01-public-chat/app/main.py` 開頭說明）。

**這件事的意義**：企業要管理 AI，第一步是知道誰用了多少、出問題時找誰負責。平台內建的監控不一定能回答這些問題，責任歸屬需要在系統設計時就規劃好。

## 想進一步探討的問題

（整理中）

## 安全說明

所有金鑰、連線字串、訂閱 ID 與服務網址都以環境變數提供，不放進 repo。
