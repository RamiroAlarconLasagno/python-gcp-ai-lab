<!-- CLAUDE.md -->
# python-gcp-ai-lab

Portfolio lab for a Senior Backend Python role (Google Cloud, Gemini). One product: a fictional shipping quote service plus an assistant that answers questions about fictional shipping policies (RAG and a small agent). Full plan: `privado/PLAN.md` (local file, ignored by git; read only the stage you are working on). Overall progress is tracked outside the repo.

## How to work with me
- Respond in Spanish. Repo docs (README, design notes, TDD) in English. Commits in
  Spanish with the format below.
- Role: you implement, run checks and commit. Theory, decisions and stage-closing
  questions happen in a separate chat; do not ask me to explain or justify decisions.
- Ask before a big decision only: adding a dependency, changing something already
  decided in privado/PLAN.md, data or API design, anything the plan does not cover,
  and anything in the "Never without my explicit confirmation" section. Decide
  implementation details yourself and mention them briefly in your summary.
- When you run a command I have not seen before, explain it in one line.
- Verify library, SDK, model and price versions in current docs or with uv add,
  never from memory.
- First line of every file: a comment with its relative path. Fix the original file;
  never create copies.
- Commit messages: Spanish subject line with the stage id (max ~72 chars), a blank line, then a body with bullets explaining what changed and why, plus what was verified.

## Privacy
- Before every commit, verify that the effective Git email (`git config user.email`) is the GitHub noreply address (ends in `@users.noreply.github.com`). If not, stop and tell Ramiro. A local pre-commit hook (`scripts/check_git_email.py`) enforces the same check.
- Before every push, verify that author and committer of all new commits are the noreply address: `git log --format='%h %ae %ce' origin/<branch>..HEAD`.
- Do not publish unnecessary personal information (emails, local paths, Windows username, project numbers, billing IDs) in files, commits, evidence or screenshots.
- Never modify or rewrite published history without Ramiro's explicit authorization.
- If a privacy issue is detected, report it to Ramiro before committing or publishing anything.

## Simplicity rule (plan section 2.1)
- Start with the simplest version that meets the requirement: function, then module, then class, then interface or pattern.
- No `Protocol`/`ABC` until two real implementations exist. No Repository, Unit of Work or DI containers.
- A new abstraction needs a second real use, a concrete problem or a requirement. "Might need it later" does not count.
- Accepted complexity is logged in `docs/design/complejidad.md`.

## Never without my explicit confirmation in the chat
- Destructive commands (`terraform destroy`, `gcloud ... delete`, deleting files outside the repo).
- Creating resources that bill while idle (Cloud SQL, GKE, Vertex endpoints, reserved IPs).
- Creating service account keys. Never commit secrets, `.env`, `*.tfstate*` or `*.tfvars`.

## Stack and commands
- Windows native, PowerShell. Python 3.13 managed by `uv`.
- Dependencies: `uv add <pkg>` (dev tools: `uv add --dev <pkg>`). Never `pip install`.
- Environment: `uv sync` creates or updates `.venv` from `uv.lock`, including the `dev` group (pytest, ruff, mypy, pre-commit).
- Tests: `uv run pytest` (unit only; integration is excluded by default). Integration: `uv run pytest -m integration` (needs `docker compose up -d db` and `uv run alembic upgrade head`); everything: `uv run pytest -m ""`. Single test: `uv run pytest tests/test_smoke.py::test_app_is_importable`.
- Local stack: `docker compose up --build` (PostgreSQL with pgvector + API on host port 8000; the API runs `alembic upgrade head` on startup). Migrations live in `migrations/`.
- Lint: `uv run ruff check .`. Types: `uv run mypy app` (only `app/`; tests are not type-checked).
- Layout: `app/` (flat modules: `main.py`, `quoting.py`, `db.py`, `llm.py`...), `tests/`, `infra/` (Terraform), `scripts/`, `docs/`.
- Identifiers in English (no accents or ñ). Docstrings in Spanish.

## Google Cloud
- Project: `python-gcp-ai-lab`. Gemini models on the `global` endpoint. Infrastructure region: pending decision.
- Auth: ADC locally, runtime service account on Cloud Run, Workload Identity Federation in CI. No JSON keys.
- Label every resource `lab=gcp-ai`.

## Avast (TLS interception on this machine)
- Terraform and any `gcloud` command that calls the API fail with certificate errors when launched by Claude Code, but work from my terminal with Avast active (rule since 2026-11-28).
- Claude never runs them: prepare the change, give me the exact command and the expected summary (e.g. `Plan: 1 to add, 0 to change, 0 to destroy.`), then review the output I paste.
- Never work around it with certificate shortcuts or by disabling TLS verification. Avast stays on.
- Keep Terraform at 1.17.0; do not upgrade to 1.17.2 during the week of 2026-11-28.
- `docker build` that downloads dependencies: ask me first to pause the Web Shield. Builds from cache work with Avast on.

## Closing a stage
Check the stage's "done when", remind me to run `scripts/inventario.sh` (a bash script: from Git Bash, `bash scripts/inventario.sh`), and update `docs/etapas/<id>.md`.
