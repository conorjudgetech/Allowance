resource "azurerm_static_web_app" "web" {
  name                = "swa-allowance"
  resource_group_name = azurerm_resource_group.prod.name
  location            = var.web_location
  sku_tier            = "Free"
  sku_size            = "Free"
  tags                = local.tags

  lifecycle {
    ignore_changes = [repository_url, repository_branch]
  }
}

resource "azurerm_container_app_custom_domain" "api" {
  count            = var.custom_domain_enabled ? 1 : 0
  name             = "api.${var.domain}"
  container_app_id = azurerm_container_app.api.id

  lifecycle {
    ignore_changes = [certificate_binding_type, container_app_environment_certificate_id]
  }
}

resource "azurerm_static_web_app_custom_domain" "web" {
  count             = var.custom_domain_enabled ? 1 : 0
  static_web_app_id = azurerm_static_web_app.web.id
  domain_name       = "app.${var.domain}"
  validation_type   = "cname-delegation"
}
