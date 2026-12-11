# infra/wif.tf
# Workload Identity Federation for GitHub Actions: the deploy workflow exchanges its
# OIDC token for short-lived credentials of a deploy service account. No JSON keys.
# Only this repository (by numeric ID) on refs/heads/main can use it.

resource "random_id" "wif_suffix" {
  byte_length = 2
}

locals {
  # A deleted pool keeps its ID for 30 days (soft delete), so the ID has a suffix.
  wif_suffix = var.wif_pool_suffix != "" ? var.wif_pool_suffix : random_id.wif_suffix.hex
}

resource "google_iam_workload_identity_pool" "github" {
  workload_identity_pool_id = "github-${local.wif_suffix}"
  display_name              = "GitHub Actions"
  description               = "OIDC tokens from GitHub Actions for the lab repository."

  depends_on = [google_project_service.enabled]
}

resource "google_iam_workload_identity_pool_provider" "github" {
  workload_identity_pool_id          = google_iam_workload_identity_pool.github.workload_identity_pool_id
  workload_identity_pool_provider_id = "github-actions"
  display_name                       = "GitHub Actions OIDC"

  attribute_mapping = {
    "google.subject"          = "assertion.sub"
    "attribute.repository"    = "assertion.repository"
    "attribute.repository_id" = "assertion.repository_id"
    "attribute.ref"           = "assertion.ref"
  }

  # Numeric repository ID instead of the name (a renamed or deleted repository name
  # could be taken by someone else), and only the main branch.
  attribute_condition = "assertion.repository_id == '${var.github_repository_id}' && assertion.ref == 'refs/heads/main'"

  oidc {
    issuer_uri = "https://token.actions.githubusercontent.com"
  }
}

resource "google_service_account" "deployer" {
  account_id   = "quotes-deployer"
  display_name = "Quotes deploy from GitHub Actions"

  depends_on = [google_project_service.enabled]
}

# Lets identities from this repository (already filtered by the provider condition)
# impersonate the deploy account: access tokens for gcloud/docker and ID tokens for
# the smoke test.
resource "google_service_account_iam_member" "deployer_wif" {
  service_account_id = google_service_account.deployer.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/${google_iam_workload_identity_pool.github.name}/attribute.repository_id/${var.github_repository_id}"
}

# Push the image, only to this repository (writer includes the read access that
# Cloud Run deploys need).
resource "google_artifact_registry_repository_iam_member" "deployer_push" {
  location   = google_artifact_registry_repository.docker.location
  repository = google_artifact_registry_repository.docker.name
  role       = "roles/artifactregistry.writer"
  member     = google_service_account.deployer.member
}

# New revision of quotes-api and the smoke test call (run.developer includes
# run.routes.invoke). Granted on the service only, not on the project.
resource "google_cloud_run_v2_service_iam_member" "deployer_service" {
  name     = google_cloud_run_v2_service.api.name
  location = google_cloud_run_v2_service.api.location
  role     = "roles/run.developer"
  member   = google_service_account.deployer.member
}

# Update the image of each job and run the migration job. On each job only.
resource "google_cloud_run_v2_job_iam_member" "deployer_jobs" {
  for_each = google_cloud_run_v2_job.jobs

  name     = each.value.name
  location = each.value.location
  role     = "roles/run.developer"
  member   = google_service_account.deployer.member
}

# Deploying a revision that runs as quotes-runtime needs actAs on that account only.
resource "google_service_account_iam_member" "deployer_act_as_runtime" {
  service_account_id = google_service_account.runtime.name
  role               = "roles/iam.serviceAccountUser"
  member             = google_service_account.deployer.member
}
