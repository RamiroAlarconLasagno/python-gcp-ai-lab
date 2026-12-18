# infra/apis.tf
# APIs the lab needs. They stay enabled on destroy (disabling them can break other
# resources, and an enabled API costs nothing by itself).

locals {
  services = [
    "aiplatform.googleapis.com",
    "artifactregistry.googleapis.com",
    "bigquery.googleapis.com",       # stage 5.1 and 5.2
    "cloudbuild.googleapis.com",     # builds the function container
    "cloudfunctions.googleapis.com", # Cloud Run functions (2nd gen) API
    "cloudscheduler.googleapis.com", # daily reconciliation job (stage 5.4)
    "eventarc.googleapis.com",       # Pub/Sub trigger of the function
    "iam.googleapis.com",
    "iamcredentials.googleapis.com", # short-lived tokens for the deploy account (WIF)
    "logging.googleapis.com",
    "monitoring.googleapis.com",
    "pubsub.googleapis.com", # quote.created events
    "run.googleapis.com",
    "secretmanager.googleapis.com",
    "sqladmin.googleapis.com",
    "sts.googleapis.com", # token exchange of Workload Identity Federation
  ]
}

resource "google_project_service" "enabled" {
  for_each = toset(local.services)

  service            = each.value
  disable_on_destroy = false
}
