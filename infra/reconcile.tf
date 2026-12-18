# infra/reconcile.tf
# Daily reconciliation between Cloud SQL and BigQuery (stage 5.4, ND-009).
# A Cloud Run job with the API image runs python -m scripts.reconcile; Cloud Scheduler
# starts it every day through the Cloud Run Admin API (jobs/JOB:run, OAuth token).
#   quotes-reconcile  runs the job: Cloud SQL, its secret, read the events table,
#                     publish on the events topic. No Gemini, no BigQuery writes.
#   quotes-scheduler  identity of the Scheduler job: run only this job.

resource "google_service_account" "reconcile" {
  account_id   = "quotes-reconcile"
  display_name = "Quote events reconciliation job"

  depends_on = [google_project_service.enabled]
}

# Cloud SQL has no per-instance IAM and BigQuery jobs only exist at project level.
resource "google_project_iam_member" "reconcile_sql_client" {
  project = var.project_id
  role    = "roles/cloudsql.client"
  member  = google_service_account.reconcile.member
}

resource "google_secret_manager_secret_iam_member" "reconcile_db_password" {
  secret_id = google_secret_manager_secret.db_password.id
  role      = "roles/secretmanager.secretAccessor"
  member    = google_service_account.reconcile.member
}

resource "google_project_iam_member" "reconcile_bq_jobs" {
  project = var.project_id
  role    = "roles/bigquery.jobUser"
  member  = google_service_account.reconcile.member
}

resource "google_bigquery_table_iam_member" "reconcile_events_reader" {
  dataset_id = google_bigquery_table.quote_events.dataset_id
  table_id   = google_bigquery_table.quote_events.table_id
  role       = "roles/bigquery.dataViewer"
  member     = google_service_account.reconcile.member
}

resource "google_pubsub_topic_iam_member" "reconcile_publisher" {
  topic  = google_pubsub_topic.quote_events.id
  role   = "roles/pubsub.publisher"
  member = google_service_account.reconcile.member
}

resource "google_cloud_run_v2_job" "reconcile" {
  name                = "quotes-reconcile"
  location            = var.region
  deletion_protection = false

  template {
    task_count = 1

    template {
      service_account = google_service_account.reconcile.email
      # No task retries: the next daily run repairs whatever this one missed.
      max_retries = 0
      timeout     = "600s"

      volumes {
        name = "cloudsql"
        cloud_sql_instance {
          instances = [google_sql_database_instance.main.connection_name]
        }
      }

      containers {
        image   = var.image
        command = ["python"]
        args = [
          "-m", "scripts.reconcile",
          "--window-days", "7",
          "--min-age-minutes", "60",
          "--max-republish", "500",
        ]

        dynamic "env" {
          for_each = local.app_env
          content {
            name  = env.key
            value = env.value
          }
        }

        env {
          name = "DB_PASSWORD"
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.db_password.secret_id
              version = "latest"
            }
          }
        }

        env {
          name  = "QUOTE_EVENTS_TOPIC"
          value = google_pubsub_topic.quote_events.id
        }

        env {
          name  = "QUOTE_EVENTS_TABLE"
          value = "${var.project_id}.${google_bigquery_dataset.quotes_lab.dataset_id}.${google_bigquery_table.quote_events.table_id}"
        }

        volume_mounts {
          name       = "cloudsql"
          mount_path = "/cloudsql"
        }
      }
    }
  }

  # CD updates the image (deploy.yml); gcloud writes client and client_version.
  lifecycle {
    ignore_changes = [template[0].template[0].containers[0].image, client, client_version]
  }

  depends_on = [
    google_project_iam_member.reconcile_sql_client,
    google_secret_manager_secret_iam_member.reconcile_db_password,
    google_project_iam_member.reconcile_bq_jobs,
    google_bigquery_table_iam_member.reconcile_events_reader,
    google_pubsub_topic_iam_member.reconcile_publisher,
    google_secret_manager_secret_version.db_password,
  ]
}

# CD: update the image of this job too, which runs as quotes-reconcile.
resource "google_cloud_run_v2_job_iam_member" "deployer_reconcile" {
  name     = google_cloud_run_v2_job.reconcile.name
  location = google_cloud_run_v2_job.reconcile.location
  role     = "roles/run.developer"
  member   = google_service_account.deployer.member
}

resource "google_service_account_iam_member" "deployer_act_as_reconcile" {
  service_account_id = google_service_account.reconcile.name
  role               = "roles/iam.serviceAccountUser"
  member             = google_service_account.deployer.member
}

# Scheduler identity: it may only start this job (run.jobs.run, no overrides).
resource "google_service_account" "scheduler" {
  account_id   = "quotes-scheduler"
  display_name = "Cloud Scheduler: start the reconciliation job"

  depends_on = [google_project_service.enabled]
}

resource "google_cloud_run_v2_job_iam_member" "scheduler_invoker" {
  name     = google_cloud_run_v2_job.reconcile.name
  location = google_cloud_run_v2_job.reconcile.location
  role     = "roles/run.invoker"
  member   = google_service_account.scheduler.member
}

# Cloud Scheduler jobs have no labels (the resource has no labels argument).
# Argentina has no daylight saving time, so local time does not drift.
resource "google_cloud_scheduler_job" "reconcile" {
  name        = "quotes-reconcile-daily"
  region      = var.region
  description = "Starts the quotes-reconcile Cloud Run job once a day."
  schedule    = "0 4 * * *"
  time_zone   = "America/Argentina/Buenos_Aires"

  http_target {
    http_method = "POST"
    uri         = "https://run.googleapis.com/v2/projects/${var.project_id}/locations/${var.region}/jobs/${google_cloud_run_v2_job.reconcile.name}:run"
    body        = base64encode("{}")
    headers = {
      "Content-Type" = "application/json"
    }

    # OAuth, not OIDC: run.googleapis.com is a Google API.
    oauth_token {
      service_account_email = google_service_account.scheduler.email
    }
  }

  depends_on = [google_cloud_run_v2_job_iam_member.scheduler_invoker]
}
