# Author: Animesh Kumar Dubey

variable "project_id" {
  type        = string
  description = "Google Cloud project, the one of the agent."
}

variable "region" {
  type        = string
  description = "Region of everything here. The agent's own region is the shortest way."
  default     = "us-east1"
}

variable "domain" {
  type        = string
  description = "Where people open PayWise, such as paywise.example.com."
}

variable "sign_in_domain" {
  type        = string
  description = "Where they sign in, such as signin.example.com."

  validation {
    condition     = var.sign_in_domain != var.domain
    error_message = "The sign-in page needs a name of its own."
  }
}

variable "agent_runtime_resource_name" {
  type        = string
  description = "The deployed agent: output agent_runtime_resource_name of ../single-project."

  validation {
    condition     = can(regex("^projects/[^/]+/locations/[^/]+/reasoningEngines/[^/]+$", var.agent_runtime_resource_name))
    error_message = "It looks like projects/<number>/locations/<region>/reasoningEngines/<id>."
  }
}

variable "agent_service_account" {
  type        = string
  description = "The agent's identity: output app_service_account_email of ../single-project."
}

variable "image_tag" {
  type        = string
  description = "Tag of the three images in the repository that this module makes, such as a commit."
}

variable "postgres_tier" {
  type        = string
  description = "Size of Keycloak's database."
  default     = "db-custom-1-3840"
}

variable "gateway_max_instances" {
  type        = number
  description = "Copies of the gateway at most. Sessions are in Redis, so each copy can answer everybody."
  default     = 3
}

variable "deletion_protection" {
  type        = bool
  description = "Keeps the databases, the receipts and the services from being deleted by mistake. Set it to false and apply before you take everything down."
  default     = true
}
