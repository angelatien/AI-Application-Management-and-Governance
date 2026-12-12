#!/usr/bin/env bash
# =============================================================================
# Deploy the KnowledgeBase API to Azure Container Apps
#
# Prerequisites:
#   * az CLI logged in:  az login
#   * Docker running locally — used once, to apply schema.sql through a
#     throwaway psql container (NOT to build the image; the image is built
#     in-cloud with `az acr build`, same as foundry-usage-dashboard)
#   * Run from anywhere in the repo: bash deploy/deploy.sh
#
# What it creates:
#   * Resource group, Azure Container Registry, Container Apps environment
#   * Azure Database for PostgreSQL Flexible Server, with the pgvector
#     extension allow-listed + schema.sql applied
#   * A user-assigned managed identity (AcrPull is granted automatically via
#     --registry-identity; Foundry project access is NOT automatic — see the
#     manual step this script prints at the end)
#   * The container app, ingress external (the dashboard frontend calls this
#     API directly from the browser — see CORS_ORIGINS below)
#
# What it deliberately does NOT do (see README "已知限制" / script output):
#   * No auth on the API itself — CORS only blocks *browser* callers, not
#     curl/scripts. Fine for a demo/internal deployment, not for anything
#     with sensitive content.
#   * Postgres firewall allows "Azure services" broadly, not scoped to just
#     this container app (Flexible Server doesn't support VNet integration
#     without a bunch more setup) — tighten with VNet-integrated private
#     access for production.
# =============================================================================
set -euo pipefail
cd "$(dirname "$0")/.."   # apps/knowledge-base, regardless of cwd

# ----------------------------- EDIT THESE ------------------------------------
LOCATION="eastus2"                         # or japaneast / southeastasia ...
RG="rg-knowledge-base"                     # resource group to create/use
ACR_NAME="kbacr$RANDOM"                    # must be globally unique, a-z0-9
APP_NAME="knowledge-base-api"
ENV_NAME="cae-knowledge-base"
IDENTITY_NAME="id-knowledge-base"

PG_SERVER="kb-pg-$RANDOM"                  # must be globally unique
PG_ADMIN_USER="kbadmin"
PG_DB="knowledge_base"

# Azure AI Foundry Agent Service — see README.md "治理設計".
# Project endpoint: ai.azure.com -> your project -> Overview -> "Project endpoint"
FOUNDRY_PROJECT_ENDPOINT=""
FOUNDRY_AGENT_NAME="agent01"

# Embedding provider actually used in production — do NOT use "fake" here,
# that's the offline-testing stand-in from embeddings.py.
EMBEDDING_PROVIDER="openai"                # openai | azure_openai
EMBEDDING_MODEL="text-embedding-3-small"
EMBEDDING_DIM="1536"
OPENAI_API_KEY=""                          # required if EMBEDDING_PROVIDER=openai
AZURE_OPENAI_ENDPOINT=""                   # required if EMBEDDING_PROVIDER=azure_openai
AZURE_OPENAI_API_KEY=""

# Browser origins allowed to call this API directly (your deployed dashboard
# URL). Comma-separated, no trailing slash.
CORS_ORIGINS="http://localhost:5173"
# -----------------------------------------------------------------------------

if [[ -z "$FOUNDRY_PROJECT_ENDPOINT" ]]; then
  echo "!! Set FOUNDRY_PROJECT_ENDPOINT first — every KB miss calls agent01 through it."
  exit 1
fi
if [[ "$EMBEDDING_PROVIDER" == "openai" && -z "$OPENAI_API_KEY" ]]; then
  echo "!! EMBEDDING_PROVIDER=openai but OPENAI_API_KEY is empty."
  exit 1
fi
if [[ "$EMBEDDING_PROVIDER" == "azure_openai" && ( -z "$AZURE_OPENAI_ENDPOINT" || -z "$AZURE_OPENAI_API_KEY" ) ]]; then
  echo "!! EMBEDDING_PROVIDER=azure_openai but AZURE_OPENAI_ENDPOINT/AZURE_OPENAI_API_KEY is empty."
  exit 1
fi

echo "==> Resource group"
az group create --name "$RG" --location "$LOCATION" -o none

echo "==> Container registry ($ACR_NAME)"
az acr create --resource-group "$RG" --name "$ACR_NAME" --sku Basic -o none

echo "==> Build image in ACR (no local Docker image build needed)"
az acr build --registry "$ACR_NAME" --image "$APP_NAME:latest" ./backend 1>/dev/null

echo "==> User-assigned managed identity"
az identity create --resource-group "$RG" --name "$IDENTITY_NAME" -o none
IDENTITY_ID=$(az identity show -g "$RG" -n "$IDENTITY_NAME" --query id -o tsv)
IDENTITY_CLIENT_ID=$(az identity show -g "$RG" -n "$IDENTITY_NAME" --query clientId -o tsv)
IDENTITY_PRINCIPAL_ID=$(az identity show -g "$RG" -n "$IDENTITY_NAME" --query principalId -o tsv)

