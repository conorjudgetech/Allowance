terraform {
  required_version = ">= 1.14"
  required_providers {
    azurerm = { source = "hashicorp/azurerm", version = "5.16.0" }
    random  = { source = "hashicorp/random", version = "3.9.1" }
  }
  backend "azurerm" {
    container_name   = "tfstate"
    key              = "prod.tfstate"
    use_azuread_auth = true
  }
}

provider "azurerm" {
  features {}
  subscription_id                 = var.subscription_id
  resource_provider_registrations = "none"
  resource_providers_to_register = [
    "Microsoft.App", "Microsoft.DBforPostgreSQL", "Microsoft.Web", "Microsoft.KeyVault",
    "Microsoft.OperationalInsights", "Microsoft.Sql", "Microsoft.ManagedIdentity",
    "Microsoft.ContainerRegistry", "Microsoft.Consumption",
  ]
  storage_use_azuread = true
}
