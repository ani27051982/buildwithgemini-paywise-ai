# Author: Animesh Kumar Dubey

# invoker_iam_disabled: these services check who is asking themselves, with the session or the person's token, and
# their ingress lets nobody else in. Cloud Run's own check would want the header that carries that token.

locals {
  gateway_settings = {
    GATEWAY_NAME             = "${local.name}-gateway"
    PUBLIC_URL               = local.public_url
    OIDC_ISSUER_URI          = local.issuer
    OIDC_INTERNAL_ISSUER_URI = "${google_cloud_run_v2_service.keycloak.uri}/${local.realm}"
    OIDC_AUDIENCE            = local.audience
    SPRING_PROFILES_ACTIVE   = "redis-ca"
    REDIS_PREFIX             = local.name
    API_URL                  = google_cloud_run_v2_service.page.uri
    SCREENS_URL              = google_cloud_run_v2_service.page.uri
    # The same routes and limits as in docker-compose.yml.
    API_PATHS              = "/api/me,/api/chat,/api/receipts/*"
    UPLOAD_PATHS           = "/api/chat"
    UPLOAD_SIZE            = "64KB"
    LIMIT_UPLOAD_RATE      = "1"
    LIMIT_UPLOAD_BURST     = "60"
    LIMIT_UPLOAD_COST      = "6"
    UPLOAD_TIMEOUT_MS      = "125000"
    UPLOAD_BREAKER_TIMEOUT = "126s"
    MAX_CONCURRENT_UPLOADS = "50"
    # The load balancer adds the caller's address and its own to X-Forwarded-For.
    TRUSTED_PROXIES = "2"
  }

  gateway_secrets = {
    OIDC_CLIENT_SECRET = "gateway-secret"
    SESSION_KEYS       = "session-keys"
    REDIS_URL          = "redis-url"
    REDIS_CA_CERT      = "redis-ca"
  }

  keycloak_settings = {
    KC_HOSTNAME                     = local.keycloak_url
    KC_HOSTNAME_BACKCHANNEL_DYNAMIC = "true"
    KC_HTTP_ENABLED                 = "true"
    KC_PROXY_HEADERS                = "xforwarded"
    KC_DB_URL                       = "jdbc:postgresql://${google_sql_database_instance.accounts.private_ip_address}:5432/${google_sql_database.keycloak.name}?sslmode=require"
    KC_DB_USERNAME                  = google_sql_user.keycloak.name
    KC_BOOTSTRAP_ADMIN_USERNAME     = "first-admin" # read at the first start only
    PAYWISE_URL                     = local.public_url
  }

  keycloak_secrets = {
    KC_DB_PASSWORD              = "database"
    KC_BOOTSTRAP_ADMIN_PASSWORD = "first-admin"
    GATEWAY_SECRET              = "gateway-secret"
  }

  page_settings = {
    AGENT_ENGINE_RESOURCE_NAME = var.agent_runtime_resource_name
    OIDC_ISSUER_URI            = local.issuer
    OIDC_JWKS_URI              = "${google_cloud_run_v2_service.keycloak.uri}/${local.realm}/protocol/openid-connect/certs"
    OIDC_AUDIENCE              = local.audience
    RECEIPTS_BUCKET            = google_storage_bucket.receipts.name
  }
}

resource "google_cloud_run_v2_service" "gateway" {
  name                 = "${local.name}-gateway"
  location             = var.region
  ingress              = "INGRESS_TRAFFIC_INTERNAL_LOAD_BALANCER"
  invoker_iam_disabled = true
  deletion_protection  = var.deletion_protection
  labels               = local.labels

  template {
    service_account = google_service_account.service["gateway"].email
    timeout         = "130s"

    scaling {
      min_instance_count = 1
      max_instance_count = var.gateway_max_instances
    }

    vpc_access {
      egress = "ALL_TRAFFIC"
      network_interfaces {
        network    = google_compute_network.main.id
        subnetwork = google_compute_subnetwork.services.id
      }
    }

    containers {
      image = "${local.images}/gateway:${var.image_tag}"

      ports {
        container_port = 8080
      }

      resources {
        limits            = { cpu = "1", memory = "768Mi" }
        startup_cpu_boost = true
      }

      startup_probe {
        period_seconds    = 3
        failure_threshold = 40
        http_get {
          path = "/auth/healthz"
        }
      }

      liveness_probe {
        period_seconds = 30
        http_get {
          path = "/auth/healthz"
        }
      }

      dynamic "env" {
        for_each = local.gateway_settings
        content {
          name  = env.key
          value = env.value
        }
      }

      dynamic "env" {
        for_each = local.gateway_secrets
        content {
          name = env.key
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.secret[env.value].secret_id
              version = google_secret_manager_secret_version.secret[env.value].version
            }
          }
        }
      }
    }
  }

  depends_on = [google_secret_manager_secret_iam_member.reader]
}

