# Author: Animesh Kumar Dubey

# Invoices: users/{person}/invoices. Only the agent's identity opens the database.
resource "google_firestore_database" "invoices" {
  name                    = "(default)"
  location_id             = var.region
  type                    = "FIRESTORE_NATIVE"
  delete_protection_state = var.deletion_protection ? "DELETE_PROTECTION_ENABLED" : "DELETE_PROTECTION_DISABLED"
  deletion_policy         = var.deletion_protection ? "ABANDON" : "DELETE"

  depends_on = [google_project_service.enabled]
}

# Receipts: users/{person}/. Nobody outside gets in except by a link that the page signs, for 15 minutes.
resource "google_storage_bucket" "receipts" {
  name                        = "${var.project_id}-${local.name}-receipts"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = !var.deletion_protection
  labels                      = local.labels
}

resource "google_storage_bucket_iam_member" "agent_writes" {
  bucket = google_storage_bucket.receipts.name
  role   = "roles/storage.objectCreator"
  member = "serviceAccount:${var.agent_service_account}"
}

resource "google_storage_bucket_iam_member" "page_reads" {
  bucket = google_storage_bucket.receipts.name
  role   = "roles/storage.objectViewer"
  member = google_service_account.service["page"].member
}

# The page holds no key. Google signs its links for it, which it may ask for its own identity only.
resource "google_service_account_iam_member" "page_signs" {
  service_account_id = google_service_account.service["page"].name
  role               = "roles/iam.serviceAccountTokenCreator"
  member             = google_service_account.service["page"].member
}

resource "google_project_iam_member" "page_asks_the_agent" {
  project = var.project_id
  role    = "roles/aiplatform.user"
  member  = google_service_account.service["page"].member
}

# Sessions, sealed tokens and the counters of the limits. Everybody has to sign in again when it is lost.
resource "google_redis_instance" "sessions" {
  name                    = "${local.name}-sessions"
  region                  = var.region
  tier                    = "BASIC"
  memory_size_gb          = 1
  redis_version           = "REDIS_7_2"
  authorized_network      = google_compute_network.main.id
  connect_mode            = "PRIVATE_SERVICE_ACCESS"
  auth_enabled            = true
  transit_encryption_mode = "SERVER_AUTHENTICATION"
  labels                  = local.labels

  depends_on = [google_service_networking_connection.data]
}

# Keycloak's accounts.
resource "random_id" "database" {
  byte_length = 2 # the name of a deleted instance stays taken for a week
}

resource "google_sql_database_instance" "accounts" {
  name                = "${local.name}-accounts-${random_id.database.hex}"
  region              = var.region
  database_version    = "POSTGRES_17"
  deletion_protection = var.deletion_protection

  settings {
    edition                     = "ENTERPRISE"
    tier                        = var.postgres_tier
    deletion_protection_enabled = var.deletion_protection
    user_labels                 = local.labels

    ip_configuration {
      ipv4_enabled    = false
      private_network = google_compute_network.main.id
      ssl_mode        = "ENCRYPTED_ONLY"
    }

    backup_configuration {
      enabled                        = true
      point_in_time_recovery_enabled = true
    }
  }

  depends_on = [google_service_networking_connection.data]
}

resource "google_sql_database" "keycloak" {
  name            = "keycloak"
  instance        = google_sql_database_instance.accounts.name
  deletion_policy = "ABANDON" # it goes with the instance
}

resource "google_sql_user" "keycloak" {
  name            = "keycloak"
  instance        = google_sql_database_instance.accounts.name
  password        = random_password.database.result
  deletion_policy = "ABANDON"
}
