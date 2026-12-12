#!/usr/bin/env bash
# =============================================================================
# Deploy research-app to Azure Container Apps(沿用 dashboard 的 RG/ACR/env)
# 執行前先確認 az login 且訂閱正確,並在 apps/research-app 目錄下執行:
#   bash deploy/deploy.sh
# 冪等:重跑=更新映像與設定。
# =============================================================================
set -euo pipefail

# ----------------------------- EDIT THESE ------------------------------------
LOCATION="eastus2"
RG="rg-foundry-dashboard"
ACR_NAME=""                                   # az acr list -g $RG 確認
ENV_NAME="cae-foundry-dashboard"               # az containerapp env list -g $RG 確認
APP_NAME="research-app"
IDENTITY_NAME="id-research-app"
# Foundry 資源的 ARM id:/subscriptions/<sub>/resourceGroups/<rg>/providers/Microsoft.CognitiveServices/accounts/<name>
FOUNDRY_RESOURCE_ID=""
FOUNDRY_OPENAI_ENDPOINT=""                    # https://<your-resource>.openai.azure.com/
APPINSIGHTS_RG=""                             # Foundry 專案連接的 App Insights 所在 RG
APPINSIGHTS_NAME=""
DASHBOARD_ORIGIN=""                           # 已部署的 dashboard 網址,作為 CORS 允許來源
STORAGE_ACCOUNT=""                            # Azure Files 帳戶(a-z0-9,≤24字元,需全域唯一)
SHARE_SOPS="research-sops"                     # 掛載於 /srv/sops,持久化 SOP 定義
SHARE_DATA="research-data"                     # 掛載於 /srv/data,持久化執行資料
ADMIN_API_KEY=""                               # 空=部署時自動 openssl rand -hex 16 產生並顯示
MAX_CONCURRENT_RUNS="2"                        # worker pool 併發上限(與排隊上限分開設定)
DAILY_TOKEN_BUDGET="2000000"                   # 每日(UTC)平台總 token 用量上限,<=0 = 不設上限
# -----------------------------------------------------------------------------

for v in ACR_NAME FOUNDRY_RESOURCE_ID FOUNDRY_OPENAI_ENDPOINT APPINSIGHTS_RG APPINSIGHTS_NAME DASHBOARD_ORIGIN STORAGE_ACCOUNT; do
  if [[ -z "${!v}" ]]; then
    echo "!! 請先在 EDIT THESE 區塊填入 $v"; exit 1
  fi
done

echo "==> Build image in ACR"
az acr build --registry "$ACR_NAME" --image "$APP_NAME:latest" . 1>/dev/null

echo "==> Managed identity"
az identity create -g "$RG" -n "$IDENTITY_NAME" -o none
IDENTITY_ID=$(az identity show -g "$RG" -n "$IDENTITY_NAME" --query id -o tsv)
IDENTITY_CLIENT_ID=$(az identity show -g "$RG" -n "$IDENTITY_NAME" --query clientId -o tsv)
IDENTITY_PRINCIPAL_ID=$(az identity show -g "$RG" -n "$IDENTITY_NAME" --query principalId -o tsv)

echo "==> Role: Cognitive Services OpenAI User on the Foundry resource"
az role assignment create \
  --assignee-object-id "$IDENTITY_PRINCIPAL_ID" \
  --assignee-principal-type ServicePrincipal \
  --role "Cognitive Services OpenAI User" \
  --scope "$FOUNDRY_RESOURCE_ID" -o none || echo "   (role may already exist)"

echo "==> Grant AcrPull to identity (required for image pull on first create)"
ACR_ID=$(az acr show -g "$RG" -n "$ACR_NAME" --query id -o tsv)
az role assignment create \
  --assignee-object-id "$IDENTITY_PRINCIPAL_ID" \
  --assignee-principal-type ServicePrincipal \
  --role AcrPull --scope "$ACR_ID" -o none || echo "   (role may already exist)"

