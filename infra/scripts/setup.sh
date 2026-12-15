#!/usr/bin/env bash
set -euo pipefail

REPO="${REPO:-conorjudgetech/Allowance}"
INFRA="$(cd "$(dirname "$0")/.." && pwd)"

say()  { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
ok()   { printf '    ok: %s\n' "$*"; }
die()  { printf '\n\033[31mSTOPPED: %s\033[0m\n' "$*" >&2; exit 1; }
ask()  { local a; read -r -p "    $1 " a; printf '%s' "$a"; }
setvar() { gh variable set "$1" --repo "$REPO" --body "$2" >/dev/null && ok "GitHub variable $1"; }
getvar() { gh variable get "$1" --repo "$REPO" 2>/dev/null || true; }

run_workflow() {
  local wf="$1" before id
  before=$(gh run list --repo "$REPO" --workflow "$wf" --event workflow_dispatch --limit 1 --json databaseId --jq '.[0].databaseId // 0')
  gh workflow run "$wf" --repo "$REPO" --ref main
  for _ in $(seq 30); do
    sleep 4
    id=$(gh run list --repo "$REPO" --workflow "$wf" --event workflow_dispatch --limit 1 --json databaseId --jq '.[0].databaseId // 0')
    [ "$id" != "$before" ] && break
  done
  [ "$id" != "$before" ] || die "the $wf run did not start. Check https://github.com/$REPO/actions"
  echo "    https://github.com/$REPO/actions/runs/$id"
  gh run watch "$id" --repo "$REPO" --exit-status --interval 15 >/dev/null
}

say "1/8 Checking the tools"
for t in terraform az gh jq curl; do command -v "$t" >/dev/null || die "$t is missing: brew install hashicorp/tap/terraform azure-cli gh jq"; done
terraform version | head -1 | grep -qE 'v1\.(1[4-9]|[2-9][0-9])' || die "Terraform 1.14 or later is needed: brew upgrade hashicorp/tap/terraform"
ok "terraform, az, gh, jq, curl"

say "2/8 Checking the GitHub sign-in and the repository"
gh auth status >/dev/null 2>&1 || die "not signed in to GitHub: gh auth login --web"
REPO_ID=$(gh api "repos/$REPO" --jq .id 2>/dev/null) || die "cannot see $REPO. Create it first, or set REPO=owner/name"
REPO=$(gh api "repos/$REPO" --jq .full_name)
OWNER_ID=$(gh api "repos/$REPO" --jq .owner.id)
ok "$REPO (repository id $REPO_ID, owner id $OWNER_ID)"
CREATED=$(gh api "repos/$REPO" --jq .created_at)
if [[ "$CREATED" < "2026-07-15" ]]; then
  echo "    The repository was created on ${CREATED%%T*}, before 15 Jul 2026: Azure will trust repo:$REPO (no IDs)."
  echo "    If you opted it in to immutable OIDC subject claims, stop now (Ctrl-C) and ask for help."
  REPO_ID=""; OWNER_ID=""
fi
gh api "repos/$REPO/contents/.github/workflows/infra.yml" --silent 2>/dev/null \
  || die "the workflows are not on main yet: push the repository (with .github/workflows/) to main, then re-run"

say "3/8 Checking the Azure sign-in"
az account show >/dev/null 2>&1 || die "not signed in to Azure: az login --use-device-code (in a private browser window)"
az account show --query "{subscription:name, id:id, signedInAs:user.name}" -o table
[ "$(ask 'Is this the Visual Studio subscription to use? [y/N]')" = y ] \
  || die "choose it with: az account set --subscription \"<name or id>\", then re-run"
SUB=$(az account show --query id -o tsv)
ME=$(az ad signed-in-user show --query id -o tsv 2>/dev/null || true)
ROLES=""
[ -n "$ME" ] && ROLES=$(az role assignment list --assignee-object-id "$ME" --scope "/subscriptions/$SUB" \
  --include-inherited --fill-principal-name false --query "[].roleDefinitionName" -o tsv 2>/dev/null || true)
if grep -qxE 'Owner|User Access Administrator' <<<"$ROLES"; then
  ok "you are Owner (or User Access Administrator) of this subscription"
else
  echo "    Could not confirm that you are Owner of this subscription. Bootstrap creates role"
  echo "    assignments and stops with AuthorizationFailed without it."
  [ "$(ask 'Continue anyway? [y/N]')" = y ] || die "check Access control (IAM) on the subscription in the Azure portal, then re-run"
fi

say "4/8 Bootstrap: providers, state storage, registry, identities (about 5 minutes)"
cat > "$INFRA/bootstrap/terraform.tfvars" <<EOF
subscription_id = "$SUB"
github_owner    = "${REPO%/*}"
github_repo     = "${REPO#*/}"
github_owner_id = "$OWNER_ID"
github_repo_id  = "$REPO_ID"
EOF
terraform -chdir="$INFRA/bootstrap" init -input=false >/dev/null
echo "    Terraform shows its plan next. Read it, then type yes."
terraform -chdir="$INFRA/bootstrap" apply

say "5/8 Setting the GitHub repository variables"
while IFS=$'\t' read -r k v; do setvar "$k" "$v"; done \
  < <(terraform -chdir="$INFRA/bootstrap" output -json github_variables | jq -r 'to_entries[] | [.key, .value] | @tsv')
ACR=$(getvar ACR_NAME)
EMAIL=$(getvar ALERT_EMAIL); [ -n "$EMAIL" ] || EMAIL=$(ask "E-mail address for the budget alerts (EUR 130 a month: 50%, 75% and 90% spent, 100% forecast):")
[ -n "$EMAIL" ] && setvar ALERT_EMAIL "$EMAIL"
DOMAIN=$(getvar DOMAIN); [ -n "$DOMAIN" ] || DOMAIN=$(ask "Your domain, e.g. allowance-example.com (Enter to skip for now):")
[ -n "$DOMAIN" ] && setvar DOMAIN "$DOMAIN"

say "6/8 Building the first API image into the registry"
if az acr repository show-tags -n "$ACR" --repository allowance-api -o tsv 2>/dev/null | grep -qx main; then
  ok "allowance-api:main is already in $ACR"
else
  run_workflow api-deploy.yml || die "the image build failed: open the run above (does api/Dockerfile build?), fix, re-run"
  ok "allowance-api:main pushed to $ACR"
fi

say "7/8 Building production (about 15 minutes; PostgreSQL is the slow part)"
run_workflow infra.yml || die "the apply failed: open the run above. Re-running this script is safe."
export ARM_SUBSCRIPTION_ID="$SUB"
terraform -chdir="$INFRA/envs/prod" init -input=false -reconfigure \
  -backend-config="storage_account_name=$(getvar TF_STATE_ACCOUNT)" \
  -backend-config=resource_group_name=rg-allowance-bootstrap >/dev/null
out() { terraform -chdir="$INFRA/envs/prod" output -raw "$1"; }
setvar API_URL "$(out api_url)"
setvar WEB_URL "$(out web_url)"
setvar PROD_READY true

say "8/8 First deploys of the API (migrations, blue-green) and the web app"
run_workflow api-deploy.yml && ok "API deployed" || echo "    The API deploy failed: open the run above. Merges to main retry it."
run_workflow web-deploy.yml && ok "web deployed" || echo "    The web deploy failed: open the run above. Merges to main retry it."

say "Done"
cat <<EOF
    API:        $(out api_url)
    Web app:    $(out web_url)
    Key Vault:  $(out key_vault_name)

    Set the API's web push key when you have it (it starts as "unset"):
      az keyvault secret set --vault-name $(out key_vault_name) -n vapid-private-key --value '<key>'
    Agents' resources are created in the resource group rg-allowance-agents.

EOF
if [ -n "$DOMAIN" ] && [ "$(getvar CUSTOM_DOMAIN_ENABLED)" != true ]; then
  echo "    For the custom domain, add these records in Cloudflare -> DNS, each 'DNS only' (grey cloud):"
  terraform -chdir="$INFRA/envs/prod" output -json dns_records | jq -r '.[] | "      \(.type)\t\(.name)\t\(.value)"'
  echo "    Then: gh variable set CUSTOM_DOMAIN_ENABLED --repo $REPO --body true, and re-run this script."
fi
