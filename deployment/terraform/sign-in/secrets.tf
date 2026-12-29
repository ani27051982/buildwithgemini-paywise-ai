# Author: Animesh Kumar Dubey

# Terraform makes these values and keeps them in its state, so keep the state in a private bucket. Each service reads
# only its own secrets.
#
# On Kubernetes, the gateway shows Keycloak a signed token of its pod. Cloud Run has none that Keycloak accepts:
# Google's identity tokens last an hour, and Keycloak takes five minutes at most. So the gateway has a secret here.

resource "random_password" "gateway" {
  length  = 48
  special = false
}

resource "random_password" "database" {
  length  = 32
  special = false
}

resource "random_password" "first_admin" {
  length  = 32
  special = false
}

resource "random_bytes" "session_key" {
  length = 32
}

locals {
  redis = google_redis_instance.sessions

  # Secret name => its value and the services that read it.
  secrets = {
    gateway-secret = { value = random_password.gateway.result, readers = ["gateway", "keycloak"] }
    session-keys   = { value = random_bytes.session_key.base64, readers = ["gateway"] }
    redis-url      = { value = "rediss://:${local.redis.auth_string}@${local.redis.host}:${local.redis.port}/0", readers = ["gateway"] }
    redis-ca       = { value = local.redis.server_ca_certs[0].cert, readers = ["gateway"] }
    database       = { value = random_password.database.result, readers = ["keycloak"] }
    first-admin    = { value = random_password.first_admin.result, readers = ["keycloak"] }
    realm          = { value = file("${path.module}/../../../sign-in/realm-cloud.json"), readers = ["keycloak"] }
  }

  readers = merge([
    for name, secret in local.secrets : { for reader in secret.readers : "${name}/${reader}" => { secret = name, reader = reader } }
  ]...)
}

resource "google_secret_manager_secret" "secret" {
  for_each = toset(keys(local.secrets))

  secret_id = "${local.name}-${each.key}"
  labels    = local.labels

  replication {
    auto {}
  }

  depends_on = [google_project_service.enabled]
}

resource "google_secret_manager_secret_version" "secret" {
  for_each = toset(keys(local.secrets))

  secret      = google_secret_manager_secret.secret[each.key].id
  secret_data = local.secrets[each.key].value
}

resource "google_secret_manager_secret_iam_member" "reader" {
  for_each = local.readers

  secret_id = google_secret_manager_secret.secret[each.value.secret].id
  role      = "roles/secretmanager.secretAccessor"
  member    = google_service_account.service[each.value.reader].member
}
