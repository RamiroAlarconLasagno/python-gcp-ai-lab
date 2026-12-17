<!-- docs/design/005-ci-cd-and-wif.md -->
# ND-005: CI/CD with GitHub Actions and Workload Identity Federation

- **Status:** accepted (applied and verified on GitHub and GCP, December 2026)
- **Date:** 2026-12-01
- **Authoring:** AI-assisted draft, to be reviewed by Ramiro.

## Context

The repository is public on GitHub. Until now every deploy was manual (`docker build/push`, `terraform apply` with a new image tag). B4 adds:
- CI on every push and pull request;
- a deploy pipeline to Cloud Run with no service account keys;
- logs and an alert that make failures visible.

The lab infrastructure is temporary: it is retired in B6, and the pipelines must not fail once it is gone.

## Decisions

### 1. CI (`.github/workflows/ci.yml`)

Four parallel jobs on every push and pull request:

| Job | What |
|---|---|
| `lint` | `ruff check .` and `mypy app`. Tests are not type-checked (as decided in `CLAUDE.md`). |
| `test` | `alembic upgrade head`, then `pytest -m "not manual"` against a `pgvector/pgvector:0.8.7-pg17` service container, the same image as `docker-compose.yml`. Unit and integration tests run; the three tests marked `manual` call Gemini and are skipped. CI has no Google credentials at all. |
| `gitleaks` | `gitleaks-action` over the full history (`fetch-depth: 0`). PR comments are off, so the job only needs `contents: read`. No license is needed for a personal account. |
| `docker` | `docker build` with Buildx, without push. |

- **Pinned actions.** Every action is pinned to a full commit SHA, with the tag in a comment. The SHAs were checked against the GitHub API on 2026-12-01. A tag can be moved; a SHA cannot.
- **uv version.** `uv` is pinned to 0.13.7, the same version as the Dockerfile.

### 2. Workload Identity Federation (`infra/wif.tf`)

GitHub's OIDC token is exchanged for short-lived credentials of a deploy service account. No JSON key exists.

| Piece | Choice | Why |
|---|---|---|
| Pool | `github-<suffix>`. The suffix comes from `wif_pool_suffix`, or is random if that variable is empty. | A deleted pool can be undeleted for 30 days, and its ID cannot be reused during that time. |
| Provider | OIDC, issuer `https://token.actions.githubusercontent.com` | |
| Attribute condition | `assertion.repository_id == '<id>' && assertion.ref == 'refs/heads/main'` | Google recommends the numeric `*_id` claims over names: a renamed or deleted repository name could be registered by someone else. Only `main` can deploy, so a pull request or another branch gets no credentials. |
| Principal | `principalSet://…/attribute.repository_id/<id>`, with `roles/iam.workloadIdentityUser` on the deploy account only | Lets the workflow impersonate the account and obtain access tokens and ID tokens. |

**Deploy service account `quotes-deployer`.** Every role is granted on a single resource; there are no project-level roles.

| Role | On | Why |
|---|---|---|
| `roles/artifactregistry.writer` | repository `quotes` | Push the image. It includes the download permission that Cloud Run deploys need, so no separate reader role is required. |
| `roles/run.developer` | service `quotes-api` | Deploy a new revision (`run.services.update`, `run.operations.get`). It includes `run.routes.invoke`, which covers the smoke test, so `run.invoker` is not added. It cannot change IAM policies: `setIamPolicy` is only in `run.admin`. |
| `roles/run.developer` | jobs `quotes-migrate` and `quotes-ingest` | Update their image (`run.jobs.update`) and run the migration (`run.jobs.run`, `run.executions.get`). |
| `roles/iam.serviceAccountUser` | service account `quotes-runtime` | `iam.serviceAccounts.actAs`: a revision that runs as `quotes-runtime` can only be deployed by someone who may act as it. It is granted on that one account. |

### 3. CD (`.github/workflows/deploy.yml`)

