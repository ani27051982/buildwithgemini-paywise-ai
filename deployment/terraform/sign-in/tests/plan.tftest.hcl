# Checks the plan without a Google account. Run it with: terraform init -backend=false && terraform test
#
# Author: Animesh Kumar Dubey

mock_provider "google" {
  mock_resource "google_compute_network" {
    defaults = { id = "projects/my-project/global/networks/paywise" }
  }
  mock_resource "google_redis_instance" {
    defaults = {
      server_ca_certs = [{ cert = "certificate", create_time = "", expire_time = "", serial_number = "", sha1_fingerprint = "" }]
    }
  }
  mock_resource "google_service_account" {
    defaults = {
      name   = "projects/p/serviceAccounts/paywise@p.iam.gserviceaccount.com"
      email  = "paywise@p.iam.gserviceaccount.com"
      member = "serviceAccount:paywise@p.iam.gserviceaccount.com"
    }
  }
}

variables {
  project_id                  = "my-project"
  domain                      = "paywise.example.com"
  sign_in_domain              = "signin.example.com"
  agent_runtime_resource_name = "projects/1/locations/us-east1/reasoningEngines/2"
  agent_service_account       = "agent@my-project.iam.gserviceaccount.com"
  image_tag                   = "v1"
}

run "nothing_is_open_by_mistake" {
  assert {
    condition     = google_cloud_run_v2_service.page.ingress == "INGRESS_TRAFFIC_INTERNAL_ONLY"
    error_message = "Only the gateway may reach the page's server."
  }

  assert {
    condition = alltrue([
      for service in [google_cloud_run_v2_service.gateway, google_cloud_run_v2_service.keycloak] :
      service.ingress == "INGRESS_TRAFFIC_INTERNAL_LOAD_BALANCER"
    ])
    error_message = "The gateway and Keycloak answer the load balancer only."
  }

  assert {
    condition     = google_storage_bucket.receipts.public_access_prevention == "enforced"
    error_message = "Receipts must be private."
  }

  assert {
    condition     = !google_sql_database_instance.accounts.settings[0].ip_configuration[0].ipv4_enabled && google_redis_instance.sessions.auth_enabled
    error_message = "The database has no public address, and Redis asks for its password."
  }

  assert {
    condition = toset(flatten([for rule in google_compute_url_map.https.path_matcher[0].path_rule : rule.paths])) == toset([
      "/realms/paywise/*", "/resources/*",
    ])
    error_message = "Of Keycloak, only the sign-in pages of PayWise are public."
  }
}

run "each_service_reads_only_its_own_secrets" {
  assert {
    condition = toset(keys(google_secret_manager_secret_iam_member.reader)) == toset([
      "gateway-secret/gateway", "gateway-secret/keycloak", "session-keys/gateway", "redis-url/gateway", "redis-ca/gateway",
      "database/keycloak", "first-admin/keycloak", "realm/keycloak",
    ])
    error_message = "The page reads no secret, and the others only their own."
  }

  assert {
    condition     = alltrue([for name, secret in local.secrets : !contains(values(local.page_settings), secret.value)])
    error_message = "A secret must not stand in plain settings."
  }

  assert {
    condition     = length(regexall("\\$\\{GATEWAY_SECRET\\}", local.secrets.realm.value)) == 1
    error_message = "The realm file names the gateway's secret and doesn't hold it."
  }
}

run "the_agent_and_the_page_expect_the_same_tokens" {
  assert {
    condition = strcontains(output.agent_settings, "OIDC_ISSUER_URI=https://signin.example.com/realms/paywise,") && (
      local.page_settings.OIDC_ISSUER_URI == local.gateway_settings.OIDC_ISSUER_URI
    )
    error_message = "All three check the same realm."
  }

  assert {
    condition     = !strcontains(output.agent_settings, " ")
    error_message = "The settings are one argument of a command."
  }
}

run "a_wrong_agent_name_is_refused" {
  command = plan

  variables {
    agent_runtime_resource_name = "my-agent"
  }

  expect_failures = [var.agent_runtime_resource_name]
}
