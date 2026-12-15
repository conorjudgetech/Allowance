resource "azurerm_role_assignment" "deploy" {
  for_each = {
    api-app     = ["api", "Contributor", azurerm_container_app.api.id]
    api-env     = ["api", "Contributor", azurerm_container_app_environment.env.id]
    api-migrate = ["api", "Contributor", azurerm_container_app_job.job["migrate"].id]
    api-read    = ["api", "Reader", azurerm_resource_group.prod.id]
    web-swa     = ["web", "Contributor", azurerm_static_web_app.web.id]
  }
  principal_id         = data.azurerm_user_assigned_identity.id[each.value[0]].principal_id
  principal_type       = "ServicePrincipal"
  role_definition_name = each.value[1]
  scope                = each.value[2]
}
