# infra/eval.tf
# Private bucket for Gen AI Evaluation (console) results, stage 3.5. Labels come from the
# provider's default_labels (lab=gcp-ai). Destroyed in the retirement (B6) with its content.

resource "google_storage_bucket" "eval_results" {
  name     = "${var.project_id}-eval-results"
  location = var.region

  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"

  # Lab: results are also saved as evidence in the repo; destroy deletes the objects too.
  force_destroy = true
}
