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
