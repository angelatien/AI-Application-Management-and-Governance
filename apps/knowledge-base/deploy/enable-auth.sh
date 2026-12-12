#!/usr/bin/env bash
# Optional: protect the KnowledgeBase API with Microsoft Entra ID
# (Container Apps built-in authentication, a.k.a. Easy Auth).
#
# Unlike foundry-usage-dashboard's enable-auth.sh, this uses
# `--action Return401` instead of RedirectToLoginPage:
#   * RedirectToLoginPage sends browsers to an interactive AAD sign-in page.
#     That's right for a human opening the dashboard in a tab. It's wrong
#     here — this is a JSON API called by `fetch()` from the dashboard's own
#     JS (see frontend/src/lib/knowledgeApi.js), and a redirect to an HTML
#     login page is not something a fetch() call can follow through; the
#     call just fails.
#   * Return401 instead replies 401 to anonymous requests and lets through
#     only requests carrying a valid Entra ID bearer token — the correct
#     shape for an API, but it means the dashboard's current unauthenticated
#     fetch() calls to /api/knowledge/* WILL start failing the moment you
#     run this script. knowledgeApi.js already fails soft (catches errors,
#     returns []), so the UI won't crash — the source badge just silently
#     stops appearing until the frontend is updated to attach a token (or
#     you switch to some other scheme, e.g. an API key). That frontend work
#     is NOT done by this script — decide when you're ready before running it.
set -euo pipefail
cd "$(dirname "$0")/.."

RG="rg-knowledge-base"
APP_NAME="knowledge-base-api"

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
  --action Return401 \
  --redirect-provider azureactivedirectory -o none

echo "Done — https://$FQDN now returns 401 to any request without a valid"
echo "Entra ID bearer token for app $APP_ID (tenant $TENANT_ID)."
echo ""
echo "Reminder: the dashboard frontend does not send one yet. Until"
echo "knowledgeApi.js is updated to acquire and attach a token (or you swap"
echo "in a different scheme), the knowledge-base source badge in the"
echo "dashboard's Conversations section will just stop showing up."