echo "==> PostgreSQL Flexible Server ($PG_SERVER) — this step takes a few minutes"
# Guarantee upper/lower/digit/symbol so it passes Azure's password policy
# regardless of what openssl happens to produce.
PG_ADMIN_PASSWORD="Kb$(openssl rand -hex 16)!9"
az postgres flexible-server create \
  --resource-group "$RG" --name "$PG_SERVER" --location "$LOCATION" \
  --admin-user "$PG_ADMIN_USER" --admin-password "$PG_ADMIN_PASSWORD" \
  --sku-name Standard_B1ms --tier Burstable --storage-size 32 --version 16 \
  --public-access 0.0.0.0 \
  --database-name "$PG_DB" -o none
# --public-access 0.0.0.0 is an Azure CLI convention meaning "allow Azure
# services/resources within Azure IP ranges", NOT open to the public
# internet. For production, use VNet-integrated private access instead.

echo "==> Allow-list the pgvector extension"
az postgres flexible-server parameter set \
  --resource-group "$RG" --server-name "$PG_SERVER" \
  --name azure.extensions --value VECTOR -o none

PG_HOST="$PG_SERVER.postgres.database.azure.com"
DATABASE_URL="postgresql+psycopg://$PG_ADMIN_USER:$PG_ADMIN_PASSWORD@$PG_HOST:5432/$PG_DB?sslmode=require"

echo "==> Apply schema.sql (throwaway psql container — no local psql needed)"
docker run --rm \
  -e PGPASSWORD="$PG_ADMIN_PASSWORD" \
  -v "$(pwd)/backend/app/schema.sql:/schema.sql:ro" \
  postgres:16-alpine \
  psql "host=$PG_HOST port=5432 dbname=$PG_DB user=$PG_ADMIN_USER sslmode=require" -f /schema.sql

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
  --target-port 8001 \
  --ingress external \
  --min-replicas 0 --max-replicas 2 \
  --cpu 0.5 --memory 1.0Gi \
  --secrets \
      "database-url=$DATABASE_URL" \
      "openai-api-key=$OPENAI_API_KEY" \
      "azure-openai-api-key=$AZURE_OPENAI_API_KEY" \
  --env-vars \
      "DATABASE_URL=secretref:database-url" \
      "OPENAI_API_KEY=secretref:openai-api-key" \
      "AZURE_OPENAI_ENDPOINT=$AZURE_OPENAI_ENDPOINT" \
      "AZURE_OPENAI_API_KEY=secretref:azure-openai-api-key" \
      "EMBEDDING_PROVIDER=$EMBEDDING_PROVIDER" \
      "EMBEDDING_MODEL=$EMBEDDING_MODEL" \
      "EMBEDDING_DIM=$EMBEDDING_DIM" \
      "FOUNDRY_PROJECT_ENDPOINT=$FOUNDRY_PROJECT_ENDPOINT" \
      "FOUNDRY_AGENT_NAME=$FOUNDRY_AGENT_NAME" \
      "FOUNDRY_CLIENT_ID=$IDENTITY_CLIENT_ID" \
      "CORS_ORIGINS=$CORS_ORIGINS" \
  -o none

FQDN=$(az containerapp show -g "$RG" -n "$APP_NAME" --query properties.configuration.ingress.fqdn -o tsv)
echo ""
echo "=============================================================="
echo " Deployed:  https://$FQDN"
echo ""
echo " !! Manual step this script CANNOT do for you:"
echo "    Grant the managed identity access to your Foundry project so it"
echo "    can actually call agent01. In ai.azure.com -> your project ->"
echo "    Access control (IAM) -> Add role assignment, grant this identity"
echo "    a role that can invoke agents. 'Foundry User' (formerly 'Azure AI User') is the usual"
echo "    least-privilege fit, but the exact RBAC role names/scopes differ"
echo "    between hub-based and the newer unified Foundry project types —"
echo "    verify against your project's actual IAM options rather than"
echo "    trusting this comment blindly."
echo "      identity name:   $IDENTITY_NAME"
echo "      principal id:    $IDENTITY_PRINCIPAL_ID"
echo ""
echo " Next steps:"
echo "  * Point the dashboard frontend's VITE_KNOWLEDGE_BASE_API_URL at:"
echo "      https://$FQDN"
echo "  * Once you know the dashboard's deployed URL, add it to CORS_ORIGINS"
echo "    above and re-run, or:"
echo "      az containerapp update -g $RG -n $APP_NAME --set-env-vars CORS_ORIGINS=<url>"
echo "  * Redeploy after code changes:"
echo "      az acr build --registry $ACR_NAME --image $APP_NAME:latest ./backend"
echo "      az containerapp update -g $RG -n $APP_NAME --image $ACR_SERVER/$APP_NAME:latest"
echo "  * This API has no auth of its own yet — CORS only blocks *browser*"
echo "    callers, not curl/scripts. Add Container Apps Easy Auth or an API"
echo "    key check before putting anything sensitive behind it."
echo "=============================================================="