- **Triggers:** `workflow_dispatch`, or a push to `main` when the repository variable `DEPLOY_ENABLED` is `"true"`. With the variable empty, pushes skip the job, so nothing fails after the infrastructure is retired.
- **Steps:**
  1. Authenticate with WIF.
  2. Build and push `api:<commit SHA>`.
  3. Update the image of both jobs and run `quotes-migrate`.
  4. Update `quotes-api`, so the new revision starts on a migrated schema.
  5. Smoke test with an ID token whose audience is the service URL: `/health`, then `POST /quotes` with a known request that must total `12800.00`.
- **Ingestion is not run automatically:** it spends embedding tokens when policies change. It is run by hand.
- **Terraform and CD share the service and jobs.** `lifecycle { ignore_changes = [<image>, client, client_version] }` on the service and the jobs, and nothing else.
  - Terraform sets the image only when it creates them; after that, CD owns the image.
  - `gcloud run … update` writes `client` ("gcloud") and `client_version` on every deploy. They record the last tool that changed the resource; they are not configuration. Without ignoring them, every plan after a deploy shows 3 in-place changes, and applying them would only clear the fields until the next deploy.
  - Everything else (env vars, scaling, resources, IAM) stays in Terraform.
- **Repository secrets:** `GCP_WIF_PROVIDER` (output `workload_identity_provider`, format `projects/<PROJECT_NUMBER>/locations/global/workloadIdentityPools/<POOL_ID>/providers/github-actions`) and `GCP_DEPLOY_SA` (output `deployer_service_account`).
  - Neither one grants access on its own: only a token from this repository on `main` can use them.
  - They are stored as secrets anyway, so GitHub masks them in the logs, which are public in this repository.
  - `DEPLOY_ENABLED` stays a repository variable, because `if:` conditions cannot read secrets and the value is not sensitive.

### 4. Observability (`app/logs.py`, `infra/monitoring.tf`)

- **JSON logs, one line each, on stdout.** Cloud Run turns each line into `jsonPayload`. The fields are:
  - `severity`, `message`, `time` and `logger`;
  - `request_id`;
  - `logging.googleapis.com/trace`, taken from `X-Cloud-Trace-Context`, which groups the lines of a request with Cloud Run's request log;
  - any `extra=` fields.
- **`request_id`:** a middleware reuses a safe incoming `X-Request-ID` (at most 64 characters, from `[A-Za-z0-9._-]`), or generates one. It returns the ID in the response and logs one `request` line with method, path, status and `latency_ms`.
- **Gemini calls** already logged model, duration and tokens; with the formatter, those fields now reach Cloud Logging together with `request_id`.
- **Uvicorn logs:** they go through the same formatter. Uvicorn's access log is silenced, because the middleware line replaces it.
- **Metric `quotes-api-5xx`:** a counter over Cloud Run's own request log (`run.googleapis.com/requests`, `httpRequest.status>=500`), not over app logs. It counts failures the app never sees, such as crashes and timeouts. A Gemini failure becomes a 503 `llm_unavailable`, so it is counted too.
- **Alert:** more than 0 errors in 5 minutes, sent to an email channel. The address is the `alert_email` variable, marked `sensitive`. It is set with `$env:TF_VAR_alert_email = Read-Host "Correo para alertas"`, so it never appears in a command, a committed file or the shell history.

## Applied result

Ramiro ran `terraform validate`, `plan` and `apply` from his terminal, with Avast on.
- **Validation and plan:** `validate` passed. The first plan showed `Plan: 17 to add, 0 to change, 0 to destroy.`, as expected.
- **First apply:** 16 of the 17 resources were created. The alert policy failed with `Error 404: Cannot find metric(s) that match type = logging.googleapis.com/user/quotes-api-5xx` ("could take up to 10 minutes").
- **Cause: eventual consistency.** The log-based metric was created in the same apply, a few seconds earlier. Cloud Monitoring only accepts an alert on it once the metric descriptor has propagated, and the error says that can take up to 10 minutes. Terraform's dependency order (the alert references the metric) guarantees creation order, not visibility.
- **Recovery:**
  1. The saved plan was deleted, since it was stale after a partial apply.
  2. After waiting, a new plan showed `1 to add` and was applied.
  3. A final plan showed `No changes`.
  4. The plan file and `TF_VAR_alert_email` were cleaned up.
