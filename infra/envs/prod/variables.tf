variable "subscription_id" { type = string }

variable "domain" {
  description = "Registrable domain: the API is api.<domain>, the web app app.<domain>."
  type        = string
  default     = ""
}

variable "custom_domain_enabled" {
  description = "Bind api.<domain> and app.<domain>. Only after the DNS records in output dns_records exist."
  type        = bool
  default     = false
}

variable "location" {
  type    = string
  default = "northeurope"
}

variable "agent_location" {
  type    = string
  default = "swedencentral"
}

variable "web_location" {
  type    = string
  default = "eastus2"
}
