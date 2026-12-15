resource "azurerm_container_app_environment" "env" {
  name                       = "cae-allowance"
  resource_group_name        = azurerm_resource_group.prod.name
  location                   = var.location
  logs_destination           = "log-analytics"
  log_analytics_workspace_id = azurerm_log_analytics_workspace.logs.id
  tags                       = local.tags

  workload_profile {
    name                  = "Consumption"
    workload_profile_type = "Consumption"
  }
}

locals {
  runtime = data.azurerm_user_assigned_identity.id["runtime"]
  kv_refs = { for n in local.kv_secret_names : n => azurerm_key_vault_secret.placeholder[n].versionless_id }
  db_urls = {
    app   = format(local.db_url, "allowance_app", random_password.db["app"].result)
    owner = format(local.db_url, "allowanceowner", random_password.db["owner"].result)
  }
  db_pool_size     = 3
  db_max_overflow  = 2
  api_max_replicas = 10
  plain_env = { for k, v in {
    DB_POOL_SIZE          = tostring(local.db_pool_size)
    DB_MAX_OVERFLOW       = tostring(local.db_max_overflow)
    WEB_ORIGIN            = "https://${local.web_host}"
    RP_ID                 = var.custom_domain_enabled ? var.domain : local.web_host
    PUBLIC_API_URL        = local.api_url
    PROVISIONER           = "azure"
    AZURE_CLIENT_ID       = local.runtime.client_id
    AZURE_SUBSCRIPTION_ID = data.azurerm_client_config.current.subscription_id
    AGENT_RESOURCE_GROUP  = azurerm_resource_group.agents.name
    AGENT_REGION          = var.agent_location
    SQL_SERVER_NAME       = azurerm_mssql_server.agents.name
    CREDIT_CENTS          = tostring(var.credit_cents)
  } : k => { value = v, secret = null } if v != "" }
  secret_env = { for n in keys(local.kv_refs) : upper(replace(n, "-", "_")) => { value = null, secret = n } }
  jobs = {
    migrate = { command = ["alembic", "upgrade", "head"], db = "owner" }
  }
}

# See also: https://learn.microsoft.com/en-us/azure/container-apps/manage-secrets#reference-secret-from-key-vault
resource "azurerm_container_app" "api" {
  name                         = "api"
  resource_group_name          = azurerm_resource_group.prod.name
  container_app_environment_id = azurerm_container_app_environment.env.id
  revision_mode                = "Multiple"
  max_inactive_revisions       = 10
  workload_profile_name        = "Consumption"
  tags                         = local.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [local.runtime.id]
  }

  registry {
    server   = data.azurerm_container_registry.acr.login_server
    identity = local.runtime.id
  }

  dynamic "secret" {
    for_each = local.kv_refs
    content {
      name                = secret.key
      key_vault_secret_id = secret.value
      identity            = local.runtime.id
    }
  }
  secret {
    name  = "database-url"
    value = local.db_urls.app
  }

  ingress {
    external_enabled = true
    target_port      = var.api_port
    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  template {
    min_replicas = var.api_min_replicas
    max_replicas = local.api_max_replicas

    http_scale_rule {
      name                = "http-20"
      concurrent_requests = "20"
    }

    container {
      name   = "api"
      image  = local.image
      cpu    = 0.25
      memory = "0.5Gi"

      dynamic "env" {
        for_each = merge(local.plain_env, local.secret_env, { DATABASE_URL = { value = null, secret = "database-url" } })
        content {
          name        = env.key
          value       = env.value.value
          secret_name = env.value.secret
        }
      }

      startup_probe {
        transport = "HTTP"
        path      = "/healthz"
        port      = var.api_port
      }
      liveness_probe {
        transport = "HTTP"
        path      = "/healthz"
        port      = var.api_port
      }
      readiness_probe {
        transport = "HTTP"
        path      = "/healthz"
        port      = var.api_port
      }
    }
  }

  lifecycle {
    ignore_changes = [template[0].container[0].image, template[0].revision_suffix, ingress[0].traffic_weight]
  }
}

# See also: https://learn.microsoft.com/en-us/azure/container-apps/jobs#manual-jobs
resource "azurerm_container_app_job" "job" {
  for_each                     = local.jobs
  name                         = each.key
  resource_group_name          = azurerm_resource_group.prod.name
  location                     = var.location
  container_app_environment_id = azurerm_container_app_environment.env.id
  replica_timeout_in_seconds   = 1800
  replica_retry_limit          = 0
  workload_profile_name        = "Consumption"
  tags                         = local.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [local.runtime.id]
  }

  registry {
    server   = data.azurerm_container_registry.acr.login_server
    identity = local.runtime.id
  }

  manual_trigger_config {
    parallelism              = 1
    replica_completion_count = 1
  }

  dynamic "secret" {
    for_each = local.kv_refs
    content {
      name                = secret.key
      key_vault_secret_id = secret.value
      identity            = local.runtime.id
    }
  }
  secret {
    name  = "database-url"
    value = local.db_urls[each.value.db]
  }
  secret {
    name  = "app-db-password"
    value = random_password.db["app"].result
  }

  template {
    container {
      name    = each.key
      image   = local.image
      cpu     = 0.25
      memory  = "0.5Gi"
      command = each.value.command

      dynamic "env" {
        for_each = merge(local.plain_env, local.secret_env, {
          DATABASE_URL    = { value = null, secret = "database-url" }
          APP_DB_PASSWORD = { value = null, secret = "app-db-password" }
        })
        content {
          name        = env.key
          value       = env.value.value
          secret_name = env.value.secret
        }
      }
    }
  }

  lifecycle {
    ignore_changes = [template[0].container[0].image]
  }
}
