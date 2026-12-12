#!/usr/bin/env bash
# Optional: protect the dashboard with Microsoft Entra ID sign-in
# (Container Apps built-in authentication, a.k.a. Easy Auth).
set -euo pipefail

RG="rg-foundry-dashboard"
APP_NAME="foundry-usage-dashboard"

FQDN=$(az containerapp show -g "$RG" -n "$APP_NAME" --query properties.configuration.ingress.fqdn -o tsv)
TENANT_ID=$(az account show --query tenantId -o tsv)

echo "==> App registration"
APP_ID=$(az ad app create \
  --display-name "$APP_NAME-auth" \
  --web-redirect-uris "https://$FQDN/.auth/login/aad/callback" \
  --query appId -o tsv)
SECRET=$(az ad app credential reset --id "$APP_ID" --query password -o tsv)

echo "==> Enable Entra ID auth on the container app"
az containerapp auth microsoft update \
  --resource-group "$RG" --name "$APP_NAME" \
  --client-id "$APP_ID" \
  --client-secret "$SECRET" \
  --tenant-id "$TENANT_ID" -o none

az containerapp auth update \
  --resource-group "$RG" --name "$APP_NAME" \
  --action RedirectToLoginPage \
  --redirect-provider azureactivedirectory -o none

echo "Done — visiting https://$FQDN now requires an Entra ID sign-in."
