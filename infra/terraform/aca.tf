# --- P4-12b: Azure Container Apps pro nasazení zakázek po H5 (workflow deploy-zakazka.yml) ------------------------------------
# Jedno prostředí (consumption, scale-to-zero) pro všechny nasazené zakázky: app `zak-<id>` vzniká ve workflow (`az containerapp create/update`
# identitou GitHub Actions – Contributor na RG), obraz z ACR (az acr build ze zakazky/<id>/ repa tenanta). Container App tahá obraz identitou
# `id-zakazky-deploy` (AcrPull) – žádné heslo registru. Log Analytics: logy kontejnerů (30 dní). Úklid: cluster.yml `deploy-cleanup`.
resource "azurerm_log_analytics_workspace" "zakazky" {
  name                = "log-zakazky-dev-${var.name_suffix}"
  location            = var.location
  resource_group_name = data.azurerm_resource_group.rg.name
  sku                 = "PerGB2018"
  retention_in_days   = 30
  tags                = var.tags
}

resource "azurerm_container_app_environment" "zakazky" {
  name                       = "cae-platform-dev"
  location                   = var.location
  resource_group_name        = data.azurerm_resource_group.rg.name
  logs_destination           = "log-analytics" # azurerm 5: povinné, když je nastaven log_analytics_workspace_id
  log_analytics_workspace_id = azurerm_log_analytics_workspace.zakazky.id
  tags                       = var.tags
}

resource "azurerm_user_assigned_identity" "zakazky_deploy" {
  name                = "id-zakazky-deploy-${var.name_suffix}"
  location            = var.location
  resource_group_name = data.azurerm_resource_group.rg.name
  tags                = var.tags
}

resource "azurerm_role_assignment" "zakazky_deploy_acr_pull" {
  scope                = azurerm_container_registry.acr.id
  role_definition_name = "AcrPull"
  principal_id         = azurerm_user_assigned_identity.zakazky_deploy.principal_id
}
