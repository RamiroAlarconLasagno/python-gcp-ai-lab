# infra/pubsub.tf
# Topic for quote.created events (stage 5.2). The API publishes after saving the quote;
# the Eventarc trigger of the function creates and owns its own push subscription.

resource "google_pubsub_topic" "quote_events" {
  name = "quote-events"

  depends_on = [google_project_service.enabled]
}

# The API runtime account can only publish, and only to this topic.
resource "google_pubsub_topic_iam_member" "runtime_publisher" {
  topic  = google_pubsub_topic.quote_events.id
  role   = "roles/pubsub.publisher"
  member = google_service_account.runtime.member
}
