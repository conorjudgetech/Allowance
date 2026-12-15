output "api_url" {
  value = local.api_url
}

output "web_url" {
  value = "https://${local.web_host}"
}

output "key_vault_name" {
  value = azurerm_key_vault.kv.name
}