# AAD 角色指派傳播通常需要 1-5 分鐘;若是首次建立 container app,
# 太早 pull image 可能會出現 UNAUTHORIZED。若仍然失敗,重新執行本腳本即可。
echo "==> 等待角色指派傳播(60s)"
sleep 60

# 需要 az extension: application-insights(az extension add -n application-insights)
echo "==> App Insights connection string"
APPINSIGHTS_CONN=$(az monitor app-insights component show \
  -g "$APPINSIGHTS_RG" -a "$APPINSIGHTS_NAME" --query connectionString -o tsv) || {
  echo "!! 取不到 App Insights connection string — 檢查 az extension add -n application-insights 與資源名稱"; exit 1; }

echo "==> Storage account for persistent SOPs/data (idempotent)"
az storage account create -g "$RG" -n "$STORAGE_ACCOUNT" -l "$LOCATION" \
  --sku Standard_LRS --kind StorageV2 -o none || echo "   (storage account may already exist)"

STORAGE_KEY=$(az storage account keys list -g "$RG" -n "$STORAGE_ACCOUNT" \
  --query "[0].value" -o tsv)

echo "==> File shares (idempotent)"
az storage share-rm create -g "$RG" --storage-account "$STORAGE_ACCOUNT" \
  --name "$SHARE_SOPS" -o none || echo "   (share $SHARE_SOPS may already exist)"
az storage share-rm create -g "$RG" --storage-account "$STORAGE_ACCOUNT" \
  --name "$SHARE_DATA" -o none || echo "   (share $SHARE_DATA may already exist)"

echo "==> Seed SOPs share if empty"
# 必須在 containerapp 掛載該 share 之前完成播種,避免第一個 revision
# 啟動時讀到空目錄(seed 與 mount 之間的競態)。
if ! az storage file list \
      --account-name "$STORAGE_ACCOUNT" --account-key "$STORAGE_KEY" \
      --share-name "$SHARE_SOPS" \
      --query "[?name=='invest-ab-comparison.json'] | length(@)" -o tsv | grep -qv '^0$'; then
  echo "   上傳 invest-ab-comparison.json 到 $SHARE_SOPS"
  az storage file upload \
    --account-name "$STORAGE_ACCOUNT" --account-key "$STORAGE_KEY" \
    --share-name "$SHARE_SOPS" \
    --source "backend/sops/invest-ab-comparison.json" -o none
else
  echo "   $SHARE_SOPS 已有 invest-ab-comparison.json,略過上傳"
fi

echo "==> Register Azure Files storage with Container Apps environment (idempotent)"
az containerapp env storage set \
  -g "$RG" --name "$ENV_NAME" \
  --storage-name sops-store \
  --azure-file-account-name "$STORAGE_ACCOUNT" \
  --azure-file-account-key "$STORAGE_KEY" \
  --azure-file-share-name "$SHARE_SOPS" \
  --access-mode ReadWrite -o none

az containerapp env storage set \
  -g "$RG" --name "$ENV_NAME" \
  --storage-name data-store \
  --azure-file-account-name "$STORAGE_ACCOUNT" \
  --azure-file-account-key "$STORAGE_KEY" \
  --azure-file-share-name "$SHARE_DATA" \
  --access-mode ReadWrite -o none

echo "==> Container app existence check"
if az containerapp show -g "$RG" -n "$APP_NAME" -o none 2>/dev/null; then
  APP_EXISTS=1
else
  APP_EXISTS=0
fi

echo "==> Admin API key"
# 冪等規則:
#  - EDIT THESE 區塊填了值 → 一律套用/輪替(操作者明確意圖)。
#  - 沒填值但 app 已存在且已有 admin-api-key secret → 沿用既有值,
#    不重新產生、不再傳 --secrets(避免每次重跑都換 key)。
#  - 其餘情況(首次建立,或沒填值但找不到既有 secret)→ 自動產生並顯示。
ADMIN_KEY_ACTION="generate"
if [ -n "$ADMIN_API_KEY" ]; then
  ADMIN_KEY_ACTION="explicit"
