# infra/monitoring.tf
# Log-based metric of 5xx responses of quotes-api and an email alert on it.
# A Gemini failure (timeout, quota, 5xx) becomes a 503 from the API, so it counts too.

resource "google_logging_metric" "api_5xx" {
  name        = "quotes-api-5xx"
  description = "5xx responses of quotes-api (includes 503 llm_unavailable when Gemini fails)."

  # Cloud Run request logs: they include errors the app never sees (crash, timeout).
  filter = join(" AND ", [
    "resource.type=\"cloud_run_revision\"",
    "resource.labels.service_name=\"${google_cloud_run_v2_service.api.name}\"",
    "log_id(\"run.googleapis.com/requests\")",
    "httpRequest.status>=500",
  ])

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
    unit        = "1"
  }

  depends_on = [google_project_service.enabled]
}

resource "google_monitoring_notification_channel" "email" {
  display_name = "Lab alerts (email)"
  type         = "email"
  labels = {
    email_address = var.alert_email
  }
  user_labels = local.labels

  depends_on = [google_project_service.enabled]
}

resource "google_monitoring_alert_policy" "api_5xx" {
  display_name = "quotes-api: 5xx responses"
  combiner     = "OR"
  user_labels  = local.labels

  conditions {
    display_name = "At least one 5xx in 5 minutes"

    condition_threshold {
      filter          = "resource.type = \"cloud_run_revision\" AND metric.type = \"logging.googleapis.com/user/${google_logging_metric.api_5xx.name}\""
      comparison      = "COMPARISON_GT"
      threshold_value = 0
      duration        = "0s"

      aggregations {
        alignment_period     = "300s"
        per_series_aligner   = "ALIGN_SUM"
        cross_series_reducer = "REDUCE_SUM"
      }

      trigger {
        count = 1
      }
    }
  }

  alert_strategy {
    auto_close = "1800s"
  }

  documentation {
    mime_type = "text/markdown"
    content   = "quotes-api answered with 5xx. Look for the request in Cloud Logging (`jsonPayload.request_id`); a 503 with `llm_unavailable` means Gemini failed."
  }

  notification_channels = [google_monitoring_notification_channel.email.id]
}
