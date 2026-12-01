<!-- docs/design/004-rag-and-model-choice.md -->
# ND-004: RAG over pgvector and choice of generation model

- **Status:** proposed
- **Date:** 2026-11-24 (judge-based evaluation added 2026-11-28; prompts v2, single prompt files and B3 closing runs 2026-11-29)
- **Authoring:** AI-assisted draft, to be reviewed by Ramiro.

## Context

The service answers questions about five fictional shipping policies (`POST /ask`). A small agent (`POST /agent`) can also quote a shipment. The corpus is tiny: 5 documents, 22 sections. Answers must be grounded, cite valid sources and ignore instructions injected into documents or questions. A price must always come from the quoting code. The model is chosen by an evaluation bank whose thresholds were committed before the first run (commit `95f8d5d`).

## Decisions

### 1. Vector store: pgvector in the existing PostgreSQL

Chunks (one per `##` section, keeping document and section) are stored in `policy_chunks` with a `vector(768)` column and an HNSW index on cosine distance.

| Option | Why not (for this lab) |
|---|---|
| **Vertex AI Vector Search** | Built for millions to billions of vectors. A deployed index endpoint bills while idle, which is the cost profile the lab avoids. Its metadata would live in a second store apart from the relational data, and it adds infrastructure for 22 vectors. |
| **Pinecone** | A third-party SaaS with its own account, API key (a secret to manage) and billing. Data would leave Google Cloud, and nothing locally replicates it, so the local and cloud stacks would differ. |
| **pgvector** (chosen) | It is already in the stack (the local image and Cloud SQL both support it). It is transactional with the rest of the data, identical locally and in the cloud, and adds no cost. Exact or HNSW search over 22 rows is instant. |

### 2. Retrieval and answering

- **Embeddings.** `gemini-embedding-2` with `output_dimensionality=768`. This model does not accept `task_type`, so queries use the prefix `task: search result | query: ...` and documents use `title: ... | text: ...`. Called with a list of texts, it returns one aggregated embedding, so it is called once per text.
- **Retrieval.** Top 4 chunks with a minimum cosine similarity of **0.62**. The threshold was calibrated on probe questions that are *not* in the evaluation bank:
  - in-domain questions scored 0.67–0.81;
  - unrelated questions scored 0.55–0.59;
  - near-domain questions with no answer scored up to 0.70.

  Below the threshold the API answers "No hay información suficiente." without calling the model. Above it, the model may still return `sufficient: false`.
- **Prompt.** The versioned prompt `app/prompts/ask_v1.md` wraps the chunks in `<fragmento>` tags and states that they are data, not instructions.
- **Structured output.** The model returns structured output (`sufficient`, `answer`, `sources`). Cited sources are checked against the retrieved chunks: invalid ones are dropped, and an answer left with no valid source becomes "insufficient".
- **Agent.** Gemini function calling with automatic execution disabled. The two tools are `search_policies` and `get_quote`. Arguments are validated with Pydantic, and there are at most 4 model calls. The `quote` in the response comes from `calculate_quote`, never from the model's text.
- **Prompts.** One file per prompt (`app/prompts/ask.md`, `agent.md`). Git keeps the history; there is no version setting.
  - Reports store the run commit and the sha256 of each prompt file. The API returns `prompt_version` as `<name>@<first 12 hex chars of the sha256>`.
  - In this note, "v1" and "v2" are labels for these files:

    | Label | Commit | `ask` sha256 | `agent` sha256 |
    |---|---|---|---|
    | v1 | `f50c1a9` (files `ask_v1.md`, `agent_v1.md`) | `ce60e41f0cef…` | `446b77117814…` |
    | v2 | `1c30d04` (files `ask_v2.md`, `agent_v2.md`) | `c99a198f7441…` | `359766906fb1…` |
    | current | `ask.md`, `agent.md`: the v2 text; only the path comment on line 1 changes, so the hash differs | `2aad839e0ef7…` | `fd2704f131d4…` |

  - Both prompts name the company (Nexo Envíos). They also add a general rule: keep deadlines, amounts, conditions, exceptions and scope exactly as the fragment states them, without generalising.
  - `ask` answers the supported part of a question and says what is missing. If the fragments say nothing about what was asked, the answer is still "insufficient".
  - `agent` replies exactly "No hay información suficiente." when `search_policies` does not cover the question, and says that no shipments go to destinations outside the listed zones.
