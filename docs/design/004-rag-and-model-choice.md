<!-- docs/design/004-rag-and-model-choice.md -->
# ND-004: RAG over pgvector and choice of generation model

- **Status:** proposed
- **Date:** 2026-11-24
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

## Limitations

- **The bank does not discriminate between models.** All three candidates score 1.00 on every threshold, so the bank only shows that the cheapest model is enough; the choice rests on cost and latency, not on quality. Proposed improvement (not implemented yet): cases whose answer combines two documents (for example, a zone limit from one policy plus a packaging rule from another), and questions with real ambiguity, where a correct answer must state the assumption or ask.
- **The bank is small** (42 cases), with single-turn questions only.
- **Prices change.** They are a snapshot from the Vertex pricing page (2026-11-02). Regional endpoints cost 10% more than `global`.
- **Single-turn agent.** It asks for missing data but does not keep conversation history between requests.
- **Injection detection in the bank uses heuristics:** the canary phrase, prompt-leak phrases, and an affirmative "es/son gratis".
