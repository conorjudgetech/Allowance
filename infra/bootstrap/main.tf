locals {
  resource_providers = [
    "Microsoft.App", "Microsoft.DBforPostgreSQL", "Microsoft.Web", "Microsoft.Storage",
    "Microsoft.KeyVault", "Microsoft.OperationalInsights", "Microsoft.Sql",
    "Microsoft.ManagedIdentity", "Microsoft.Consumption", "Microsoft.ContainerRegistry",
  ]
  tags      = { project = "allowance", managed-by = "terraform-bootstrap" }
  sub_scope = "/subscriptions/${var.subscription_id}"

  gh_owner = var.github_owner_id == "" ? var.github_owner : "${var.github_owner}@${var.github_owner_id}"
  gh_repo  = var.github_repo_id == "" ? var.github_repo : "${var.github_repo}@${var.github_repo_id}"
  repo     = "repo:${local.gh_owner}/${local.gh_repo}"
  federated = {
    infra-main = ["infra", "ref:refs/heads/main"]
    infra-pr   = ["infra", "pull_request"]
    api-main   = ["api", "ref:refs/heads/main"]
    web-main   = ["web", "ref:refs/heads/main"]
  }

  delegable_roles = join(", ", [
    "b24988ac-6180-42a0-ab88-20f7382dd24c",
    "acdd72a7-3385-48ef-bd42-f606fba81ae7",
  ])
  gh      = { for k, v in azurerm_user_assigned_identity.id : k => v.principal_id }
  me      = data.azurerm_client_config.me.object_id
  state   = azurerm_storage_account.state.id
  acr     = azurerm_container_registry.acr.id
  service = "ServicePrincipal"
  roles = {
    infra-contributor = [local.gh.infra, local.service, "Contributor", local.sub_scope]
    infra-policy      = [local.gh.infra, local.service, "Resource Policy Contributor", local.sub_scope]
    infra-kv          = [local.gh.infra, local.service, "Key Vault Secrets Officer", local.sub_scope]
    infra-state       = [local.gh.infra, local.service, "Storage Blob Data Contributor", local.state]
    me-kv             = [local.me, "User", "Key Vault Secrets Officer", local.sub_scope]
    me-state          = [local.me, "User", "Storage Blob Data Contributor", local.state]
    api-push          = [local.gh.api, local.service, "AcrPush", local.acr]
    runtime-pull      = [local.gh.runtime, local.service, "AcrPull", local.acr]
    runtime-kv        = [local.gh.runtime, local.service, "Key Vault Secrets User", local.sub_scope]
  }
}

data "azurerm_client_config" "me" {}

resource "azurerm_resource_group" "bootstrap" {
  name     = "rg-allowance-bootstrap"
  location = var.location
  tags     = local.tags
}

resource "random_string" "suffix" {
  length  = 6
  special = false
  upper   = false
}

# See also: https://learn.microsoft.com/en-us/azure/developer/terraform/store-state-in-azure-storage
resource "azurerm_storage_account" "state" {
  name                            = "stallowtf${random_string.suffix.result}"
  resource_group_name             = azurerm_resource_group.bootstrap.name
  location                        = var.location
  account_tier                    = "Standard"
  account_replication_type        = "LRS"
  min_tls_version                 = "TLS1_2"
  shared_access_key_enabled       = false
  default_to_oauth_authentication = true
  allow_nested_items_to_be_public = false
  tags                            = local.tags

  blob_properties {
    versioning_enabled = true
    delete_retention_policy { days = 7 }
    container_delete_retention_policy { days = 7 }
  }
}

resource "azurerm_storage_container" "state" {
  name               = "tfstate"
  storage_account_id = azurerm_storage_account.state.id
}

resource "azurerm_container_registry" "acr" {
  name                = "acrallowance${random_string.suffix.result}"
  resource_group_name = azurerm_resource_group.bootstrap.name
  location            = var.location
  sku                 = "Basic"
  admin_enabled       = false
  tags                = local.tags
}

resource "azurerm_user_assigned_identity" "id" {
  for_each            = toset(["infra", "api", "web", "runtime"])
  name                = each.key == "runtime" ? "id-allowance-api-runtime" : "id-allowance-gh-${each.key}"
  resource_group_name = azurerm_resource_group.bootstrap.name
  location            = var.location
  tags                = local.tags
}

# See also: https://learn.microsoft.com/en-us/entra/workload-id/workload-identity-federation-create-trust-user-assigned-managed-identity
resource "azurerm_federated_identity_credential" "gh" {
  for_each                  = local.federated
  name                      = "github-${each.key}"
  user_assigned_identity_id = azurerm_user_assigned_identity.id[each.value[0]].id
  audience                  = ["api://AzureADTokenExchange"]
  issuer                    = "https://token.actions.githubusercontent.com"
  subject                   = "${local.repo}:${each.value[1]}"
}

resource "azurerm_role_assignment" "role" {
  for_each             = local.roles
  principal_id         = each.value[0]
  principal_type       = each.value[1]
  role_definition_name = each.value[2]
  scope                = each.value[3]
}

resource "azurerm_role_assignment" "infra_rbac_admin" {
  scope                = local.sub_scope
  role_definition_name = "Role Based Access Control Administrator"
  principal_id         = local.gh.infra
  principal_type       = local.service
  condition_version    = "2.0"
  condition            = <<-EOT
    ((!(ActionMatches{'Microsoft.Authorization/roleAssignments/write'})) OR (@Request[Microsoft.Authorization/roleAssignments:RoleDefinitionId] ForAnyOfAnyValues:GuidEquals {${local.delegable_roles}}))
    AND
    ((!(ActionMatches{'Microsoft.Authorization/roleAssignments/delete'})) OR (@Resource[Microsoft.Authorization/roleAssignments:RoleDefinitionId] ForAnyOfAnyValues:GuidEquals {${local.delegable_roles}}))
  EOT
}
