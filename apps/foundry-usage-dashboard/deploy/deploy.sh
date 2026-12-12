#!/usr/bin/env bash
# =============================================================================
# Deploy the Foundry Usage Dashboard to Azure Container Apps
#
# Prerequisites:
#   * az CLI logged in:  az login
#   * Run from apps/foundry-usage-dashboard:  bash deploy/deploy.sh
#
# What it creates:
#   * Resource group, Azure Container Registry, Container Apps environment
#   * A user-assigned managed identity with "Log Analytics Reader" on the
#     workspace that backs your Foundry Application Insights resource
#   * The container app (built in-cloud with `az acr build` — no local Docker)
# =============================================================================
set -euo pipefail

# =============================================================================
# 重新部署既有環境(不要重跑整支腳本)
#
# 若資源(RG/ACR/env/identity/role)已經建立過,重跑整支腳本沒有意義且
# ACR_NAME 每次都會用新的 $RANDOM 產生,不會指到既有的 ACR。既有環境要
# 重新部署(例如改了程式碼,或要補上 VITE_RESEARCH_APP_URL build-arg)
# 請直接執行下列兩個指令即可:
#
#   az acr build --registry <your-acr-name> \
#     --image foundry-usage-dashboard:latest \
#     --build-arg VITE_RESEARCH_APP_URL=https://<research-app FQDN> .
#
#   az containerapp update -g rg-foundry-dashboard -n foundry-usage-dashboard \
#     --image <your-acr-name>.azurecr.io/foundry-usage-dashboard:latest \
#     --revision-suffix "r$(date +%s)"
# =============================================================================

# ----------------------------- EDIT THESE ------------------------------------
LOCATION="eastus2"                         # or japaneast / southeastasia ...
RG="rg-foundry-dashboard"                  # resource group to create/use
ACR_NAME="foundrydashacr$RANDOM"         # must be globally unique, a-z0-9
APP_NAME="foundry-usage-dashboard"
ENV_NAME="cae-foundry-dashboard"
IDENTITY_NAME="id-foundry-dashboard"

# Research app URL for the "研究執行" tab's build-arg. Leave empty to build
# without it (tab disabled); set to the research-app FQDN to enable it.
VITE_RESEARCH_APP_URL=""

# The Log Analytics workspace backing the App Insights resource connected to
# your Foundry project.
#   Portal: Application Insights -> Overview -> "Workspace" -> Overview
#   /subscriptions/<sub>/resourceGroups/<rg>/providers/Microsoft.OperationalInsights/workspaces/<name>
LOG_ANALYTICS_WORKSPACE_RESOURCE_ID=""
LOG_ANALYTICS_WORKSPACE_GUID=""
# -----------------------------------------------------------------------------

if [[ -z "$LOG_ANALYTICS_WORKSPACE_RESOURCE_ID" || -z "$LOG_ANALYTICS_WORKSPACE_GUID" ]]; then
  echo "!! Set LOG_ANALYTICS_WORKSPACE_RESOURCE_ID and LOG_ANALYTICS_WORKSPACE_GUID first."
  echo "   (Leave them set and re-run; the app will run in demo mode if you skip role assignment.)"
  exit 1
fi

echo "==> Resource group"
az group create --name "$RG" --location "$LOCATION" -o none

echo "==> Container registry ($ACR_NAME)"
az acr create --resource-group "$RG" --name "$ACR_NAME" --sku Basic -o none

echo "==> Build image in ACR (no local Docker needed)"
BUILD_ARGS=()
if [[ -n "$VITE_RESEARCH_APP_URL" ]]; then
  BUILD_ARGS+=(--build-arg "VITE_RESEARCH_APP_URL=$VITE_RESEARCH_APP_URL")
fi
az acr build --registry "$ACR_NAME" --image "$APP_NAME:latest" "${BUILD_ARGS[@]}" . 1>/dev/null

echo "==> User-assigned managed identity"
az identity create --resource-group "$RG" --name "$IDENTITY_NAME" -o none
IDENTITY_ID=$(az identity show -g "$RG" -n "$IDENTITY_NAME" --query id -o tsv)
IDENTITY_CLIENT_ID=$(az identity show -g "$RG" -n "$IDENTITY_NAME" --query clientId -o tsv)
IDENTITY_PRINCIPAL_ID=$(az identity show -g "$RG" -n "$IDENTITY_NAME" --query principalId -o tsv)

echo "==> Grant 'Log Analytics Reader' on the workspace"
az role assignment create \
  --assignee-object-id "$IDENTITY_PRINCIPAL_ID" \
  --assignee-principal-type ServicePrincipal \
  --role "Log Analytics Reader" \
  --scope "$LOG_ANALYTICS_WORKSPACE_RESOURCE_ID" -o none || \
  echo "   (role may already exist — continuing)"

echo "==> Container Apps environment"
az containerapp env create \
  --name "$ENV_NAME" --resource-group "$RG" --location "$LOCATION" -o none

echo "==> Container app"
ACR_SERVER=$(az acr show -g "$RG" -n "$ACR_NAME" --query loginServer -o tsv)
az containerapp create \
  --name "$APP_NAME" \
  --resource-group "$RG" \
  --environment "$ENV_NAME" \
  --image "$ACR_SERVER/$APP_NAME:latest" \
  --registry-server "$ACR_SERVER" \
  --registry-identity "$IDENTITY_ID" \
  --user-assigned "$IDENTITY_ID" \
  --target-port 8000 \
  --ingress external \
  --min-replicas 0 --max-replicas 2 \
  --cpu 0.5 --memory 1.0Gi \
  --env-vars \
      "LOG_ANALYTICS_WORKSPACE_ID=$LOG_ANALYTICS_WORKSPACE_GUID" \
      "AZURE_CLIENT_ID=$IDENTITY_CLIENT_ID" \
  -o none

FQDN=$(az containerapp show -g "$RG" -n "$APP_NAME" --query properties.configuration.ingress.fqdn -o tsv)
echo ""
echo "=============================================================="
echo " Deployed:  https://$FQDN"
echo ""
echo " Next steps:"
echo "  * Restrict access (recommended): enable Entra ID auth"
echo "      az containerapp auth microsoft update -g $RG -n $APP_NAME ..."
echo "  * Redeploy after code changes:"
echo "      az acr build --registry $ACR_NAME --image $APP_NAME:latest ."
echo "      az containerapp update -g $RG -n $APP_NAME --image $ACR_SERVER/$APP_NAME:latest"
echo "=============================================================="
