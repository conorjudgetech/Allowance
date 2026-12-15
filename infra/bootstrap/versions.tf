terraform {
  required_version = ">= 1.14"
  required_providers {
    azurerm = { source = "hashicorp/azurerm", version = "5.16.0" }
    random  = { source = "hashicorp/random", version = "3.9.1" }
  }
}

provider "azurerm" {
  features {}
  subscription_id                 = var.subscription_id
  resource_provider_registrations = "none"
  resource_providers_to_register  = local.resource_providers
  storage_use_azuread             = true
}
