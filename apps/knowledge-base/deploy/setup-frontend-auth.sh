#!/usr/bin/env bash
# Sets up Entra ID so the dashboard frontend (a browser SPA) can acquire a
# token for THIS KnowledgeBase API and call it once enable-auth.sh has been
# applied. Two app registrations are involved:
#
#   * The API app  — already created by enable-auth.sh ("$APP_NAME-auth").
#     This script "exposes an API" on it: an Application ID URI + a
#     delegated scope (access_as_user) that Easy Auth validates tokens
#     against.
#   * A new SPA app — what the dashboard's MSAL code (frontend/src/lib/
#     msalAuth.js) actually signs the user in against and requests the
#     access_as_user scope from.
#
# Prerequisites:
#   * bash deploy/enable-auth.sh already run (the API app registration must
#     exist)
#   * jq installed (brew install jq) — used to safely merge into the API
#     app's existing oauth2PermissionScopes instead of overwriting them
#   * You need rights in your Entra ID tenant to create app registrations
#     and (ideally) grant admin consent — Application Administrator or
#     Global Administrator. If admin consent fails, this script tells you
#     the manual portal fallback rather than failing silently.
#
# This script does NOT touch frontend/.env for you — it prints the three
# values (VITE_MSAL_CLIENT_ID / VITE_MSAL_TENANT_ID /
# VITE_KNOWLEDGE_BASE_API_SCOPE) to paste into
# foundry-usage-dashboard/frontend/.env yourself.
set -euo pipefail
cd "$(dirname "$0")/.."

RG="rg-knowledge-base"
APP_NAME="knowledge-base-api"

# Redirect URIs the dashboard SPA is allowed to send the browser back to
# after sign-in. Add your deployed dashboard URL once you have one.
SPA_REDIRECT_URIS=("http://localhost:5173")
# SPA_REDIRECT_URIS+=("https://<your-deployed-dashboard-fqdn>")

if ! command -v jq >/dev/null 2>&1; then
  echo "!! This script needs jq (brew install jq) to safely edit the API app's scope list."
  exit 1
fi

echo "==> Finding the API app registration created by enable-auth.sh"
API_OBJECT_ID=$(az ad app list --display-name "$APP_NAME-auth" --query "[0].id" -o tsv)
API_APP_ID=$(az ad app list --display-name "$APP_NAME-auth" --query "[0].appId" -o tsv)
if [[ -z "$API_OBJECT_ID" || "$API_OBJECT_ID" == "null" ]]; then
  echo "!! No app registration named '$APP_NAME-auth' found. Run deploy/enable-auth.sh first."
  exit 1
fi
echo "    API app: appId=$API_APP_ID objectId=$API_OBJECT_ID"

echo "==> Setting the API's Application ID URI (idempotent)"
az ad app update --id "$API_OBJECT_ID" --identifier-uris "api://$API_APP_ID" -o none

echo "==> Exposing an 'access_as_user' delegated scope (merged, not overwritten)"
EXISTING_SCOPES=$(az ad app show --id "$API_OBJECT_ID" --query "api.oauth2PermissionScopes" -o json)
if echo "$EXISTING_SCOPES" | jq -e '.[] | select(.value == "access_as_user")' >/dev/null 2>&1; then
  echo "    already exists, skipping"
else
  SCOPE_ID=$(uuidgen | tr 'A-Z' 'a-z')
  NEW_SCOPE=$(jq -n --arg id "$SCOPE_ID" '{
    id: $id,
    adminConsentDescription: "Allow the app to call the KnowledgeBase API as the signed-in user",
    adminConsentDisplayName: "Access KnowledgeBase API",
    isEnabled: true,
    type: "User",
    userConsentDescription: "Allow the app to call the KnowledgeBase API on your behalf",
    userConsentDisplayName: "Access KnowledgeBase API",
    value: "access_as_user"
  }')
  MERGED_SCOPES=$(echo "$EXISTING_SCOPES" | jq --argjson s "$NEW_SCOPE" '(. // []) + [$s]')
  az rest --method PATCH \
    --uri "https://graph.microsoft.com/v1.0/applications/$API_OBJECT_ID" \
    --headers "Content-Type=application/json" \
    --body "$(jq -n --argjson scopes "$MERGED_SCOPES" '{api: {oauth2PermissionScopes: $scopes}}')"
fi

API_SCOPE="api://$API_APP_ID/access_as_user"

echo "==> Creating the SPA app registration for the dashboard frontend"
REDIRECT_ARGS=()
for uri in "${SPA_REDIRECT_URIS[@]}"; do REDIRECT_ARGS+=("$uri"); done
SPA_APP_ID=$(az ad app create \
  --display-name "$APP_NAME-frontend" \
  --spa-redirect-uris "${REDIRECT_ARGS[@]}" \
  --query appId -o tsv)
echo "    SPA app: appId=$SPA_APP_ID"

echo "==> Granting the SPA app delegated access to the API scope"
az ad app permission add --id "$SPA_APP_ID" --api "$API_APP_ID" --api-permissions "$(
  az ad app show --id "$API_OBJECT_ID" --query "api.oauth2PermissionScopes[?value=='access_as_user'].id | [0]" -o tsv
)=Scope" -o none

echo "==> Attempting admin consent (needs Application/Global Administrator)"
if ! az ad app permission admin-consent --id "$SPA_APP_ID" 2>/dev/null; then
  echo "    !! Admin consent failed automatically — likely a permissions issue,"
  echo "       not a script bug. Grant it manually: Azure Portal -> App"
  echo "       registrations -> '$APP_NAME-frontend' -> API permissions ->"
  echo "       'Grant admin consent'. Users can also individually consent on"
  echo "       first sign-in if your tenant allows user consent."
fi

TENANT_ID=$(az account show --query tenantId -o tsv)
echo ""
echo "=============================================================="
echo " Paste into foundry-usage-dashboard/frontend/.env:"
echo ""
echo "   VITE_MSAL_CLIENT_ID=$SPA_APP_ID"
echo "   VITE_MSAL_TENANT_ID=$TENANT_ID"
echo "   VITE_KNOWLEDGE_BASE_API_SCOPE=$API_SCOPE"
echo ""
echo " Then rebuild/redeploy the dashboard frontend. Add its real deployed"
echo " URL to SPA_REDIRECT_URIS at the top of this script and re-run (safe —"
echo " app/scope creation steps are idempotent) once you know it, or add it"
echo " directly: Azure Portal -> App registrations -> '$APP_NAME-frontend' ->"
echo " Authentication -> Single-page application -> Add URI."
echo "=============================================================="
