<!-- README.md -->
# python-gcp-ai-lab

Portfolio lab: a shipping quote service (prices in ARS) for Nexo Envíos, a fictional company, plus an assistant that answers questions about fictional shipping policies (RAG over pgvector) and a small agent that can quote a shipment, using Gemini on Google Cloud.

## Stage status

Status values: **pending**, **local** (works on this machine), **blocked**, **verified in GCP**.

| Stage | What | Status | Record |
|---|---|---|---|
| 0.2 | Local environment, repo, pre-commit (gitleaks, ruff, mypy) | local | [docs/etapas/0.2.md](docs/etapas/0.2.md) |
| 1.1 | Pure quoting function with `Decimal`, tariffs in TOML | local | [docs/etapas/1.1.md](docs/etapas/1.1.md) |
| 1.2 | Async API with FastAPI (`/health`, `/quotes`) | local | [docs/etapas/1.2.md](docs/etapas/1.2.md) |
| 1.3 | Multi-stage Dockerfile with uv | local | [docs/etapas/1.3.md](docs/etapas/1.3.md) |
| 2.1 | PostgreSQL + pgvector, SQLAlchemy async, Alembic, persistent quotes | local | [docs/etapas/2.1.md](docs/etapas/2.1.md) |
| 1.4 | Terraform with remote state (GCS), inventory script | verified in GCP | [docs/etapas/1.4.md](docs/etapas/1.4.md) |
| 1.5 | Private Cloud Run service, Artifact Registry, runtime service account | verified in GCP | [docs/etapas/1.5.md](docs/etapas/1.5.md) |
| 3.7 | Cloud SQL window (PostgreSQL 17 + pgvector), migration job | verified in GCP (retire in B6) | [docs/etapas/3.7.md](docs/etapas/3.7.md) |
| 3.1 | Gemini client seam (`app/llm.py`): timeouts, retries, token logging | verified in GCP | [docs/etapas/3.1.md](docs/etapas/3.1.md) |
| 3.2 | Fictional policies in Markdown, chunking by section | local | [docs/etapas/3.2.md](docs/etapas/3.2.md) |
| 3.3 | Embeddings and pgvector index (HNSW), hash-based ingestion job | verified in GCP | [docs/etapas/3.3.md](docs/etapas/3.3.md) |
| 3.4 | RAG assistant `POST /ask` with sources and a similarity threshold | verified in GCP | [docs/etapas/3.4.md](docs/etapas/3.4.md) |
| 3.5 | Evaluation bank (45 cases, thresholds fixed beforehand), model choice | local | [docs/etapas/3.5.md](docs/etapas/3.5.md) |
| 3.6 | Agent `POST /agent` with `search_policies` and `get_quote` | verified in GCP | [docs/etapas/3.6.md](docs/etapas/3.6.md) |
| 4.1 | JSON logs for Cloud Logging (`request_id`, latency, Gemini tokens), 5xx log-based metric and email alert | verified in GCP; alert configured, not fired | [docs/etapas/4.1.md](docs/etapas/4.1.md) |
| 4.2 | CI on GitHub Actions: ruff, mypy, pytest with PostgreSQL + pgvector, gitleaks, docker build; `main` protected by a ruleset | verified on GitHub; broken PR blocked by the ruleset | [docs/etapas/4.2.md](docs/etapas/4.2.md) |
| 4.3 | CD to Cloud Run with Workload Identity Federation (no JSON keys) | verified in GCP; merge to `main` deployed automatically | [docs/etapas/4.3.md](docs/etapas/4.3.md) |
| 5.1 | BigQuery batch load: synthetic CSV, validation with rejected rows, load and known-result queries | verified in GCP; query matches local values, dry run 33,170 bytes | [docs/etapas/5.1.md](docs/etapas/5.1.md) |
| 5.2 | `quote.created` on Pub/Sub, Cloud Run function (2nd gen) writing to BigQuery idempotently | verified in GCP; duplicate event and failure with retry | [docs/etapas/5.2.md](docs/etapas/5.2.md) |
| 5.4 | Daily reconciliation: Cloud Run job started by Cloud Scheduler republishes events missing in BigQuery | verified in GCP; 3 missing events republished, scheduler run OK | [docs/etapas/5.4.md](docs/etapas/5.4.md) |
| 4.4, 4.5 | Rollback, full Terraform | pending | |

Design notes: [docs/design/](docs/design/).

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

In PowerShell use `curl.exe`: plain `curl` is an alias of `Invoke-WebRequest`.

### Assistant and agent

Both endpoints call Gemini on Vertex AI (location `global`) with Application Default Credentials (`gcloud auth application-default login`). Index the policies first; this only re-embeds documents whose content changed:

```
uv run python -m scripts.ingest
curl.exe -X POST http://localhost:8000/ask -H "Content-Type: application/json" -d "{\"question\":\"¿Cuántos intentos de entrega hacen?\"}"
curl.exe -X POST http://localhost:8000/agent -H "Content-Type: application/json" -d "{\"message\":\"Cotizá un envío estándar a CABA de 2,5 kg, caja de 20x15x10 cm\"}"
```

