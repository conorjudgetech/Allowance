locals {
  tags            = { project = "allowance", managed-by = "terraform" }
  bootstrap       = "rg-allowance-bootstrap"
  image           = "${data.azurerm_container_registry.acr.login_server}/allowance-api:main"
  api_fqdn        = "api.${azurerm_container_app_environment.env.default_domain}"
  api_url         = var.custom_domain_enabled ? "https://api.${var.domain}" : "https://${local.api_fqdn}"
  web_host        = var.custom_domain_enabled ? "app.${var.domain}" : azurerm_static_web_app.web.default_host_name
  db_url          = "postgresql+psycopg://%s:%s@${azurerm_postgresql_flexible_server.db.fqdn}:5432/${azurerm_postgresql_flexible_server_database.cloud.name}?sslmode=require"
  suffix          = random_string.suffix.result
  kv_secret_names = ["vapid-private-key"]
}

data "azurerm_client_config" "current" {}

data "azurerm_container_registry" "acr" {
  name                = var.acr_name
  resource_group_name = local.bootstrap
}

data "azurerm_user_assigned_identity" "id" {
  for_each            = { runtime = "id-allowance-api-runtime", api = "id-allowance-gh-api", web = "id-allowance-gh-web" }
  name                = each.value
  resource_group_name = local.bootstrap
}

resource "azurerm_resource_group" "prod" {
  name     = "rg-allowance-prod"
  location = var.location
  tags     = local.tags
}

resource "random_string" "suffix" {
  length  = 6
  special = false
  upper   = false
}

resource "azurerm_log_analytics_workspace" "logs" {
  name                = "log-allowance"
  resource_group_name = azurerm_resource_group.prod.name
  location            = var.location
  sku                 = "PerGB2018"
  retention_in_days   = 30
  daily_quota_gb      = 0.1
  tags                = local.tags
}

resource "azurerm_key_vault" "kv" {
  name                       = "kv-allowance-${local.suffix}"
  resource_group_name        = azurerm_resource_group.prod.name
  location                   = var.location
  tenant_id                  = data.azurerm_client_config.current.tenant_id
  sku_name                   = "standard"
  rbac_authorization_enabled = true
  purge_protection_enabled   = false
  soft_delete_retention_days = 7
  tags                       = local.tags
}

resource "azurerm_key_vault_secret" "placeholder" {
  for_each     = toset(local.kv_secret_names)
  name         = each.key
  value        = "unset"
  key_vault_id = azurerm_key_vault.kv.id
  lifecycle {
    ignore_changes = [value]
  }
}