elif [ "$APP_EXISTS" = "1" ] && az containerapp secret list -g "$RG" -n "$APP_NAME" \
      --query "[?name=='admin-api-key'].name" -o tsv | grep -q .; then
  ADMIN_KEY_ACTION="reuse"
fi

case "$ADMIN_KEY_ACTION" in
  explicit)
    echo "   使用 EDIT THESE 區塊指定的 ADMIN_API_KEY(套用/輪替)"
    ;;
  reuse)
    echo "   沿用既有 admin key(未變更)"
    ;;
  generate)
    ADMIN_API_KEY=$(openssl rand -hex 16)
    echo "   已產生新 admin key: $ADMIN_API_KEY"
    echo "   請保存 ADMIN_API_KEY: $ADMIN_API_KEY"
    ;;
esac

echo "==> Container app"
ACR_SERVER="$ACR_NAME.azurecr.io"
if [ "$APP_EXISTS" = "1" ]; then
  if [ "$ADMIN_KEY_ACTION" = "reuse" ]; then
    az containerapp update -g "$RG" -n "$APP_NAME" \
      --image "$ACR_SERVER/$APP_NAME:latest" \
      --revision-suffix "r$(date +%s)" \
      --set-env-vars \
        FAKE_MODELS=false \
        FOUNDRY_OPENAI_ENDPOINT="$FOUNDRY_OPENAI_ENDPOINT" \
        FOUNDRY_RESOURCE_ID="$FOUNDRY_RESOURCE_ID" \
        AZURE_CLIENT_ID="$IDENTITY_CLIENT_ID" \
        APPLICATIONINSIGHTS_CONNECTION_STRING="$APPINSIGHTS_CONN" \
        CORS_ORIGINS="$DASHBOARD_ORIGIN" \
        KB_BASE_URL="" \
        MAX_CONCURRENT_RUNS="$MAX_CONCURRENT_RUNS" \
        DAILY_TOKEN_BUDGET="$DAILY_TOKEN_BUDGET" \
        ADMIN_API_KEY=secretref:admin-api-key \
      -o none
  else
    # az containerapp update 不支援 --secrets(create-only 參數,直接傳會
    # 出現 "unrecognized arguments")。既有 app 要設定/輪替 secret 得先用
    # `az containerapp secret set` 寫入,再跑不帶 --secrets 的 update。
    az containerapp secret set -g "$RG" -n "$APP_NAME" \
      --secrets admin-api-key="$ADMIN_API_KEY" -o none
    az containerapp update -g "$RG" -n "$APP_NAME" \
      --image "$ACR_SERVER/$APP_NAME:latest" \
      --revision-suffix "r$(date +%s)" \
      --set-env-vars \
        FAKE_MODELS=false \
        FOUNDRY_OPENAI_ENDPOINT="$FOUNDRY_OPENAI_ENDPOINT" \
        FOUNDRY_RESOURCE_ID="$FOUNDRY_RESOURCE_ID" \
        AZURE_CLIENT_ID="$IDENTITY_CLIENT_ID" \
        APPLICATIONINSIGHTS_CONNECTION_STRING="$APPINSIGHTS_CONN" \
        CORS_ORIGINS="$DASHBOARD_ORIGIN" \
        KB_BASE_URL="" \
        MAX_CONCURRENT_RUNS="$MAX_CONCURRENT_RUNS" \
        DAILY_TOKEN_BUDGET="$DAILY_TOKEN_BUDGET" \
        ADMIN_API_KEY=secretref:admin-api-key \
      -o none
  fi
