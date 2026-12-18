# infra/outputs.tf

output "service_url" {
  description = "URL of the private Cloud Run service (needs an identity token)."
  value       = google_cloud_run_v2_service.api.uri
}

output "registry" {
  description = "Docker registry path to tag and push images."
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.docker.repository_id}"
}

output "migrate_job" {
  description = "Cloud Run job that runs alembic upgrade head."
  value       = google_cloud_run_v2_job.jobs["migrate"].name
}

output "ingest_job" {
  description = "Cloud Run job that indexes policies/ (python -m scripts.ingest)."
  value       = google_cloud_run_v2_job.jobs["ingest"].name
}

output "sql_instance" {
  description = "Cloud SQL instance name (has a random suffix)."
  value       = google_sql_database_instance.main.name
}

output "eval_bucket" {
  description = "Bucket for Gen AI Evaluation console results."
  value       = google_storage_bucket.eval_results.name
}

output "workload_identity_provider" {
  description = "Full provider name for google-github-actions/auth (GitHub secret GCP_WIF_PROVIDER)."
  value       = google_iam_workload_identity_pool_provider.github.name
}

output "deployer_service_account" {
  description = "Deploy service account email (GitHub secret GCP_DEPLOY_SA)."
  value       = google_service_account.deployer.email
}

output "batch_quotes_table" {
  description = "BigQuery table for the batch load (--table of scripts/batch_quotes.py)."
  value       = "${var.project_id}.${google_bigquery_dataset.quotes_lab.dataset_id}.${google_bigquery_table.batch_quotes.table_id}"
}

output "quote_events_table" {
  description = "BigQuery table written by the quote events function."
  value       = "${var.project_id}.${google_bigquery_dataset.quotes_lab.dataset_id}.${google_bigquery_table.quote_events.table_id}"
}

output "reconcile_job" {
  description = "Cloud Run job that republishes missing quote.created events (stage 5.4)."
  value       = google_cloud_run_v2_job.reconcile.name
}

output "quote_events_topic" {
  description = "Pub/Sub topic for quote.created events."
  value       = google_pubsub_topic.quote_events.id
}