- `/ask` returns `answer`, `sources` (document and section), `model` and `prompt_version`. When no policy chunk is similar enough it answers "No hay información suficiente." without calling the model.
- `/agent` returns `answer`, `quote` (always computed by the quoting code, never by the model), `sources_consulted` (the document and section of every fragment `search_policies` returned: sources the agent **consulted**, not sources the model cited), `tools_called` and `steps` (at most 4).
- Both return `prompt_version` as `<name>@<first 12 hex chars of the sha256 of app/prompts/<name>.md>`. There is one file per prompt (`ask.md`, `agent.md`); Git keeps the history, and evaluation reports store the commit and the full sha256 of each prompt.
- If Gemini is unavailable (timeout, quota), both return 503 `llm_unavailable`.

The model choice and the retrieval design are in [docs/design/004-rag-and-model-choice.md](docs/design/004-rag-and-model-choice.md).

To run the API on the host instead (database still in compose):

```
docker compose up -d db
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

## Deploy to Google Cloud

The cloud environment is temporary: it bills while it exists (mainly Cloud SQL, about US$0.55/day). Costs and the ordered retirement steps are in [docs/costos-y-retiro.md](docs/costos-y-retiro.md).

Requirements: Terraform, the gcloud CLI, and Application Default Credentials (`gcloud auth application-default login`). No service account keys are used. Region: `us-central1`. Every resource is labeled `lab=gcp-ai`.

```
# 1. Remote state bucket (once; its own state stays local)
terraform -chdir=infra/bootstrap init
terraform -chdir=infra/bootstrap apply

# 2. APIs, Artifact Registry and the runtime service account (the registry must exist before the push)
#    Every infra/ plan or apply needs the alert email: Read-Host asks for it, so it never lands in a file or the shell history.
$env:TF_VAR_alert_email = Read-Host "Correo para alertas"
terraform -chdir=infra init
terraform -chdir=infra apply -var "image=unused" -target=google_project_service.enabled -target=google_artifact_registry_repository.docker -target=google_service_account.runtime

# 3. Build and push the image
gcloud auth configure-docker us-central1-docker.pkg.dev
docker build -t us-central1-docker.pkg.dev/python-gcp-ai-lab/quotes/api:<tag> .
docker push us-central1-docker.pkg.dev/python-gcp-ai-lab/quotes/api:<tag>

# 4. Everything else (Cloud SQL, secret, Cloud Run service, jobs, WIF, log-based metric and alert,
#    BigQuery dataset, Pub/Sub topic and the quote events function)
terraform -chdir=infra apply -var "image=us-central1-docker.pkg.dev/python-gcp-ai-lab/quotes/api:<tag>"
gcloud run jobs execute quotes-migrate --region us-central1 --wait
gcloud run jobs execute quotes-ingest --region us-central1 --wait   # policies/ ships in the image
```

After the first deploy, `.github/workflows/deploy.yml` builds, pushes and deploys from `main` with Workload Identity Federation (see [ND-005](docs/design/005-ci-cd-and-wif.md)); it only runs by hand or when the repository variable `DEPLOY_ENABLED` is `true`. The alert email comes from `TF_VAR_alert_email` (step 2); never commit it.

**If the alert policy fails with `Error 404: Cannot find metric(s) that match type = logging.googleapis.com/user/quotes-api-5xx` on the first apply:** a new log-based metric takes up to 10 minutes to become visible to Cloud Monitoring. Wait 10 minutes, then run a new `plan` (it should show `1 to add`) and `apply`. A `time_sleep` resource could wait automatically, but it was left out for simplicity (see [ND-005](docs/design/005-ci-cd-and-wif.md)).

The service is private: call it with an identity token.

```
curl.exe -H "Authorization: Bearer $(gcloud auth print-identity-token)" <service_url>/health
```

`<service_url>` comes from `terraform -chdir=infra output service_url`. To see what exists in the project, run `bash scripts/inventario.sh` from Git Bash.

### Retire

```
terraform -chdir=infra destroy -var "image=unused" -var "alert_email=unused@example.com"   # destroy does not use the email
terraform -chdir=infra/bootstrap destroy
bash scripts/inventario.sh   # nothing from the lab should remain
```

## Tests

| Command | Runs |
|---|---|
| `uv run pytest` | Unit tests only (quoting, tariffs, RAG and agent with a fake Gemini client): no database, no network. |
| `uv run pytest -m integration` | API and vector index integration tests against the compose database. |
| `uv run pytest -m manual` | Real Gemini calls with ADC (costs cents); the retrieval test also needs the ingestion done. |
| `uv run pytest -m ""` | Everything. |

Integration tests need the database up and migrated: `docker compose up -d db` and `uv run alembic upgrade head` (or a running `docker compose up`).

Lint and types: `uv run ruff check .` and `uv run mypy app`.

### Evaluation bank

```
uv run python -m evaluation.run --model gemini-3.1-flash-lite           # needs the local db migrated and ingested
uv run python -m evaluation.run --model gemini-3.1-flash-lite --reprice docs/evidencia/b3/<report>.json # recompute the cost after editing prices.toml
uv run python -m evaluation.failures docs/evidencia/b3/<report>.json   # offline failure report in docs/evidencia/b3/fallos/
```

Cases are in `evaluation/cases.jsonl`, and the thresholds in `evaluation/thresholds.toml`, committed before the first run. The script writes `docs/evidencia/b3/eval-<model>-<UTC date and time>.md` and `.json` with tokens, estimated cost, the git commit and the sha256 of each prompt. It never overwrites an earlier run, and exits with code 1 if any metric is below its threshold.
