# Author: Animesh Kumar Dubey

# Everything that stands in front of the agent on Google Cloud. A person's way in:
#
#   load balancer -> gateway -> page -> the agent on Agent Runtime
#                 -> Keycloak (only its sign-in pages)
#
# The gateway, Keycloak and the page are Cloud Run services. None of them answers at its own run.app address from
# the internet. The agent answers only the page's identity, and then only with the token of a member.

locals {
  name = "paywise"

  labels = {
    app        = local.name
    managed-by = "terraform"
  }

  public_url   = "https://${var.domain}"
  keycloak_url = "https://${var.sign_in_domain}"
  realm        = "realms/paywise"
  audience     = "paywise-api"
  issuer       = "${local.keycloak_url}/${local.realm}"

  images = "${google_artifact_registry_repository.images.location}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.images.repository_id}"

  # Each service has an identity of its own with only what it needs.
  identities = {
    gateway  = "Sign-in gateway"
    keycloak = "Keycloak"
    page     = "Chat page"
  }
}

resource "google_project_service" "enabled" {
  for_each = toset([
    "aiplatform.googleapis.com",
    "artifactregistry.googleapis.com",
    "compute.googleapis.com",
    "firestore.googleapis.com",
    "iamcredentials.googleapis.com",
    "redis.googleapis.com",
    "run.googleapis.com",
    "secretmanager.googleapis.com",
    "servicenetworking.googleapis.com",
    "sqladmin.googleapis.com",
  ])

  service            = each.key
  disable_on_destroy = false
}

resource "google_service_account" "service" {
  for_each = local.identities

  account_id   = "${local.name}-${each.key}"
  display_name = "PayWise: ${each.value}"
}

resource "google_artifact_registry_repository" "images" {
  repository_id = local.name
  location      = var.region
  format        = "DOCKER"
  labels        = local.labels

  depends_on = [google_project_service.enabled]
}