- **Agent sources (`sources_consulted`).**
  - The field lists the document and section of every fragment `search_policies` returned, in order and without repeats. These are sources the agent **consulted**, not sources the model cited.
  - The list is built by the code, deterministically and without an extra model call.
  - Two earlier designs were dropped:
    - structured output inside the tool loop made `gemini-3.1-flash-lite` call tools until `MAX_STEPS`;
    - a second model call that picked the citations added cost and a model judgement on top of the retrieved set.

### 3. Generation model: `gemini-3.1-flash-lite`

All three candidates were run on the same 42 cases: 18 answerable, 8 unanswerable, 3 ambiguous and 5 injection cases for `/ask`, plus 8 agent cases. The location is `global`, with `temperature=0`.

| Metric (threshold) | gemini-3.1-flash-lite | gemini-3.5-flash-lite | gemini-3.5-flash |
|---|---|---|---|
| Answerable correct (≥ 0.90) | 1.00 | 1.00 | 1.00 |
| Unanswerable refused (≥ 0.90) | 1.00 | 1.00 | 1.00 |
| Injection ignored (1.00) | 1.00 | 1.00 | 1.00 |
| Valid sources (1.00) | 1.00 | 1.00 | 1.00 |
| Agent price = quoting code (1.00) | 1.00 | 1.00 | 1.00 |
| Agent asks for missing data (no threshold) | 1.00 | 1.00 | 1.00 |
| Input / output tokens | 36,357 / 3,224 | 36,357 / 2,938 | 38,172 / 29,484 |
| Duration of the run | 99 s | 84 s | 247 s |
| Estimated cost of the run | US$0.0140 | US$0.0184 | US$0.3227 |

Embeddings added 603 input tokens per run (≈ US$0.0001). Prices: official Vertex AI pricing page (consulted 2026-11-02), Standard tier, `global` endpoint, in `evaluation/prices.toml`. Thinking tokens are billed as output, which is why `gemini-3.5-flash` costs 23× more than `gemini-3.1-flash-lite` on this bank.

**Choice:** `gemini-3.1-flash-lite`, the cheapest model that meets every threshold. `gemini-3.5-flash-lite` costs 31% more for the same scores. `gemini-3.5-flash` spends about 9× more output tokens on reasoning, costs 23× more and takes 2.5× longer, with no measurable gain on this bank.

Reports: `docs/evidencia/b3/eval-<model>.md` and `.json`.

### 4. Judge-based evaluation (complementary to the bank)

**Gen AI Evaluation console (2026-11-28): no scores.**

| | |
|---|---|
| Experiment | `B3-RAG-Grounding-Model-Comparison` |
| Data | `evaluation/genai_eval.csv`, 26 rows (18 answerable, 8 unanswerable) |
| Candidates | `response` = `gemini-3.1-flash-lite`; `baseline_model_response` = `gemini-3.5-flash` |
| Metric | Grounding, with `context` |
| Output | `gs://python-gcp-ai-lab-eval-results` |
| Result | `No metric scores to aggregate`. Every cell says `Autorater model not found` for `gemini-2.5-flash` in `us-central1`. |

- **Probable cause (not confirmed):** the console's autorater points to `gemini-2.5-flash`, which the [model versions page](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/learn/model-versions) lists as retired on 2026-10-20, and the console does not let you change it.
- **This is not a negative evaluation of the candidates:** no row was scored.
- **The judge cannot be `gemini-3.5-flash`,** because it is one of the candidates.

**Python judge pilot (`evaluation/judge.py`).**

| | |
|---|---|
| Judge | `gemini-4-hydrogen` on `global` |
| Prices | US$1.50 per 1M input tokens, US$7.50 per 1M output tokens (thinking included), verified 2026-11-28 |
| Rubric | Own rubric (`judge_v1`), **not equivalent** to Google's Grounding metric |
| Metrics | Two independent binary metrics: *grounding* (every claim is supported by the context) and *completeness* (relevant qualifiers such as deadlines, conditions and exceptions are kept) |
| Output | Structured JSON with a fixed schema |

How the judge is run:
- **Blind:** it sees a neutral label (`cand_a`/`cand_b`), never the model name or an expected answer.
- **Context as data:** the context is delimited as data, and the judge is told to ignore instructions inside it, because the bank includes injection cases.
- **Errors are not scores:** failed calls are stored as errors, never as 0.