- **Not automated:** a `time_sleep` resource between the metric and the alert would avoid the retry on a fresh environment. It was rejected for simplicity: it adds a provider, it slows down every apply that recreates the metric, and the failure is rare (first creation only), harmless (nothing half-built remains) and documented in the README.

## Verified on GitHub and GCP

Ramiro checked everything by hand between 12 and 16 December 2026.

- **Branch protection:** a repository ruleset on `main`, with no bypass, requires a pull request and the four CI checks.
  - "Do not require status checks on creation" is enabled, only so that `main` could be created from a commit that had never run CI. In the API it is `do_not_enforce_on_create`. Updates to `main` still require the checks.
- **CI:** green in its first 5 runs (push and pull request). Build records and the gitleaks SARIF are not uploaded as artifacts (`DOCKER_BUILD_RECORD_UPLOAD` and `GITLEAKS_ENABLE_UPLOAD_ARTIFACT` set to `false`). In a public repository, a SARIF would repeat a leaked secret outside the log.
- **First merge:** PR #1 (`develop` → `main`) passed all checks and was merged; `main` is now the default branch.
- **CD, manual:** the first push to `main` skipped the deploy, as expected without `DEPLOY_ENABLED`. A manual `workflow_dispatch` run on `main` deployed in 2 min 39 s, and the smoke tests returned `{"status":"ok"}` and `total=12800.00`.
- **CD, automatic:** with `DEPLOY_ENABLED=true`, the merge of PR #3 triggered CI and the deploy from the push to `main`, with no manual step. The deploy finished in 1 min 58 s, and the new revision serves 100 % of traffic. The variable was removed afterwards.
- **Broken pull request blocked:** a pull request with a test that fails on purpose had the two required pytest checks (push and pull_request events) failing, and merging was disabled. It was closed without merging, and the branch was deleted.
  - Cloud Run audit logs show the update made by `quotes-deployer`, so no JSON key was involved.
  - The image tag resolves to the digest of the active revision, which serves 100 % of traffic.
  - The rest of the service configuration was unchanged.
- **Private service:** a request without a token was rejected with 403.
- **Observability:** app logs reach Cloud Logging as `jsonPayload` with `request_id`, `latency_ms`, `status_code`, `path` and trace. The metric and the alert policy match this note.
- **Error found in Cloud Logging:** the 403 for a request without a token. It is rejected by Cloud Run before reaching the app, so it is not a 5xx.
- **Alert:** configured, not fired. No 5xx was caused on purpose, and email delivery was not tested.
- **Terraform after CD:** the first plan showed `0 to add, 3 to change, 0 to destroy`, only `client` and `client_version` on the service and both jobs. It was not applied; those fields were added to `ignore_changes` instead (see section 3).

## Consequences and limitations

- **Terraform validation is not done by Claude.** `terraform validate` and `plan` fail inside Claude Code while Avast is on: the provider plugins do not answer. Ramiro runs them.
- **Ignored fields can hide changes.** Changing the image, `client` or `client_version` outside CD (for example by hand in the console) would not show up in `terraform plan`. Every other field of the service and the jobs is still compared.
- **What the pipelines need on GitHub:**
  - `workflow_dispatch` only appears once the workflow file is on the default branch;
  - deploys only work from `main`, which must exist on GitHub;
  - IAM and WIF changes take up to 5 minutes to propagate.
- **Branch protection:** with a public repository, `main` can require the CI checks before merging. Ramiro sets it on GitHub.
- **Costs** (`docs/costos-y-retiro.md`, prices checked 2026-12-06): WIF and IAM are free; the log-based metric and the logs fit in the free tiers; the alert costs up to US$0.35 per month per referenced metric once that charge applies.
