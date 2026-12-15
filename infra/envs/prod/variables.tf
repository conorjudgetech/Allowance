variable "subscription_id" { type = string }
variable "acr_name" { type = string }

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

variable "alert_email" {
  description = "Budget alerts go here. Empty: no budget."
  type        = string
  default     = ""
}

variable "credit_cents" {
  description = "CREDIT_CENTS for the API: the monthly Azure credit, in euro cents, that spending is measured against."
  type        = number
  default     = 13000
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

variable "api_port" {
  type    = number
  default = 8000
}

variable "api_min_replicas" {
  type    = number
  default = 1
}
