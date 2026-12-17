# infra/functions.tf
# Cloud Run function (2nd gen) that writes quote.created events to BigQuery (stage 5.2).
# Three accounts, each with the minimum it needs:
#   quotes-fn-builder  builds the container (Cloud Build): logs, push to its repository,
#                      read the source zip (our bucket and the Google-managed copy).
#   quotes-fn-runtime  runs the function: run BigQuery jobs, write only the events table.
#   quotes-fn-trigger  identity of the Eventarc trigger: invoke only this function.
# None of them is the Compute Engine default account (it has the Editor role).

resource "google_service_account" "fn_builder" {
  account_id   = "quotes-fn-builder"
  display_name = "Quote events function: build"

  depends_on = [google_project_service.enabled]
}

resource "google_service_account" "fn_runtime" {
  account_id   = "quotes-fn-runtime"
  display_name = "Quote events function: runtime"

  depends_on = [google_project_service.enabled]
}

resource "google_service_account" "fn_trigger" {
  account_id   = "quotes-fn-trigger"
  display_name = "Quote events function: Eventarc trigger"

  depends_on = [google_project_service.enabled]
}

# Source code: zipped by Terraform and uploaded to a private bucket. The object name
# carries the zip hash, so a code change uploads a new object and redeploys.
resource "google_storage_bucket" "function_sources" {
  name     = "${var.project_id}-function-sources"
  location = var.region

  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = true
}

data "archive_file" "quote_events" {
  type        = "zip"
  source_dir  = "${path.module}/../functions/quote_events"
  output_path = "${path.module}/.build/quote_events.zip"
}

resource "google_storage_bucket_object" "quote_events_source" {
  name   = "quote_events-${data.archive_file.quote_events.output_md5}.zip"
  bucket = google_storage_bucket.function_sources.name
  source = data.archive_file.quote_events.output_path
}

# Images of the function, in a repository managed here instead of the gcf-artifacts
# repository Cloud Build would create: it gets the lab label and is deleted on destroy.
resource "google_artifact_registry_repository" "functions" {
  repository_id = "quotes-functions"
  location      = var.region
  format        = "DOCKER"
  description   = "Images of the quote events function (built by Cloud Build)."

  depends_on = [google_project_service.enabled]
}

# Build account. Cloud Build has no per-resource scope for logs: logWriter is project-wide.
resource "google_project_iam_member" "fn_builder_logs" {
  project = var.project_id
  role    = "roles/logging.logWriter"
  member  = google_service_account.fn_builder.member
}

resource "google_artifact_registry_repository_iam_member" "fn_builder_push" {
  location   = google_artifact_registry_repository.functions.location
  repository = google_artifact_registry_repository.functions.name
  role       = "roles/artifactregistry.writer"
  member     = google_service_account.fn_builder.member
}

resource "google_storage_bucket_iam_member" "fn_builder_source" {
  bucket = google_storage_bucket.function_sources.name
  role   = "roles/storage.objectViewer"
  member = google_service_account.fn_builder.member
}

# The Cloud Functions API copies our zip into a Google-managed bucket,
# gcf-v2-sources-<project number>-<region>, and the build reads it from there. That bucket
# is created on the first deployment, so it cannot be granted on the bucket itself.
# Project-level grant with a condition limited to that exact bucket and its objects
# (the trailing slash keeps it from matching a bucket named "<bucket>-other").
data "google_project" "current" {
  project_id = var.project_id
}

locals {
  gcf_sources_bucket = "gcf-v2-sources-${data.google_project.current.number}-${var.region}"
}

resource "google_project_iam_member" "fn_builder_gcf_sources" {
  project = var.project_id
  role    = "roles/storage.objectViewer"
  member  = google_service_account.fn_builder.member

  condition {
    title       = "gcf-v2-sources-bucket-only"
    description = "Only the Google-managed source bucket of Cloud Run functions in this region."
    expression  = "resource.name == 'projects/_/buckets/${local.gcf_sources_bucket}' || resource.name.startsWith('projects/_/buckets/${local.gcf_sources_bucket}/objects/')"
  }
}

# Runtime account. BigQuery jobs only exist at project level; data access is per table.
resource "google_project_iam_member" "fn_runtime_jobs" {
  project = var.project_id
  role    = "roles/bigquery.jobUser"
  member  = google_service_account.fn_runtime.member
}

resource "google_bigquery_table_iam_member" "fn_runtime_events" {
  dataset_id = google_bigquery_table.quote_events.dataset_id
  table_id   = google_bigquery_table.quote_events.table_id
  role       = "roles/bigquery.dataEditor"
  member     = google_service_account.fn_runtime.member
}

resource "google_cloudfunctions2_function" "quote_events" {
  name        = "quote-events"
  location    = var.region
  description = "Writes quote.created events to BigQuery, once per quote_id."

  build_config {
    runtime           = "python313"
    entry_point       = "handle_quote_created"
    service_account   = google_service_account.fn_builder.id
    docker_repository = google_artifact_registry_repository.functions.id

    source {
      storage_source {
        bucket = google_storage_bucket.function_sources.name
        object = google_storage_bucket_object.quote_events_source.name
      }
    }
  }

  service_config {
    # Serialized on purpose: a MERGE that only inserts runs as an INSERT, so two
    # concurrent executions for the same quote_id could both insert (ND-008).
    min_instance_count               = 0
    max_instance_count               = 1
    max_instance_request_concurrency = 1
    available_memory                 = "256M"
    timeout_seconds                  = 60
    service_account_email            = google_service_account.fn_runtime.email
    all_traffic_on_latest_revision   = true

    environment_variables = {
      QUOTE_EVENTS_TABLE = "${var.project_id}.${google_bigquery_dataset.quotes_lab.dataset_id}.${google_bigquery_table.quote_events.table_id}"
    }
  }

  event_trigger {
    trigger_region        = var.region
    event_type            = "google.cloud.pubsub.topic.v1.messagePublished"
    pubsub_topic          = google_pubsub_topic.quote_events.id
    retry_policy          = "RETRY_POLICY_RETRY"
    service_account_email = google_service_account.fn_trigger.email
  }

  depends_on = [
    google_project_iam_member.fn_builder_logs,
    google_artifact_registry_repository_iam_member.fn_builder_push,
    google_storage_bucket_iam_member.fn_builder_source,
    google_project_iam_member.fn_builder_gcf_sources,
  ]
}

# The trigger account may invoke only the Cloud Run service behind this function.
resource "google_cloud_run_v2_service_iam_member" "fn_trigger_invoker" {
  location = var.region
  name     = google_cloudfunctions2_function.quote_events.service_config[0].service
  role     = "roles/run.invoker"
  member   = google_service_account.fn_trigger.member
}
