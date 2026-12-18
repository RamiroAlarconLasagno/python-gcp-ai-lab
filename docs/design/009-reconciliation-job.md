<!-- docs/design/009-reconciliation-job.md -->
# ND-009: Daily reconciliation between Cloud SQL and BigQuery (stage 5.4)

- **Status:** proposed (design only, not implemented)
- **Date:** 2026-12-18
- **Related:** ND-008 (quote events)

## Context

`quote.created` can be lost in two ways (ND-008):
1. The publish fails after the quote is saved. The API logs the error and returns the quote anyway, with no outbox.
2. The function keeps failing for more than 24 hours. The Eventarc subscription retains messages for 86,400 s and has no dead-letter topic.

Cloud SQL is the source of truth. A daily job finds quotes that never reached BigQuery and publishes their event again. The existing function and its MERGE do the rest. A republished event that does arrive twice is harmless.

## Decisions already taken (Ramiro)

- A Cloud Run job with the API image and another command, triggered daily by Cloud Scheduler.
- It compares `quote_id` only, between Cloud SQL (`quotes`) and BigQuery (`quote_events`).
- It ignores quotes younger than 1 hour, so it does not race with normal delivery or retries.
- The window is configurable, initially 7 days.
- It republishes only the missing ids on the same topic.
- Everything is managed in Terraform.

## Proposed design

### Flow

1. Read the window from the arguments:
   - `--window-days 7` and `--min-age-minutes 60`, giving `start = now - 7 d` and `end = now - 60 min`;
   - `--max-republish` and `--dry-run`.
2. Cloud SQL: `SELECT id FROM quotes WHERE created_at >= :start AND created_at < :end`.
3. BigQuery: `SELECT quote_id FROM quote_events WHERE created_at >= @start AND created_at < @end`, with query parameters. `created_at` is the same value in both stores: the event carries it.
4. `missing = sql_ids - bq_ids`, oldest first.
5. For each missing id, up to the limit:
   - load the row from Cloud SQL;
   - build the event with the same `build_quote_created` the API uses;
   - publish it and wait for the `message_id`.
6. Log one summary line and exit:
   - code `0` when everything is consistent or all missing events were republished;
   - code `1` when the limit was reached or any publish failed, so the execution shows as failed in Cloud Run.

### a. Service account of the job: its own (recommended)

**Recommendation:** a new `quotes-reconcile` account.

Extending `quotes-runtime` would give the public API read access to BigQuery, which it does not need, and would make the API's permissions harder to reason about.

| Role | Scope | Why |
|---|---|---|
| `roles/cloudsql.client` | project (no narrower scope) | connect through the built-in Cloud SQL connection |
| `roles/secretmanager.secretAccessor` | secret `db_password` only | database password |
| `roles/bigquery.jobUser` | project (jobs only exist at project level) | run the query |
| `roles/bigquery.dataViewer` | table `quote_events` only | read `quote_id` and `created_at` |
| `roles/pubsub.publisher` | topic `quote-events` only | republish |

- No `roles/aiplatform.user`: the job does not call Gemini.
- No write access to BigQuery: the function remains the only writer.

The deployer also needs two grants:
- `roles/run.developer` on the new job, so CD can update its image;
- `roles/iam.serviceAccountUser` on `quotes-reconcile`.

The Cloud Run docs list actAs on the service identity for deployments. The page read states it explicitly for services, not for jobs, so the grant is included to match what already works for `quotes-runtime`.

### b. How Cloud Scheduler runs the job (verified)

From the Cloud Run docs page "Execute jobs on a schedule" and the Cloud Scheduler page "Use authentication with HTTP targets":
- **Target:** an HTTP target with `POST https://run.googleapis.com/v2/projects/PROJECT_ID/locations/REGION/jobs/JOB:run`, body `{}`.
- **Token:** an **OAuth** token, not OIDC. Google APIs on `*.googleapis.com` expect OAuth.
- **Role:** `roles/run.invoker` ("Can invoke Cloud Run services, instances and execute Cloud Run jobs"; includes `run.jobs.run`).
  - **Recommendation:** grant it on **the job only**, to a dedicated `quotes-scheduler` account.
  - `run.jobs.runWithOverrides` is not needed: the scheduler sends no overrides.
- **No setup for the Cloud Scheduler service agent:** it gets its role automatically for projects that enabled the API after March 2019.
- **Not the service agent itself:** the docs say not to use it as the token identity.
- **Alternative:** let the scheduler use `quotes-reconcile` itself, with `run.invoker` on its own job. This saves one account, but the job's identity could then start itself. A separate account keeps "who may start it" and "what it may touch" apart, the same pattern as the function's trigger account.

### c. Schedule

**Recommendation:** `0 4 * * *` with `time_zone = "America/Argentina/Buenos_Aires"`, once a day at 04:00 Argentina time.
- At that hour there is little traffic, and the previous day's quotes are well past the 1-hour margin.
- The docs recommend UTC to avoid daylight-saving problems, but Argentina has no DST, so local time reads better in the logs and in the console.
- The scheduler default is UTC. Equivalent in UTC: `0 7 * * *`.

### d. Limit and logging