# One copy: copies of Keycloak have to talk to each other, which Cloud Run doesn't allow. While it restarts, people
# who are signed in go on for up to five minutes, and new sign-ins wait.
resource "google_cloud_run_v2_service" "keycloak" {
  name                 = "${local.name}-keycloak"
  location             = var.region
  ingress              = "INGRESS_TRAFFIC_INTERNAL_LOAD_BALANCER"
  invoker_iam_disabled = true
  deletion_protection  = var.deletion_protection
  labels               = local.labels

  template {
    service_account = google_service_account.service["keycloak"].email

    scaling {
      min_instance_count = 1
      max_instance_count = 1
    }

    vpc_access {
      egress = "ALL_TRAFFIC"
      network_interfaces {
        network    = google_compute_network.main.id
        subnetwork = google_compute_subnetwork.services.id
      }
    }

    volumes {
      name = "realm"
      secret {
        secret = google_secret_manager_secret.secret["realm"].secret_id
        items {
          version = google_secret_manager_secret_version.secret["realm"].version
          path    = "paywise.json"
        }
      }
    }

    containers {
      image = "${local.images}/keycloak:${var.image_tag}"

      ports {
        container_port = 8080
      }

      resources {
        limits            = { cpu = "1", memory = "2Gi" }
        cpu_idle          = false # it cleans up sessions between requests
        startup_cpu_boost = true
      }

      startup_probe {
        period_seconds    = 5
        failure_threshold = 48
        http_get {
          path = "/${local.realm}"
        }
      }

      volume_mounts {
        name       = "realm"
        mount_path = "/opt/keycloak/data/import"
      }

      dynamic "env" {
        for_each = local.keycloak_settings
        content {
          name  = env.key
          value = env.value
        }
      }

      dynamic "env" {
        for_each = local.keycloak_secrets
        content {
          name = env.key
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.secret[env.value].secret_id
              version = google_secret_manager_secret_version.secret[env.value].version
            }
          }
        }
      }
    }
  }

  depends_on = [google_secret_manager_secret_iam_member.reader]
}

resource "google_cloud_run_v2_service" "page" {
  name                 = "${local.name}-page"
  location             = var.region
  ingress              = "INGRESS_TRAFFIC_INTERNAL_ONLY"
  invoker_iam_disabled = true
  deletion_protection  = var.deletion_protection
  labels               = local.labels

  template {
    service_account = google_service_account.service["page"].email
    timeout         = "130s"

    scaling {
      min_instance_count = 0
      max_instance_count = 5
    }

    vpc_access {
      egress = "ALL_TRAFFIC"
      network_interfaces {
        network    = google_compute_network.main.id
        subnetwork = google_compute_subnetwork.services.id
      }
    }

    containers {
      image = "${local.images}/page:${var.image_tag}"

      ports {
        container_port = 8080
      }

      resources {
        limits = { cpu = "1", memory = "512Mi" }
      }

      startup_probe {
        period_seconds    = 2
        failure_threshold = 20
        http_get {
          path = "/healthz"
        }
      }

      dynamic "env" {
        for_each = local.page_settings
        content {
          name  = env.key
          value = env.value
        }
      }
    }
  }
}

# Accounts are by invitation, and Keycloak's admin pages have no public address. This job makes one account:
#   gcloud run jobs execute paywise-invite --region=<region> --args=<name>,<mail>,<first name>,<last name>
resource "google_cloud_run_v2_job" "invite" {
  name                = "${local.name}-invite"
  location            = var.region
  deletion_protection = var.deletion_protection
  labels              = local.labels

  template {
    template {
      service_account = google_service_account.service["keycloak"].email
      max_retries     = 0

      vpc_access {
        egress = "ALL_TRAFFIC"
        network_interfaces {
          network    = google_compute_network.main.id
          subnetwork = google_compute_subnetwork.services.id
        }
      }

      containers {
        image   = "${local.images}/keycloak:${var.image_tag}"
        command = ["bash", "-c", file("${path.module}/../../../sign-in/invite.sh"), "invite"]

        resources {
          limits = { cpu = "1", memory = "1Gi" }
        }

        env {
          name  = "KEYCLOAK_URL"
          value = google_cloud_run_v2_service.keycloak.uri
        }

        env {
          name  = "KEYCLOAK_ADMIN"
          value = local.keycloak_settings.KC_BOOTSTRAP_ADMIN_USERNAME
        }

        env {
          name = "KEYCLOAK_ADMIN_PASSWORD"
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.secret["first-admin"].secret_id
              version = google_secret_manager_secret_version.secret["first-admin"].version
            }
          }
        }
      }
    }
  }

  depends_on = [google_secret_manager_secret_iam_member.reader]
}
