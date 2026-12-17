# infra/run.tf
# Private Cloud Run service (no allUsers invoker) and two jobs (migrations, policy
# ingestion). All use the same image, identity, Cloud SQL connection and settings.

locals {
  app_env = {
    DB_USER                  = google_sql_user.app.name
    DB_NAME                  = google_sql_database.app.name
    INSTANCE_CONNECTION_NAME = google_sql_database_instance.main.connection_name
    GOOGLE_CLOUD_PROJECT     = var.project_id
    GOOGLE_CLOUD_LOCATION    = "global"
    GENERATION_MODEL         = var.generation_model
    EMBEDDING_MODEL          = var.embedding_model
  }

  jobs = {
    migrate = ["alembic", "upgrade", "head"]
    ingest  = ["python", "-m", "scripts.ingest"]
  }
}

moved {
  from = google_cloud_run_v2_job.migrate
  to   = google_cloud_run_v2_job.jobs["migrate"]
}

resource "google_cloud_run_v2_service" "api" {
  name                = "quotes-api"
  location            = var.region
  deletion_protection = false

  template {
    service_account = google_service_account.runtime.email

    scaling {
      min_instance_count = 0
      max_instance_count = 2
    }

    # Built-in Cloud SQL connection: a Unix socket under /cloudsql/<connection name>.
    volumes {
      name = "cloudsql"
      cloud_sql_instance {
        instances = [google_sql_database_instance.main.connection_name]
      }
    }

    containers {
      image = var.image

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

      # Only the service publishes quote.created (stage 5.2); the jobs do not need it.
      env {
        name  = "QUOTE_EVENTS_TOPIC"
        value = google_pubsub_topic.quote_events.id
      }

      volume_mounts {
        name       = "cloudsql"
        mount_path = "/cloudsql"
      }

      resources {
        limits = {
          cpu    = "1"
          memory = "512Mi"
        }
        cpu_idle = true
      }
    }
  }

  # The image is deployed by CD (.github/workflows/deploy.yml); Terraform sets it only
  # when it creates the service. gcloud writes client and client_version on every
  # deploy: they record the last tool used, not configuration.
  lifecycle {
    ignore_changes = [template[0].containers[0].image, client, client_version]
  }

  depends_on = [
    google_project_iam_member.runtime_sql_client,
    google_project_iam_member.runtime_ai_user,
    google_secret_manager_secret_iam_member.runtime_db_password,
    google_secret_manager_secret_version.db_password,
  ]
}

resource "google_cloud_run_v2_job" "jobs" {
  for_each = local.jobs

  name                = "quotes-${each.key}"
  location            = var.region
  deletion_protection = false

  template {
    task_count = 1

    template {
      service_account = google_service_account.runtime.email
      max_retries     = 0
      timeout         = "300s"

      volumes {
        name = "cloudsql"
        cloud_sql_instance {
          instances = [google_sql_database_instance.main.connection_name]
        }
      }

      containers {
        image   = var.image
        command = [each.value[0]]
        args    = slice(each.value, 1, length(each.value))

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

        volume_mounts {
          name       = "cloudsql"
          mount_path = "/cloudsql"
        }
      }
    }
  }

  # Same as the service: CD updates the image of the jobs, and gcloud writes
  # client and client_version.
  lifecycle {
    ignore_changes = [template[0].template[0].containers[0].image, client, client_version]
  }

  depends_on = [
    google_project_iam_member.runtime_sql_client,
    google_project_iam_member.runtime_ai_user,
    google_secret_manager_secret_iam_member.runtime_db_password,
    google_secret_manager_secret_version.db_password,
  ]
}
