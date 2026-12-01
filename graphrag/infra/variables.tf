variable "project" {
  description = "Name prefix of every resource; also the app name in the host's hosted_apps list"
  type        = string
  default     = "rcnum"
}

variable "region" {
  description = "AWS region of the host"
  type        = string
  default     = "eu-central-1"
}

variable "host_instance_role" {
  description = "Instance role of the shared host (AR6 Explorer's Terraform)"
  type        = string
  default     = "ipcc-rag-instance"
}

variable "host_project_tag" {
  description = "Project tag of the shared host instance: the deploy role may run commands on it only"
  type        = string
  default     = "ipcc-rag"
}

variable "github_oidc_sub_prefix" {
  description = "Immutable subject prefix of this repository's GitHub OIDC tokens (gh api repos/OWNER/REPO/actions/oidc/customization/sub)"
  type        = string
  default     = "repo:KaClement@108580560/rcnum-graph-rag@1465371779"
}

variable "site_address" {
  description = "Public hostname (DuckDNS resolves every subdomain of clement-app.duckdns.org to the host's Elastic IP)"
  type        = string
  default     = "rcnum.clement-app.duckdns.org"
}

variable "agent_model" {
  description = "Bedrock inference profile of the agent's model"
  type        = string
  default     = "eu.anthropic.claude-haiku-4-5-20251001-v1:0"
}
