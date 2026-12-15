variable "subscription_id" {
  description = "Azure subscription ID. Written to terraform.tfvars by scripts/setup.sh; never committed."
  type        = string
}

variable "github_owner" {
  type    = string
  default = "conorjudgetech"
}

variable "github_repo" {
  type    = string
  default = "Allowance"
}

variable "github_owner_id" {
  type    = string
  default = ""
}

variable "github_repo_id" {
  type    = string
  default = ""
}

variable "location" {
  type    = string
  default = "northeurope"
}
