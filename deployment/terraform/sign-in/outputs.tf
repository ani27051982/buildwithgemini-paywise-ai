# Author: Animesh Kumar Dubey

output "address" {
  description = "Point an A record of both names here. Google makes the certificate once they lead here."
  value       = google_compute_global_address.public.address
}

output "image_repository" {
  description = "Push the images gateway, keycloak and page here."
  value       = local.images
}

output "agent_settings" {
  description = "For the agent: agents-cli deploy --update-env-vars \"$(terraform output -raw agent_settings)\""
  value = join(",", [for name, value in {
    OIDC_ISSUER_URI        = local.issuer
    OIDC_AUDIENCE          = local.audience
    PAYWISE_PROJECT        = var.project_id
    PAYWISE_SANDBOX_ENGINE = var.agent_runtime_resource_name
    RECEIPTS_BUCKET        = google_storage_bucket.receipts.name
  } : "${name}=${value}"])
}
