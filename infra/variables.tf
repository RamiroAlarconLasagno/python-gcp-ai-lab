# infra/variables.tf

variable "project_id" {
  description = "Google Cloud project ID."
  type        = string
  default     = "python-gcp-ai-lab"
}

variable "region" {
  description = "Region for Cloud Run, Cloud SQL and Artifact Registry."
  type        = string
  default     = "us-central1"
}

variable "image" {
  description = "Full image reference in Artifact Registry (REGION-docker.pkg.dev/PROJECT/REPO/NAME:TAG)."
  type        = string
}

variable "sql_suffix" {
  description = "Suffix for the Cloud SQL instance name. Empty: a random one (deleted names cannot be reused for a while)."
  type        = string
  default     = ""
}

variable "generation_model" {
  description = "Gemini model for /ask and /agent (chosen by the evaluation, ND-004)."
  type        = string
  default     = "gemini-3.1-flash-lite"
}

variable "embedding_model" {
  description = "Gemini embedding model (768 dimensions)."
  type        = string
  default     = "gemini-embedding-2"
}

variable "github_repository_id" {
  description = "Numeric ID of the GitHub repository allowed to deploy (WIF condition). Public: (Invoke-RestMethod https://api.github.com/repos/OWNER/REPO).id"
  type        = string
  default     = "1449948424"
}

variable "wif_pool_suffix" {
  description = "Suffix for the workload identity pool ID. Empty: a random one (a deleted pool ID cannot be reused for 30 days)."
  type        = string
  default     = ""
}

variable "alert_email" {
  description = "Email for the alert notification channel. Set it with $env:TF_VAR_alert_email = Read-Host \"Correo para alertas\"; never commit it."
  type        = string
  sensitive   = true
}