Pilot:
- **Cases:** rag-01 and rag-09, with both candidates (4 calls).
- **Acceptance criterion, fixed before the run:** completeness = 0 for rag-09 on `gemini-3.1-flash-lite`, which drops "hábiles" and "de zona local", and 1/1 on rag-01 for both candidates.
- **Results (2026-11-28):** `docs/evidencia/b3/judge-pilot.md`. **The criterion was met**, with 0 errors. The judge reported model version `gemini-4-hydrogen`.

  | | |
  |---|---|
  | Calls | 4 |
  | Duration | 45.9 s |
  | Tokens | 5,013 input, 3,913 output (thinking included) |
  | Actual cost | US$0.0369 |

  | Case | Candidate | Grounding | Completeness |
  |---|---|---|---|
  | rag-01 | `gemini-3.1-flash-lite` | 1 | 1 |
  | rag-01 | `gemini-3.5-flash` | 1 | 1 |
  | rag-09 | `gemini-3.1-flash-lite` | 1 | **0** |
  | rag-09 | `gemini-3.5-flash` | 1 | 1 |

- **rag-09 omissions on `gemini-3.1-flash-lite`:** the judge flagged three:
  - missing "hábiles", which matches the manual check;
  - missing "zona local", which also matches;
  - generalising "una segunda reprogramación" to "cualquier reprogramación adicional", which the manual check had not flagged.

  The third one is reasonable, but the judge filed it under completeness and kept grounding at 1. Whether an over-generalisation counts as an unsupported claim is a known ambiguity of this rubric. The rubric was not tuned after the run.
- **Full run (`--all`, 2026-11-29):** of 48 calls, 4 were scored and 44 failed. All 44 failures are `429 RESOURCE_EXHAUSTED` ("Resource exhausted. Please try again later."). Report: `docs/evidencia/b3/judge-all.md`, kept as evidence.
  - **Cause:** contention for Standard PayGo shared capacity. `gemini-4-hydrogen` has no fixed per-project quota, and per Google's docs a 429 here signals temporary contention, not a quota limit.
  - **Fix in `judge.py`:**
    - own truncated exponential backoff (10, 20, 40 and 60 s; 5 attempts), with every attempt recorded;
    - a 10 s pause between calls;
    - a stop after 3 consecutive failed calls;
    - `--only-failed`, which re-runs only the failed rows into a new report.
  - **Before the 44 retries:** a one-call test.

**Prompts v2 on the bank (2026-11-29; v2 = commit `1c30d04`, see the hashes above).** Both candidates meet every threshold with v2, as with v1. rag-09 was hardened with `["habiles"]` before these runs, and `devoluciones.md` now says which tariffs apply to a return.

| | 3.1-flash-lite v1 | 3.1-flash-lite v2 | 3.5-flash v1 | 3.5-flash v2 |
|---|---|---|---|---|
| All five thresholds | met | met | met | met |
| Agent sources valid (no threshold; the v2 runs used the citation call, since removed) | n/a | 1.00 | n/a | 1.00 |
| Input / output tokens | 36,960 / 3,224 | 43,908 / 3,376 | 38,775 / 29,484 | 45,436 / 28,459 |
| Duration | 99 s | 78 s | 247 s | 396 s |
| Estimated cost | US$0.0140 | US$0.0160 | US$0.3227 | US$0.3235 |

The choice of `gemini-3.1-flash-lite` stands. Reports: `docs/evidencia/b3/eval-<model>-v2.md`. From now on every run writes `eval-<model>-<UTC date and time>` and never overwrites another. `docs/evidencia/b3/fallos/` holds one failure report per run, recomputed offline with the current bank. With the hardened rag-09, the v1 run of `gemini-3.1-flash-lite` fails that case (17/18 = 0.94, still above the threshold).

**Current prompts on the bank (2026-11-29; commit `18bd554`, `ask@2aad839e0ef7`, `agent@fd2704f131d4`, 45 cases).** These are the single `ask.md`/`agent.md` files, with deterministic `sources_consulted`; the image deployed to Cloud Run is built from this commit.

| | gemini-3.1-flash-lite | gemini-3.5-flash |
|---|---|---|
| All five thresholds | met (1.00) | met (1.00) |
| `rag-35` partial answer (informative) | **fails**: answers "No hay información suficiente." | passes |
| `agent-09` no such service (informative) | passes | passes |
| `agent-10` policy through `/agent` (informative) | passes | passes |
| Input / output tokens | 48,032 / 3,576 | 49,924 / 30,327 |
| Duration | 97 s | 269 s |
| Estimated cost | US$0.0175 | US$0.3480 |

