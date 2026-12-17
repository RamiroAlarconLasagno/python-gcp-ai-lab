# infra/bigquery.tf
# Analytics dataset (US multi-region) with two tables: the batch load of stage 5.1 and
# the quote.created events written by the function of stage 5.2. Labels come from the
# provider's default_labels (lab=gcp-ai).

resource "google_bigquery_dataset" "quotes_lab" {
  dataset_id  = "quotes_lab"
  location    = "US"
  description = "Shipping quote lab: batch load (5.1) and quote events (5.2)."

  # Lab data only: destroy removes the tables and their rows.
  delete_contents_on_destroy = true

  depends_on = [google_project_service.enabled]
}

# Stage 5.1: rows validated by scripts/batch_quotes.py; every load replaces the content.
resource "google_bigquery_table" "batch_quotes" {
  dataset_id          = google_bigquery_dataset.quotes_lab.dataset_id
  table_id            = "batch_quotes"
  description         = "Synthetic quotes loaded in batch from a validated CSV (stage 5.1)."
  deletion_protection = false

  schema = jsonencode([
    { name = "quote_id", type = "STRING", mode = "REQUIRED" },
    { name = "created_at", type = "TIMESTAMP", mode = "REQUIRED" },
    { name = "zone", type = "STRING", mode = "REQUIRED" },
    { name = "mode", type = "STRING", mode = "REQUIRED" },
    { name = "weight_kg", type = "NUMERIC", mode = "REQUIRED" },
    { name = "length_cm", type = "NUMERIC", mode = "REQUIRED" },
    { name = "width_cm", type = "NUMERIC", mode = "REQUIRED" },
    { name = "height_cm", type = "NUMERIC", mode = "REQUIRED" },
    { name = "billable_weight_kg", type = "NUMERIC", mode = "REQUIRED" },
    { name = "total", type = "NUMERIC", mode = "REQUIRED" },
    { name = "currency", type = "STRING", mode = "REQUIRED" },
    { name = "delivery_days", type = "INT64", mode = "REQUIRED" },
  ])
}

# Stage 5.2: one row per quote_id (the function writes with an idempotent MERGE).
resource "google_bigquery_table" "quote_events" {
  dataset_id          = google_bigquery_dataset.quotes_lab.dataset_id
  table_id            = "quote_events"
  description         = "quote.created events from Pub/Sub, deduplicated by quote_id (stage 5.2)."
  deletion_protection = false

  schema = jsonencode([
    { name = "quote_id", type = "STRING", mode = "REQUIRED" },
    { name = "created_at", type = "TIMESTAMP", mode = "REQUIRED" },
    { name = "zone", type = "STRING", mode = "REQUIRED" },
    { name = "mode", type = "STRING", mode = "REQUIRED" },
    { name = "billable_weight_kg", type = "NUMERIC", mode = "REQUIRED" },
    { name = "total", type = "NUMERIC", mode = "REQUIRED" },
    { name = "currency", type = "STRING", mode = "REQUIRED" },
    { name = "delivery_days", type = "INT64", mode = "REQUIRED" },
    { name = "inserted_at", type = "TIMESTAMP", mode = "REQUIRED" },
  ])
}
