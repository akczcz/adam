# Rozhodnutí 2026-10-25 (knowledge/platforma/p1-aks.md): Poland Central (záloha Italy North), system pool D4as_v5, Kata pool D4s_v5 autoscale 0–1 (D2ads_v7 bez kapacity),
# Flexible Server B1ms, Contributor jen na resource group (RG zakládá bootstrap, Terraform ji jen čte).
variable "location" {
  type    = string
  default = "polandcentral" # 2026-10-25: Sweden Central bez kapacity (AKS Creating 90 min, PG RegionalAllocationFailed), West Europe nepřijímá nové subscription (locationineligible), GWC+France NotAvailableForSubscription
}
variable "pg_location" {
  type        = string
  default     = null
  description = "Region Flexible Serveru, pokud se má lišit od clusteru (kapacita Burstable SKU); null = var.location"
}
variable "resource_group_name" {
  type        = string
  default     = "rg-platform-dev"
  description = "Existující RG z infra/bootstrap/azure-oidc.sh"
}
variable "name_suffix" {
  type        = string
  description = "Krátký unikátní suffix pro globálně unikátní jména (ACR, Flexible Server), např. GitHub login"
  validation {
    condition     = can(regex("^[a-z0-9]{3,10}$", var.name_suffix))
    error_message = "name_suffix: 3–10 znaků [a-z0-9]"
  }
}
variable "cluster_name" {
  type    = string
  default = "aks-platform-dev"
}
variable "kubernetes_version" {
  type    = string
  default = null # výchozí verze regionu
}
variable "system_vm_size" {
  type    = string
  default = "Standard_D4as_v5"
}
variable "kata_vm_size" {
  type        = string
  default     = "Standard_D4s_v5" # nested virt, Pod Sandboxing (docs); D2ads_v7 v Poland Central jen zóna 1 a 2026-10-25 AllocationFailed → DSv5 (kvóta 8 vCPU)
  description = "SKU pro node pool kata (KataVmIsolation)"
}
variable "kata_max_count" {
  type    = number
  default = 1
}
variable "pg_sku_name" {
  type    = string
  default = "B_Standard_B1ms"
}
variable "pe_vnet_cidr" {
  type        = string
  default     = "192.168.250.0/24"
  description = "P3-6 E12: VNet pro private endpoint Flexible Serveru (peering na managed VNet AKS 10.224.0.0/12; pody 10.244.0.0/16, služby 10.0.0.0/16 – bez překryvu)"
}
variable "pg_admin" {
  type    = string
  default = "platform"
}
variable "databases" {
  type    = list(string)
  default = ["memory", "dapr_state", "org", "agentgateway", "keycloak"]
}
variable "gitops_repo_url" {
  type    = string
  default = "https://github.com/akczcz/adam"
}
variable "gitops_branch" {
  type    = string
  default = "main"
}
variable "gitops_path" {
  type    = string
  default = "infra/k8s/overlays/aks"
}
variable "deployer_principal_id" {
  type        = string
  default     = null
  description = "Object ID identity GitHub Actions (OIDC) → Azure Kubernetes Service Cluster Admin Role na clusteru (workflow measure.yml)"
}
variable "tags" {
  type    = map(string)
  default = { projekt = "adam-platform", faze = "P1", vlastnik = "adam", sprava = "terraform" }
}
variable "anthropic_api_key" {
  type        = string
  default     = "sk-ant-harness-mock"
  sensitive   = true
  description = "Výchozí (mock) hodnota tajemství anthropic-api-key v Key Vaultu; ostrý klíč se nastaví v Key Vaultu, Terraform ho pak nepřepisuje (P3-6 E1)"
}
variable "github_token" {
  type        = string
  default     = "mock-github-token"
  sensitive   = true
  description = "Výchozí (neplatná) hodnota tajemství github-token v Key Vaultu; ostrý fine-grained PAT (repo platformy: contents, issues, pull_requests, actions RW; P4-12a: + repozitáře tenantů z tenants.yaml, contents/issues/pull_requests RW) nastaví Adam v Key Vaultu na dobu ostrého běhu a pak ho revokuje – Terraform ho nepřepisuje (P4-2)"
}
variable "cloudflare_tunnel_token" {
  type        = string
  default     = "quick"
  sensitive   = true
  description = "Token pojmenovaného Cloudflare Tunnelu pro sidecar cloudflared aplikace (P4-4); 'quick' = quick tunnel *.trycloudflare.com bez účtu. Ostrou hodnotu nastaví Adam v Key Vaultu, Terraform ji nepřepisuje"
}
variable "cloudflare_tunnel_hostname" {
  type        = string
  default     = "quick"
  description = "Veřejný hostname pojmenovaného tunelu (published application v Cloudflare Zero Trust); 'quick' = harness čte hostname z logu sidecaru"
}
variable "cloudflare_access" {
  type        = map(string)
  default     = { team-domain = "none", aud = "none", client-id = "none", client-secret = "none" }
  sensitive   = true
  description = "P4-10: Cloudflare Access před pojmenovaným tunelem – team-domain (https://<team>.cloudflareaccess.com), aud (AUD tag Access aplikace), client-id/client-secret (service token harnessu). 'none' = Access není nasazen; ostré hodnoty nastaví Adam v Key Vaultu, Terraform je nepřepisuje"
}
variable "role_clients" {
  type        = list(string)
  default     = ["account", "architekt", "vyvojar", "reviewer", "sre"]
  description = "Service-account klienti rolí v realmu p0 (client secret p0-<role>-secret, dev) → Key Vault role-client-secrets (P3-6 E1)"
}
