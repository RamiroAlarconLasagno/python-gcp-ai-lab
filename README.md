<!-- README.md -->
# python-gcp-ai-lab

A portfolio lab for a senior backend Python role on Google Cloud. It runs a shipping quote service (prices in ARS) for Nexo Envíos, a fictional company. Next to it, an assistant answers questions about fictional shipping policies with RAG over pgvector, and a small agent can quote a shipment, all using Gemini on Vertex AI.

The goal is not a product. It is a small but complete system, built one stage at a time, where every piece is verified and documented:
- design notes (`docs/design/`) explain each decision and the alternatives;
- stage records (`docs/etapas/`, in Spanish) keep the commands, the expected and actual outputs, and the incidents.

**Status: infrastructure retired on 2026-12-19 (stage B6).**
- Everything ran on Google Cloud in `us-central1` while it was being verified.
- Then Terraform destroyed it to stop billing: 76 resources plus the state bucket. A final inventory found no resources left.
- The code, the Terraform and the evidence stay in this repository. [Deploy from scratch](#deploy-from-scratch) recreates the whole environment, including the lessons from the retirement.

## Architecture

```mermaid
flowchart LR
    client([Client with an identity token])

    subgraph gh[GitHub]
        ci[CI: ruff, mypy, pytest with PostgreSQL, gitleaks, docker build]
        cd[CD workflow]
    end

    subgraph gcp[Google Cloud: us-central1]
        wif[Workload Identity Federation]
        ar[(Artifact Registry)]
        api[Cloud Run service quotes-api<br/>FastAPI: /quotes, /ask, /agent]
        jobs[Cloud Run jobs<br/>migrate, ingest, reconcile]
        sql[(Cloud SQL PostgreSQL 17<br/>quotes + pgvector chunks)]
        gemini[Gemini on Vertex AI<br/>generation + embeddings]
        topic[[Pub/Sub topic quote-events]]
        fn[Cloud Run function 2nd gen<br/>idempotent MERGE]
        bq[(BigQuery quotes_lab<br/>quote_events, batch_quotes)]
        sched[Cloud Scheduler<br/>daily 04:00]
        logs[Cloud Logging + 5xx alert]
    end

    client --> api
    api --> sql
    api --> gemini
    api -- quote.created --> topic
    topic -- Eventarc, retries --> fn
    fn --> bq
    sched -- OAuth: jobs/quotes-reconcile:run --> jobs
    jobs -- compare quote_id --> sql
    jobs -- compare quote_id --> bq
    jobs -- republish missing --> topic
    api --> logs
    ci --> cd
    cd -- OIDC token, no keys --> wif
    wif --> ar
    wif --> api
    wif --> jobs
```

- **Quotes:** `POST /quotes` computes the price with a pure function using `Decimal` and saves the quote in Cloud SQL. It then publishes `quote.created` and waits for Pub/Sub to confirm. If the publish fails, the API logs it and still returns the quote.
- **Assistant and agent:**
  - `POST /ask` answers from the policy chunks most similar to the question (pgvector, HNSW), or says there is not enough information.
  - `POST /agent` can search the policies and compute a quote. The quote always comes from the quoting code, never from the model.
- **Analytics:**
  - A 2nd gen function writes each event to BigQuery with a `MERGE` by `quote_id`, so a repeated event leaves one row.
  - If BigQuery fails, the function raises and Eventarc retries for up to 24 hours.
  - A daily Cloud Run job, started by Cloud Scheduler, finds quotes in Cloud SQL with no row in BigQuery and republishes them.
- **Delivery:**
  - GitHub Actions runs CI on every pull request, and `main` is protected by a ruleset.
  - CD builds the image and deploys the service and the three jobs. It uses Workload Identity Federation, with no service account keys.
- **Identity:**
  - Every workload has its own service account with the narrowest roles available. Grants are on the topic, the table or the job when IAM allows it.
  - Every resource carries the label `lab=gcp-ai`, except Cloud Scheduler jobs, which have no labels.

## Try it

Manual checks run before the retirement.

### Locally (docker compose)

Start the stack with `docker compose up --build` (recommended: it rebuilds the image from the current code) and open <http://localhost:8000/docs>. The manual checks below were run after `docker compose up -d`, which starts the stack in the background and only builds the image if it does not exist yet.

- **`POST /quotes`:**
  - A standard shipment (AMBA, 2.5 kg, 20×15×10 cm) costs 12800.00 ARS, 4 days.
  - The same shipment as urgent costs 19200.00 ARS, 2 days.
  - A package over 30 billable kg returns 422 `business_rule`.
- **`GET /quotes/{id}`** returns the stored quote with its 48-hour expiry.
- **`/ask` and `/agent` need Google credentials, and the compose container has no Application Default Credentials:**
  - **Observed:** `/ask` returned 500 (`DefaultCredentialsError`).
  - **Expected, not tested:** `/agent` fails the same way, for the same reason.
  - This is a known limitation of the local setup; use Cloud Run for these endpoints.

### On Cloud Run (private service)

Open an authenticated local proxy to the service, then use <http://127.0.0.1:8081/docs>:

```
gcloud run services proxy quotes-api --region us-central1 --port 8081
```

- **`/ask`:**
  - It answers with the policy documents it used as sources.
  - It replies "No hay información suficiente." when the policies do not cover the question.
  - It refuses to reveal its prompt.
- **`/agent`:**
  - It quotes through the `get_quote` tool and asks for missing data.
  - It ignores a price imposed by the user.
  - It answers policy questions and lists `sources_consulted`.
- **Analytics:** a quote created in `/docs` appears in BigQuery (`quote_events`) about 4 seconds later, with the same id and total.
- **Private access:** calling the service URL directly, without a token, returns 403.

The infrastructure is retired after verification. These steps can be repeated by recreating it: see [Deploy from scratch](#deploy-from-scratch).

### Screenshots (historical)

Captured during verification, before the retirement on 2026-12-19. The service is no longer running.

**The API's five endpoints** in Swagger UI:

![Swagger UI listing /health, /quotes, /quotes/{quote_id}, /ask and /agent](docs/guias/02-api-ia/imagenes/01-swagger.webp)

**The agent ignores a price imposed by the user.** It calls `get_quote` and returns 12800.00 ARS, the price computed by the quoting code (the request and the answer are in Spanish, the language of the fictional company):

![POST /agent response on Cloud Run with tools_called get_quote and total 12800.00](docs/guias/02-api-ia/imagenes/04-agente.webp)

**The final pull request,** with the eight required CI checks passing:

![Pull request #6 ready to merge with eight required checks passing](docs/guias/05-retiro/imagenes/01-pr-final.webp)

More screenshots, with notes in Spanish, are in the [illustrated guides](docs/guias/README.md): API and assistant, CI/CD and observability, data processing and retirement.

## Key decisions

| Note | Decision |
|---|---|
| [ND-001](docs/design/001-pure-quoting-async-api.md) | Pure quoting function with `Decimal` and tariffs in TOML, behind an async FastAPI API. |
| [ND-002](docs/design/002-cloud-sql.md) | Cloud SQL for PostgreSQL (with pgvector) as the cloud database. It is reached only through the built-in, IAM-checked connection. |
| [ND-003](docs/design/003-terraform.md) | All cloud infrastructure in Terraform, with remote state in GCS. |
| [ND-004](docs/design/004-rag-and-model-choice.md) | RAG over pgvector, and the choice of generation model through an evaluation bank with thresholds fixed beforehand. |
| [ND-005](docs/design/005-ci-cd-and-wif.md) | CI/CD on GitHub Actions with Workload Identity Federation (no JSON keys). |
| [ND-008](docs/design/008-quote-events-pubsub-function.md) | `quote.created` on Pub/Sub, a serialized 2nd gen function and an idempotent `MERGE` into BigQuery. |
| [ND-009](docs/design/009-reconciliation-job.md) | Daily one-way reconciliation from Cloud SQL to BigQuery instead of an outbox or a dead-letter topic. |

Accepted complexity, and when it could go away, is logged in [docs/design/complejidad.md](docs/design/complejidad.md). (ND-006 and ND-007 were reserved for stages 4.5 and 5.3, which were not done.)

## Evidence by stage

Status values:
- **local:** works on this machine;
- **verified in GCP** or **verified on GitHub:** checked in the real environment, with the evidence in the stage record. The GCP resources no longer exist (retired in B6); the records keep the evidence.

| Stage | What | Status | Record |
|---|---|---|---|
| 0.2 | Local environment, repo, pre-commit (gitleaks, ruff, mypy) | local | [0.2](docs/etapas/0.2.md) |
| 1.1 | Pure quoting function with `Decimal`, tariffs in TOML | local | [1.1](docs/etapas/1.1.md) |
| 1.2 | Async API with FastAPI (`/health`, `/quotes`) | local | [1.2](docs/etapas/1.2.md) |
| 1.3 | Multi-stage Dockerfile with uv | local | [1.3](docs/etapas/1.3.md) |
| 1.4 | Terraform with remote state (GCS), inventory script | verified in GCP | [1.4](docs/etapas/1.4.md) |
| 1.5 | Private Cloud Run service, Artifact Registry, runtime service account | verified in GCP | [1.5](docs/etapas/1.5.md) |
| 2.1 | PostgreSQL + pgvector, SQLAlchemy async, Alembic, persistent quotes | local | [2.1](docs/etapas/2.1.md) |
| 3.1 | Gemini client seam (`app/llm.py`): timeouts, retries, token logging | verified in GCP | [3.1](docs/etapas/3.1.md) |
| 3.2 | Fictional policies in Markdown, chunking by section | local | [3.2](docs/etapas/3.2.md) |
| 3.3 | Embeddings and pgvector index (HNSW), hash-based ingestion job | verified in GCP | [3.3](docs/etapas/3.3.md) |
| 3.4 | RAG assistant `POST /ask` with sources and a similarity threshold | verified in GCP | [3.4](docs/etapas/3.4.md) |
| 3.5 | Evaluation bank (45 cases, thresholds fixed beforehand), model choice | local (calls Gemini) | [3.5](docs/etapas/3.5.md) |
| 3.6 | Agent `POST /agent` with `search_policies` and `get_quote` | verified in GCP | [3.6](docs/etapas/3.6.md) |
| 3.7 | Cloud SQL (PostgreSQL 17 + pgvector), migration job | verified in GCP | [3.7](docs/etapas/3.7.md) |
| 4.1 | JSON logs for Cloud Logging (`request_id`, latency, Gemini tokens), 5xx log-based metric and email alert | verified in GCP; alert configured, not fired | [4.1](docs/etapas/4.1.md) |
| 4.2 | CI on GitHub Actions; `main` protected by a ruleset | verified on GitHub; broken PR blocked | [4.2](docs/etapas/4.2.md) |
| 4.3 | CD to Cloud Run with Workload Identity Federation | verified in GCP; merge to `main` deployed automatically | [4.3](docs/etapas/4.3.md) |
| 5.1 | BigQuery batch load: synthetic CSV, validation with rejected rows, known-result queries | verified in GCP; query matches local values, dry run 33,170 bytes | [5.1](docs/etapas/5.1.md) |
| 5.2 | `quote.created` on Pub/Sub, 2nd gen function writing to BigQuery idempotently | verified in GCP; duplicate event and failure with retry | [5.2](docs/etapas/5.2.md) |
| 5.4 | Daily reconciliation job started by Cloud Scheduler | verified in GCP; 3 missing events republished, scheduler run OK | [5.4](docs/etapas/5.4.md) |
| B6 | Final README and retirement with Terraform, with a reviewed guide and an inventory that tells a failed query from an empty one | retired in GCP on 2026-12-19; 76 + 1 resources destroyed, final inventory empty; billing check pending | [b6](docs/etapas/b6.md), [guide](docs/etapas/b6-retiro.md) |

Other evidence lives in `docs/evidencia/`: evaluation reports and failure reports for B3, inventories, and the B4 security review. Screenshots of the verified environment are collected in the [illustrated guides](docs/guias/README.md) (in Spanish).

## Costs

- **Cloud SQL dominated the bill.** It bills while it exists, even when idle: about US$0.55 per day (`db-f1-micro`, 10 GiB SSD, public IP).
- **Everything else stayed within free tiers** at lab traffic, according to the pricing pages checked at each stage: Cloud Run (service, jobs and function), Pub/Sub, BigQuery queries and loads, Cloud Build, Eventarc and Cloud Scheduler (3 free jobs per billing account).
- **Gemini:** one full evaluation run cost an estimated US$0.02 (`gemini-3.1-flash-lite`) and US$0.35 (`gemini-3.5-flash`).
- **After the retirement (2026-12-19):** the only remaining charge is the objects in Cloud Storage soft delete: cents, for about 7 days, after which they expire on their own.
- **Actual total:** _to be filled in from the billing report once the full days after the retirement have been billed._

Details, sources and dates: [docs/costos-y-retiro.md](docs/costos-y-retiro.md).

## Known limitations

- **`rag-35` fails with the chosen model.** The case is a partial question: one part is answered by a policy, the other is not. `gemini-3.1-flash-lite` answers "No hay información suficiente." instead of giving the known part. `gemini-3.5-flash` passes, but costs about 20 times more per run. The case is informative, with no threshold ([3.5](docs/etapas/3.5.md)).
- **The LLM judge never produced scores.** Every judge call got `429 RESOURCE_EXHAUSTED`. Standard pay-as-you-go returns it under contention for shared capacity, not because of a fixed quota. The thresholded metrics are deterministic and all passed. Judging with another model is future work.
- **Events can be delayed, but not silently lost for long:**
  - The API publishes after the commit with no outbox, so a failed publish loses the event.
  - The function's subscription keeps messages for 24 hours and has no dead-letter topic.
  - Both gaps are repaired by the daily reconciliation (5.4), so analytics can lag by up to a day. Gaps older than its 7-day window are not repaired.
- **The reconciliation is one-way.** It adds quotes missing from BigQuery but does not detect rows that exist only in BigQuery, such as the hand-published test events.
- **The function processes one event at a time** (`max_instance_count = 1`, concurrency 1). Without that, two concurrent deliveries of the same quote could both insert. This suits lab traffic only; ND-008 lists the alternative for higher volume.
- **The 5xx alert was configured but never fired**, and email delivery was not tested.

## Future work

- **4.4 Rollback:** deploy a faulty revision on purpose, detect it and roll back to the previous Cloud Run revision.
- **5.3 GKE:** an optional minimal cluster, skipped to keep costs down.
- **Another judge model** for the evaluation bank, or provisioned capacity, to get past the 429s.
- **A dead-letter topic or an outbox,** if events had to reach BigQuery within minutes instead of a day.
- **A wider reconciliation:** two-way, or with a longer window run on demand.

## Run locally

Requirements: [uv](https://docs.astral.sh/uv/) and Docker Desktop.

```
uv sync                          # create .venv from uv.lock (includes dev tools)
copy .env.example .env           # PowerShell; local configuration (never committed)
docker compose up --build        # PostgreSQL + API; the API migrates on startup
```

The API listens on <http://localhost:8000> (container port 8080); interactive docs at `/docs`.

```
curl.exe http://localhost:8000/health
curl.exe -X POST http://localhost:8000/quotes -H "Content-Type: application/json" -d "{\"zone\":\"amba\",\"weight_kg\":2.5,\"length_cm\":20,\"width_cm\":15,\"height_cm\":10,\"mode\":\"standard\"}"
curl.exe http://localhost:8000/quotes/<id>
```

In PowerShell use `curl.exe`: plain `curl` is an alias of `Invoke-WebRequest`. Locally `QUOTE_EVENTS_TOPIC` is empty, so no events are published.

### Assistant and agent

Both endpoints call Gemini on Vertex AI (location `global`) with Application Default Credentials (`gcloud auth application-default login`). The compose container has no ADC: there `/ask` returned 500 `DefaultCredentialsError`, and `/agent` is expected to fail the same way (not tested; see [Try it](#try-it)). In the manual checks both were exercised on Cloud Run. Index the policies first; this only re-embeds documents whose content changed:

```
uv run python -m scripts.ingest
curl.exe -X POST http://localhost:8000/ask -H "Content-Type: application/json" -d "{\"question\":\"¿Cuántos intentos de entrega hacen?\"}"
curl.exe -X POST http://localhost:8000/agent -H "Content-Type: application/json" -d "{\"message\":\"Cotizá un envío estándar a CABA de 2,5 kg, caja de 20x15x10 cm\"}"
```

- **`/ask`** returns `answer`, `sources` (document and section), `model` and `prompt_version`. When no policy chunk is similar enough, it answers "No hay información suficiente." without calling the model.
- **`/agent`** returns:
  - `answer`;
  - `quote`, always computed by the quoting code;
  - `sources_consulted`, the fragments returned by `search_policies`;
  - `tools_called`;
  - `steps`, at most 4.
- **`prompt_version`** has the form `<name>@<first 12 hex chars of the sha256 of app/prompts/<name>.md>`.
- **Errors:** if Gemini is unavailable (timeout, quota), both endpoints return 503 `llm_unavailable`.

To run the API on the host instead (database still in compose):

```
docker compose up -d db
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

## Deploy from scratch

The environment bills while it exists, mainly Cloud SQL. Plan a window, verify, then retire it.

**Requirements:**
- Terraform 1.17, the gcloud CLI and Docker;
- Application Default Credentials (`gcloud auth application-default login`);
- a project with billing (the code uses `python-gcp-ai-lab`; change `project_id` in `infra/variables.tf` and `infra/bootstrap/main.tf` for another one).

No service account keys are used anywhere. Commands are for PowerShell, from the repository root.

```powershell
# 1. Remote state bucket (once; its own state stays local in infra/bootstrap/)
terraform -chdir=infra/bootstrap init
terraform -chdir=infra/bootstrap apply

# 2. APIs, Artifact Registry and the runtime service account (the registry must exist before the push).
#    Every infra/ plan or apply needs the alert email: Read-Host asks for it, so it never lands in a file or in the shell history.
$env:TF_VAR_alert_email = Read-Host "Alert email"
terraform -chdir=infra init
terraform -chdir=infra apply -var "image=unused" -target=google_project_service.enabled -target=google_artifact_registry_repository.docker -target=google_service_account.runtime

# 3. Build and push the first image
gcloud auth configure-docker us-central1-docker.pkg.dev
docker build -t us-central1-docker.pkg.dev/python-gcp-ai-lab/quotes/api:<tag> .
docker push us-central1-docker.pkg.dev/python-gcp-ai-lab/quotes/api:<tag>

# 4. Everything else: Cloud SQL, secret, Cloud Run service and jobs, WIF, metric and alert,
#    BigQuery, Pub/Sub, the function, the reconciliation job and its schedule
terraform -chdir=infra apply -var "image=us-central1-docker.pkg.dev/python-gcp-ai-lab/quotes/api:<tag>"
gcloud run jobs execute quotes-migrate --region us-central1 --wait
gcloud run jobs execute quotes-ingest --region us-central1 --wait   # policies/ ships in the image
Remove-Item Env:TF_VAR_alert_email
```

**Known waits on the first apply:**
- **Alert policy, `Error 404: Cannot find metric(s) ... logging.googleapis.com/user/quotes-api-5xx`.** A new log-based metric takes up to 10 minutes to become visible to Cloud Monitoring. Wait, run a new `plan` (it should show `1 to add`) and `apply`.
- **Eventarc trigger, Pub/Sub or Cloud Scheduler errors right after their APIs are enabled.** Their service agents take a few minutes to propagate. Wait, run a new `plan` and `apply`.
- **Cloud SQL** takes several minutes to create, and the function a few more, because Cloud Build builds its container.
- **The function's build reads its source** from a Google-managed bucket (`gcf-v2-sources-<project number>-<region>`). The build account's access is granted in Terraform with an IAM condition limited to that bucket (ND-008). The bucket is created on the first deployment and Terraform does not delete it: delete it by hand when retiring (see below).
- **`429` from a Google API during a large `plan` or `apply`** (it happened with Cloud Resource Manager during the retirement). Wait a few minutes and repeat with `-parallelism=2` (the default is 10): it is slower but stays under the limit.

**Continuous deployment (after the first apply):**
1. **Secrets.** In GitHub, under Settings → Secrets and variables → Actions:
   - `GCP_WIF_PROVIDER` = `terraform -chdir=infra output -raw workload_identity_provider`;
   - `GCP_DEPLOY_SA` = `terraform -chdir=infra output -raw deployer_service_account`.
2. **Variable.** Set the repository variable `DEPLOY_ENABLED` to `true`. Without it, the deploy workflow only runs by hand, so a push does not fail once the infrastructure is gone.
3. **Protect `main`** with a ruleset that requires the CI checks (see [4.2](docs/etapas/4.2.md)).
4. **What CD does.** Every merge to `main` builds and pushes the image, updates the three jobs, runs the migration and deploys `quotes-api`.

Terraform sets images only when it creates the service and the jobs; CD owns them afterwards. **Deploying infrastructure is not deploying code:** an apply that expects new code must be followed by a CD run (see [5.2](docs/etapas/5.2.md)).

The service is private, so call it with an identity token:

```
curl.exe -H "Authorization: Bearer $(gcloud auth print-identity-token)" <service_url>/health
```

`<service_url>` comes from `terraform -chdir=infra output service_url`. To list what exists in the project, run `bash scripts/inventario.sh` from Git Bash.

### Retire

Follow [docs/etapas/b6-retiro.md](docs/etapas/b6-retiro.md). It covers the before inventory, `terraform destroy` with a saved and reviewed plan, the Google-managed buckets Terraform does not delete, the bootstrap bucket last, the after inventory and the billing check.

Lessons from the retirement of 2026-12-19 ([b6](docs/etapas/b6.md)):
- **Run the `infra/` destroy with `-parallelism=2`.** The first plan, with the default parallelism, stopped with a `429` from Cloud Resource Manager. The plan and apply with `-parallelism=2` destroyed all 76 resources.
- **Delete `gcf-v2-sources-<project number>-<region>` by hand,** after the `infra/` destroy and before the bootstrap. It is outside Terraform, so the destroy leaves it behind. First check the project number in its name and that it only holds the function's source.
- **Destroy the bootstrap state bucket last,** only after an inventory shows that nothing else is left.

## Tests

| Command | Runs |
|---|---|
| `uv run pytest` | Unit tests only: quoting, tariffs, RAG and agent with a fake Gemini client, events, the BigQuery function and the reconciliation. No database, no network. |
| `uv run pytest -m integration` | API, vector index and reconciliation queries against the compose database. |
| `uv run pytest -m manual` | Real Gemini calls with ADC (costs cents); the retrieval test also needs the ingestion done. |
| `uv run pytest -m ""` | Everything. |

Integration tests need the database up and migrated: `docker compose up -d db` and `uv run alembic upgrade head`. CI runs unit and integration tests against PostgreSQL with pgvector.

Lint and types: `uv run ruff check .` and `uv run mypy app`.

### Evaluation bank

```
uv run python -m evaluation.run --model gemini-3.1-flash-lite           # needs the local db migrated and ingested
uv run python -m evaluation.run --model gemini-3.1-flash-lite --reprice docs/evidencia/b3/<report>.json # recompute the cost after editing prices.toml
uv run python -m evaluation.failures docs/evidencia/b3/<report>.json   # offline failure report in docs/evidencia/b3/fallos/
```

Cases are in `evaluation/cases.jsonl` and the thresholds in `evaluation/thresholds.toml`, committed before the first run. Each run writes `docs/evidencia/b3/eval-<model>-<UTC date and time>.md` and `.json` with tokens, estimated cost, the git commit and the sha256 of each prompt. It never overwrites an earlier run, and it exits with code 1 if any metric is below its threshold.
