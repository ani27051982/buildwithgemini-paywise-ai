# Author: Animesh Kumar Dubey

# The one public address, for both names. Keycloak's admin pages and its other realm have no way in here.

locals {
  public = {
    gateway  = google_cloud_run_v2_service.gateway.name
    keycloak = google_cloud_run_v2_service.keycloak.name
  }
}

resource "google_compute_global_address" "public" {
  name = local.name

  depends_on = [google_project_service.enabled]
}

resource "google_compute_region_network_endpoint_group" "service" {
  for_each = local.public

  name                  = "${local.name}-${each.key}"
  region                = var.region
  network_endpoint_type = "SERVERLESS"

  cloud_run {
    service = each.value
  }
}

resource "google_compute_backend_service" "service" {
  for_each = local.public

  name                  = "${local.name}-${each.key}"
  load_balancing_scheme = "EXTERNAL_MANAGED"
  protocol              = "HTTPS"

  backend {
    group = google_compute_region_network_endpoint_group.service[each.key].id
  }

  log_config {
    enable = true
  }
}

resource "google_compute_url_map" "https" {
  name            = local.name
  default_service = google_compute_backend_service.service["gateway"].id

  host_rule {
    hosts        = [var.sign_in_domain]
    path_matcher = "sign-in"
  }

  path_matcher {
    name = "sign-in"

    default_url_redirect {
      host_redirect  = var.domain
      path_redirect  = "/"
      https_redirect = true
      strip_query    = true
    }

    path_rule {
      paths   = ["/${local.realm}/*", "/resources/*"]
      service = google_compute_backend_service.service["keycloak"].id
    }
  }
}

resource "google_compute_managed_ssl_certificate" "main" {
  name = local.name

  managed {
    domains = [var.domain, var.sign_in_domain]
  }
}

resource "google_compute_ssl_policy" "modern" {
  name            = local.name
  profile         = "MODERN"
  min_tls_version = "TLS_1_2"
}

resource "google_compute_target_https_proxy" "main" {
  name             = local.name
  url_map          = google_compute_url_map.https.id
  ssl_certificates = [google_compute_managed_ssl_certificate.main.id]
  ssl_policy       = google_compute_ssl_policy.modern.id
}

resource "google_compute_global_forwarding_rule" "https" {
  name                  = "${local.name}-https"
  load_balancing_scheme = "EXTERNAL_MANAGED"
  ip_address            = google_compute_global_address.public.id
  port_range            = "443"
  target                = google_compute_target_https_proxy.main.id
}

resource "google_compute_url_map" "http" {
  name = "${local.name}-http"

  default_url_redirect {
    https_redirect = true
    strip_query    = false
  }
}

resource "google_compute_target_http_proxy" "http" {
  name    = "${local.name}-http"
  url_map = google_compute_url_map.http.id
}

resource "google_compute_global_forwarding_rule" "http" {
  name                  = "${local.name}-http"
  load_balancing_scheme = "EXTERNAL_MANAGED"
  ip_address            = google_compute_global_address.public.id
  port_range            = "80"
  target                = google_compute_target_http_proxy.http.id
}
