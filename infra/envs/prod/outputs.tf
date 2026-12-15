output "api_url" {
  value = local.api_url
}

output "web_url" {
  value = "https://${local.web_host}"
}

output "key_vault_name" {
  value = azurerm_key_vault.kv.name
}

output "dns_records" {
  value = var.domain == "" ? [] : [
    { type = "CNAME", name = "api", value = local.api_fqdn },
    { type = "TXT", name = "asuid.api", value = azurerm_container_app.api.custom_domain_verification_id },
    { type = "CNAME", name = "app", value = azurerm_static_web_app.web.default_host_name },
    { type = "CAA", name = "@", value = "0 issue \"digicert.com\" (only needed if the domain already has CAA records)" },
  ]
  sensitive = true
}
