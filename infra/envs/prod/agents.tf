resource "azurerm_resource_group" "agents" {
  name     = "rg-allowance-agents"
  location = var.location
  tags     = local.tags
}

resource "azurerm_role_assignment" "runtime_agents" {
  principal_id         = local.runtime.principal_id
  principal_type       = "ServicePrincipal"
  role_definition_name = "Contributor"
  scope                = azurerm_resource_group.agents.id
}

resource "azurerm_resource_group_policy_assignment" "agents" {
  name                 = "agents-allowed-types"
  display_name         = "Agents may create only App Service plans and Azure SQL"
  resource_group_id    = azurerm_resource_group.agents.id
  policy_definition_id = "/providers/Microsoft.Authorization/policyDefinitions/a08ec900-254a-4555-9bf5-e42af04b5c5c"
  parameters = jsonencode({
    listOfResourceTypesAllowed = {
      value = ["Microsoft.Web/serverfarms", "Microsoft.Sql/servers", "Microsoft.Sql/servers/databases"]
    }
  })
}

resource "azurerm_mssql_server" "agents" {
  name                          = "sql-allowance-agents-${local.suffix}"
  resource_group_name           = azurerm_resource_group.agents.name
  location                      = var.agent_location
  version                       = "12.0"
  minimum_tls_version           = "1.2"
  public_network_access_enabled = true
  tags                          = local.tags

  azuread_administrator {
    login_username              = local.runtime.name
    object_id                   = local.runtime.principal_id
    azuread_authentication_only = true
  }
}

resource "azurerm_mssql_firewall_rule" "azure" {
  name             = "allow-azure-services"
  server_id        = azurerm_mssql_server.agents.id
  start_ip_address = "0.0.0.0"
  end_ip_address   = "0.0.0.0"
}