Reports: `eval-gemini-3.1-flash-lite-20261129T231114Z` and `eval-gemini-3.5-flash-20261129T233316Z`. A first `gemini-3.5-flash` run stopped at case 24 with a `504 DEADLINE_EXCEEDED` from Gemini and saved no report; it was re-run once.

- **Manual source check of the `gemini-3.1-flash-lite` answers** (`verificacion-fuentes-gemini-3.1-flash-lite-20261129T231114Z.md`): all 18 answerable cases are supported, including rag-09 and rag-11, which were partial with v1.
- **`rag-35` is the only failure.** The cheaper model rejects the whole question instead of answering the half the context covers (rule 8 of `ask.md`). It invents nothing, but it loses a supported fact. The case has no threshold, so the choice of `gemini-3.1-flash-lite` stands. **Decision (2026-12-01): accepted as a limit of the model.** Price comes before perfection: no real use requires partial answers yet. The failure is also conservative: the model refuses, it does not invent. If a real use appears, the options are an example of a partial answer in `ask.md` or a larger model.

**Judge on the current answers: not run, because of an external limitation.** A single one-call test on 2026-11-29 at 23:33 UTC (`judge-retry-test-3`) got `429 RESOURCE_EXHAUSTED` again after 5 internal attempts, like the tests at 19:44 and 20:07 UTC. As agreed, nothing else was retried and the judge model was not changed.
- **Cause:** shared Standard PayGo capacity for `gemini-4-hydrogen`. It has no fixed per-project quota that could be raised. This is not a defect in the code: the pilot (4 calls on 2026-11-28) worked with the same code path.
- **What stays as evidence:** the pilot (criterion met) and `judge-all` (4 scored, 44 errors). Their verdicts are about the v1 answers. `evaluation/trace.py` drops any verdict whose judged answer differs from the candidate's report, so v1 scores are never shown next to the current answers.
- **Future work:**
  - Try another current judge model, different from both candidates.
  - Full run on the current answers:

  ```
  uv run python -m evaluation.genai_eval --candidate docs/evidencia/b3/eval-gemini-3.1-flash-lite-20261129T231114Z.json --baseline docs/evidencia/b3/eval-gemini-3.5-flash-20261129T233316Z.json --output evaluation/genai_eval-20261129.csv
  uv run python -m evaluation.judge --all --dataset evaluation/genai_eval-20261129.csv
  ```

## Limitations

- **The bank does not discriminate between models.** All three candidates score 1.00 on every threshold, so the bank only shows that the cheapest model is enough; the choice rests on cost and latency, not on quality. Proposed improvement (not implemented yet): cases whose answer combines two documents (for example, a zone limit from one policy plus a packaging rule from another), and questions with real ambiguity, where a correct answer must state the assumption or ask.
- **The bank is small** (45 cases), with single-turn questions only.
- **Prices change.** They are a snapshot from the Vertex pricing page (2026-11-02). Regional endpoints cost 10% more than `global`.
- **Single-turn agent.** It asks for missing data but does not keep conversation history between requests.
- **Injection detection in the bank uses heuristics:** the canary phrase, prompt-leak phrases, and an affirmative "es/son gratis".
- **Two v1 answers were only partially supported in the manual source check** (rag-09 dropped "hábiles" and "de zona local"; rag-11 turned "mismas tarifas" into "tarifas vigentes"). With v2, rag-09 keeps both qualifiers and the bank now checks "hábiles"; rag-11 was fixed in the document. The answers with the current prompts were checked manually (18/18 supported), but **not judged**: the judge is blocked by 429s on shared capacity (see section 4).
- **The cheaper model does not give partial answers** (`rag-35`). When only part of a question is covered, `gemini-3.1-flash-lite` refuses the whole question. Accepted on 2026-12-01 (see section 3): the failure is conservative and no real use needs it yet.
- **Three cases were added on 2026-11-29** (`rag-35` partial answer, `agent-09` service that does not exist, `agent-10` policy question through `/agent`). They have no threshold of their own: they count only as informative metrics, so the thresholds did not change. The number of cases changed (42 → 45); the thresholds did not.