else
  az containerapp create -g "$RG" -n "$APP_NAME" \
    --environment "$ENV_NAME" \
    --image "$ACR_SERVER/$APP_NAME:latest" \
    --registry-server "$ACR_SERVER" \
    --registry-identity "$IDENTITY_ID" \
    --user-assigned "$IDENTITY_ID" \
    --ingress external --target-port 8000 \
    --min-replicas 1 --max-replicas 1 \
    --secrets admin-api-key="$ADMIN_API_KEY" \
    --env-vars \
      FAKE_MODELS=false \
      FOUNDRY_OPENAI_ENDPOINT="$FOUNDRY_OPENAI_ENDPOINT" \
      FOUNDRY_RESOURCE_ID="$FOUNDRY_RESOURCE_ID" \
      AZURE_CLIENT_ID="$IDENTITY_CLIENT_ID" \
      APPLICATIONINSIGHTS_CONNECTION_STRING="$APPINSIGHTS_CONN" \
      CORS_ORIGINS="$DASHBOARD_ORIGIN" \
      KB_BASE_URL="" \
      MAX_CONCURRENT_RUNS="$MAX_CONCURRENT_RUNS" \
      DAILY_TOKEN_BUDGET="$DAILY_TOKEN_BUDGET" \
      ADMIN_API_KEY=secretref:admin-api-key \
    -o none
fi

echo "==> Attach Azure Files volumes (idempotent YAML/JSON patch)"
# az containerapp CLI 沒有直接掛 volume 的參數,官方建議路線是
# `az containerapp show -o yaml` → 編輯 template.volumes / volumeMounts →
# `az containerapp update --yaml`。本機/部署環境不保證有 pyyaml,
# 所以改用 `-o json` + python3 內建 json 模組編輯,再把同一份 JSON
# 檔案餵給 `az containerapp update --yaml`——JSON 是 YAML 的子集,
# az CLI 的 YAML 解析器可以直接吃合法 JSON。重複執行只是把同樣的
# volumes/volumeMounts 設一次,結果冪等。
#
# 重要坑:`az containerapp show` 回傳的 properties.configuration.secrets
# 只有 name,value 一律是 null(masked)。如果原封不動把這段 JSON 餵回
# `update --yaml`,等於把 admin-api-key 的值覆寫成 null(輕則報錯、重則
# 直接把既有 secret 清空)。修法:整段刪掉 configuration.secrets 再寫檔
# ——根據 MS 文件,--yaml 更新時省略 secrets 欄位=不動既有 secrets。
APP_JSON=$(mktemp /tmp/research-app-config.XXXXXX)  # BSD mktemp only 補在結尾的 X,不支援後綴,故不加 .json
az containerapp show -g "$RG" -n "$APP_NAME" -o json > "$APP_JSON"

python3 - "$APP_JSON" <<'PYEOF'
import json
import sys

path = sys.argv[1]
with open(path) as f:
    cfg = json.load(f)

# 見上方 shell 註解:secrets 的 value 在 show 輸出中被 mask 成 null,
# 原樣寫回會清掉/弄壞既有 secret,所以整段移除,讓 update --yaml
# 保留現有 secrets 不動。
cfg["properties"].get("configuration", {}).pop("secrets", None)

tmpl = cfg["properties"]["template"]
# ACA 會自動產生新 revision 名,沿用舊 suffix 會撞名
tmpl.pop("revisionSuffix", None)
volumes = [v for v in tmpl.get("volumes") or [] if v.get("name") not in ("sops-vol", "data-vol")]
volumes.append({"name": "sops-vol", "storageType": "AzureFile", "storageName": "sops-store"})
volumes.append({"name": "data-vol", "storageType": "AzureFile", "storageName": "data-store"})
tmpl["volumes"] = volumes

container = tmpl["containers"][0]
mounts = [m for m in container.get("volumeMounts") or [] if m.get("volumeName") not in ("sops-vol", "data-vol")]
mounts.append({"volumeName": "sops-vol", "mountPath": "/srv/sops"})
mounts.append({"volumeName": "data-vol", "mountPath": "/srv/data"})
container["volumeMounts"] = mounts

with open(path, "w") as f:
    json.dump(cfg, f)
PYEOF

az containerapp update -g "$RG" -n "$APP_NAME" --yaml "$APP_JSON" -o none
rm -f "$APP_JSON"

FQDN=$(az containerapp show -g "$RG" -n "$APP_NAME" \
  --query properties.configuration.ingress.fqdn -o tsv)
echo "==> Done: https://$FQDN"