**Recommendation:** `--max-republish 500` per run.
- **Why a limit:** a large gap (a function down for days, or a wrong window) should not flood the topic and the serialized function, which processes one event at a time.
- **When the limit is hit:** the run publishes the 500 oldest, logs the remaining count and exits `1`. The next run continues.
- **Summary line** (one JSON line), with:
  - `window_start`, `window_end`;
  - `sql_count`, `bq_count`, `missing_count`;
  - `republished`, `failed`;
  - `limit_reached`, `dry_run`.
- **One line per republished id:** `quote event republished` with `quote_id` and `message_id`, or `quote event republish failed` with `quote_id` and the error. Ids are UUIDs with no personal data, and at most 500 lines per run.

### e. Report-only mode

**Recommendation:** a `--dry-run` flag.
- It runs both queries and logs the summary, plus `quote event missing` for each id. It publishes nothing and exits `0`.
- The scheduled job runs without the flag.
- Manual executions can add it as an override:
  `gcloud run jobs execute quotes-reconcile --args=...,--dry-run`
  The person running it needs `run.jobs.runWithOverrides`, which an Owner has.

### f. Test (needs Ramiro's authorization)

1. **Pick an old row.** Choose one quote created more than 1 hour ago that exists in both stores. Record its `quote_id`.
2. **Delete it from BigQuery** (authorized by Ramiro):
   `DELETE FROM quotes_lab.quote_events WHERE quote_id = '<id>'`
   - Confirm `row_count = 0`.
   - Restriction: the delete cannot happen within roughly 30 minutes of the row's insertion, because of the streaming buffer. Not relevant here: MERGE is DML, not streaming. To be confirmed during implementation.
3. **Report only.** Run the job manually with `--dry-run`. Expected: `missing_count = 1` and `quote event missing` with that id. Nothing is published.
4. **Real run.** Run the job manually without the flag. Expected:
   - in the job: `republished = 1` and exit code 0;
   - in the function: `quote event stored` for that id.
5. **Check.** `row_count = 1` for that id.
6. **Idempotence.** Run the job again. Expected: `missing_count = 0`.

### g. Costs and expected Terraform plan

Costs, from the official pricing pages (2026-12-18):

| Item | Price and free tier | Lab usage |
|---|---|---|
| Cloud Scheduler | US$0.10 per job per 31 days. 3 jobs per month free **per billing account**. Executions are not billed. | 1 job: free, unless the billing account already has 3 others. |
| Cloud Run job | Instance-based billing, minimum 1 minute per instance. Free tier for jobs: 240,000 vCPU-seconds and 450,000 GiB-seconds per month per billing account. After that, US$0.000018 per vCPU-second and US$0.000002 per GiB-second (us-central1). | About 60 vCPU-s and 30 GiB-s per day: free. |
| BigQuery query | US$6.25 per TiB, with the first TiB per month free. Minimum 10 MB per query and per referenced table. | About 300 MB per month: free. |
| Pub/Sub | US$40 per TiB, with 10 GiB per month free. | Only missing events: free. |
| Cloud SQL | Already running. Its cost does not change. | — |

Expected plan: **`Plan: 14 to add, 0 to change, 0 to destroy.`**
- API `cloudscheduler.googleapis.com`;
- account `quotes-reconcile` and its 5 grants;
- job `quotes-reconcile`;
- account `quotes-scheduler`;
- `run.invoker` on the job for `quotes-scheduler`;
- the Cloud Scheduler job;
- the deployer's `run.developer` on the new job;
- the deployer's actAs on `quotes-reconcile`.

Changes outside Terraform:
- `deploy.yml` adds `quotes-reconcile` to the loop that updates job images. See the lesson in ND-008: deploying infrastructure is not deploying code.
- A new runtime dependency (below).

## New concepts

- **Reconciliation against the source of truth.** Instead of guaranteeing delivery (outbox, dead-letter topic), a periodic job detects gaps and repairs them. It accepts a delay of up to about a day.
- **At-least-once delivery plus an idempotent consumer.** These make republishing safe: a duplicate costs one MERGE and changes nothing.
- **OAuth versus OIDC tokens in Cloud Scheduler.** OAuth is used for Google APIs (`run.googleapis.com`); OIDC is used for your own HTTPS endpoints.
- **Triggering a job through the Cloud Run Admin API.** The scheduler calls `jobs/JOB:run`; the job's own URL is never called.

## Most likely permission problems

1. **CD fails to update the new job's image** because the deployer lacks `run.developer` on it or actAs on `quotes-reconcile`. Both are in the plan; check this first if `gcloud run jobs update` fails.
2. **The job is missing from `deploy.yml`.** It then keeps the image it was created with: the PR #4 lesson again.
3. **BigQuery `Access Denied` on the query.** Table-level `dataViewer` plus project `jobUser` should be enough, but the exact permissions DML and queries need on a table were not found in the docs read for 5.2. If it fails, paste the error before widening anything.
4. **Scheduler `PERMISSION_DENIED` (403).** Usually `run.invoker` is missing on the job, or Terraform is not allowed to attach `quotes-scheduler`. An Owner creating the account gets actAs automatically.
5. **Cloud SQL connection refused:** the job definition is missing `cloudsql.client` or the Cloud SQL volume. Copy it from the existing jobs.

## Open decision

- **`google-cloud-bigquery` in the runtime image.** It is currently a dev dependency (used only by `scripts/batch_quotes.py`). The job needs it at runtime, which makes the API image bigger.
  - **Recommendation:** move it to the main dependencies.
  - **Alternative:** call the BigQuery REST API with `google-auth`. This avoids the dependency but means hand-written request code.
