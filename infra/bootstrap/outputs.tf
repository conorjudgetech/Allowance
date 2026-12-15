output "github_variables" {
  value = {
    AZURE_TENANT_ID       = data.azurerm_client_config.me.tenant_id
    AZURE_SUBSCRIPTION_ID = var.subscription_id
    AZURE_CLIENT_ID_INFRA = azurerm_user_assigned_identity.id["infra"].client_id
    AZURE_CLIENT_ID_API   = azurerm_user_assigned_identity.id["api"].client_id
    AZURE_CLIENT_ID_WEB   = azurerm_user_assigned_identity.id["web"].client_id
    TF_STATE_ACCOUNT      = azurerm_storage_account.state.name
    ACR_NAME              = azurerm_container_registry.acr.name
  }
}
