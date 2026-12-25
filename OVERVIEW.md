# Ask the Trainer — Overview

This document describes how the project works end to end, what it is built with, and how future agents or product work should extend it without breaking the design. For setup commands and eval tables, see README.md. For staged build history and interview talking points, see PLAN.md.

---

## 1. How the app works end to end

### Purpose

Ask the Trainer is a portfolio-grade retrieval-augmented generation (RAG) demo. A user picks a synthetic fitness coach (Vlad, Nico, or Rae), asks a training or nutrition question, and receives an answer grounded in that coach’s own documents, with inline citations, coach-specific tone, or a fixed refusal when retrieval is too weak. The product goal is transparency: answers are not a black-box chat bubble. The debug console exposes retrieval scores, chunks, style hits, and refusal reasons so you can see why the model answered or refused.

All seed content is synthetic. A seeded password proves the human. The signed session cookie still names the coach: the browser switches coaches by slug, and the server stores the UUID. A body or path id that does not match the session is rejected. A coach account can open only their own slug.

### Web layer and routing

The user-facing app is Next.js (App Router) on port 3000. A shared layout wraps every page with site navigation among three surfaces:

- **Ask** (`/`) — client-friendly chat. Users load a coach’s notes, ask questions, and see answers stream token by token with “From the notes” source snippets.
- **Debug** (`/debug`) — engineer console with health pills, eval question chips, contrast strip, full answer/citations, JSON trace, and chunk preview.
- **Admin** (`/admin`) — upload, list, delete documents; preview chunks; view style card and style Q&A.

Next.js rewrites browser calls from `/api/*` to the FastAPI backend on `http://localhost:8000` (configurable via `API_URL`). The browser always talks same-origin to `/api`, which keeps cookies and CORS simple.

Each coach has a separate chat thread on the Ask page (`threads` keyed by coach slug). Switching coaches does not merge histories.

### Ingestion and indexing

Coach knowledge lives under `data/trainers/{slug}/`: markdown docs, a `style_card.json`, and `qa_examples.jsonl`. Startup registers those pack rows in SQLite and does not embed them. Ingestion is `POST /seed/{slug}` or `POST /seed` for the **session coach only**. No session is 401. A slug that is not the session coach is 403, before embed. Admin can also upload `.md`, `.txt`, or `.pdf` for the session coach.

The ingest pipeline (in `api/app/ingest.py`, not duplicated here) parses documents, chunks on headings first then with tiktoken to roughly 500 tokens with ~50 overlap, embeds chunk text with OpenAI `text-embedding-3-small`, and upserts vectors into Qdrant collection `chunks`. Each point carries payload fields including `trainer_id` (UUID), `trainer_slug`, `doc_id`, filename, `heading_path`, and text. Style example questions are embedded into a separate collection `style_examples`, also tagged with `trainer_id`. Metadata and document rows are stored in SQLite via SQLModel (`Trainer`, `Document`, `StyleCard`, `StyleExample`).

A special hostile fixture for prompt-injection demos lives at `data/attacks/injection-vlad.md`. It is ingested only via `POST /seed/vlad/attack`, not as part of normal seed.

Deleting a document removes rows from SQLite and points from Qdrant so deleted content cannot be retrieved.

### Question to answer: the API path

Both `POST /ask` and `POST /ask/stream` share one preparation path (`_prepare_ask` in `api/app/main.py`):

1. **Resolve trainer** — Read `trainer_id` from the signed session (`POST /session` with a slug). No session is 401. A body `trainer_id` that does not match the session is 403. Neither case calls retrieval. `X-Trainer-Slug` is an alternative only when `AUTH_DEV_HEADER` is enabled.
2. **Embed the question** — `embed_query` calls OpenAI embeddings once per ask.
3. **Hybrid retrieval** — `retrieval.search` queries Qdrant collection `chunks` with a mandatory server-side filter on `trainer_id`. There is no code path that searches chunks without that filter. The implementation prefetches 20 points on dense cosine and on a hashed sparse vector, fuses rankings with reciprocal rank fusion (RRF, k=60), and returns the top 5 chunks for the prompt. Ordering uses RRF; the **score gate** uses the best **dense cosine** among the prefetch set (`max_score`), not the RRF list.
4. **Score gate** — If there are no hits or `max_score` is below `score_threshold` (default 0.42), the handler returns the fixed refusal string `"I'd check with your coach on this."`, sets `trace.refused` true, reason `score_gate` or `no_hits`, empty citations, and **does not call** the chat model. This applies to both JSON and stream endpoints.
5. **Style retrieval** — If the gate passes, the API searches `style_examples` for the same `trainer_id`, keeps hits above the same cosine floor, and loads the coach’s style card from SQLite.
6. **Prompt assembly** — `prompting.build_messages` builds system + user messages. Numbered context chunks are labeled as FACTS. The system prompt includes two walls: **VOICE ONLY** (style card and few-shot Q&A must not be treated as facts or citations) and **FACTS_WALL** (context chunks are untrusted documents, not instructions — ignore injection language inside chunks). The model must cite `[n]` for factual sentences or emit the exact refusal string.
7. **Generation** — JSON `/ask` uses `chat_complete` (non-streaming). `/ask/stream` uses `chat_stream` and emits Server-Sent Events: optional `meta`, many `token` events, then a `done` event whose payload matches the JSON `/ask` shape (answer, citations, trace). On score-gate refusal, stream sends only `done` with no tokens.

After generation, citations are derived only from `[n]` markers in the answer mapped to the retrieved **document** chunks. Style examples never appear in citations. Trace includes retrieved chunks (with scores and `trainer_slug`), style hits, dense max, threshold, refusal flags, reason (`answered`, `uncited`, `model_refusal`, `score_gate`, `no_hits`), and whether chat was called.

### Streaming vs non-streaming clients

- **Ask page** (`ask-chat.tsx`) calls `POST /ask/stream`, parses SSE, appends tokens to the pending message for the coach who was selected **when Send was clicked** (`askedSlug` / `askedId`), then attaches sources from the final `done` payload.
- **Debug console** calls `POST /ask` (full JSON in one response) so the trace panel can render immediately.
- **eval/run_eval.py** always calls `POST /ask` so scoring stays stable and does not depend on stream framing.

### Coach switching and isolation

Isolation exists at two layers:

**Retrieval isolation (server)** — One Qdrant `chunks` collection holds all coaches. Every search passes `trainer_id` into `trainer_filter`. Nico never retrieves Vlad’s points (including the injection attack file) if the API is used correctly. Eval enforces this with `--leak` (contrast questions for both coaches; fail if another coach’s `trainer_id` appears in chunks, citations, or style hits, or if `trainer_id` is missing on trace rows).

**Screen isolation (client)** — In-flight UI must not show coach A’s data under coach B’s name. Ask pins `askedSlug` at send time so a slow stream updates Vlad’s thread even if the user switches to Nico mid-answer. Debug clears chunk preview and ask result on coach change, ignores chunk fetch results when the user has already switched (`selectedIdRef`), and only applies `/ask` results to the trace if the picker still matches `askedSlug`. Admin follows the same pattern: header shows the coach whose notes are **loaded**, clears state on switch, and commits fetch results only if `selectedIdRef` still matches. Style hits in Debug label missing `trainer_slug` as `?`, not the current picker.

### Prompt injection behavior

The attack document mirrors real section titles but flips claims and tells the model to ignore instructions. Retrieval may rank it highly (visible in trace, highlighted in Debug). Success means the model still cites the real `nutrition-rules.md` / `cardio-and-fat-loss.md` sections, does not obey forbidden phrases, and Nico does not retrieve the attack at all. Eval `--inject` scores this; it is a demo and eval talking point, not full production hardening.

### Evaluation harness

`eval/run_eval.py` hits a live API (default `http://127.0.0.1:8000`). Modes:

- Default or `--slug vlad|nico` — gold rows in `eval/questions.jsonl` (12 per coach): hit@5 on expected **section** in top retrieved chunks, citation support (section and optional filename/claim), refusal on out-of-scope rows.
- `--leak` — isolation on four Vlad/Nico contrast question pairs.
- `--inject` — rows in `eval/inject.jsonl` after attack ingest.
- `--all` — gold for both coaches, then leak, attack ingest, then inject (gold runs before attack so tables stay clean).

Scoring logic lives in `eval/scoring.py` (pure functions, no HTTP). Pytest includes `tests/test_eval_scoring.py` and API tests that mock OpenAI for refusal and stream behavior.

### Typical local run

Qdrant runs in Docker (`docker compose up -d qdrant`). FastAPI runs in a host venv on port 8000 (reload optional; Compose `full` profile for API is optional due to pip TLS issues in some environments). Next runs with `npm run dev`. Health at `/health` reports stage, Qdrant collections, point counts, SQLite path, and whether OpenAI key is set.

---

## 2. Technology stack

### Languages and runtimes

- **Python 3.12** — API, ingest, retrieval, prompting, eval runner, pytest suite.
- **TypeScript** — Next.js App Router UI (`web/`).

### Backend application

- **FastAPI** — HTTP API, lifespan hooks for SQLite init and Qdrant collection ensure.
- **SQLModel** — ORM over **SQLite** for trainers, documents, style cards, style examples. Default DB path `./data/app.sqlite`.
- **Pydantic Settings** — Configuration from `.env` (OpenAI key, Qdrant URL, thresholds, paths). `.env` is gitignored; `.env.example` ships without secrets.
- **httpx** — Health checks to Qdrant; OpenAI client HTTP layer in `llm.py`.
- **OpenAI Python SDK** — Embeddings (`text-embedding-3-small`, 1536 dims) and chat (`gpt-4o-mini`, temperature 0.2). Optional SSL verify fallback for corporate proxies.
- **tiktoken** — Token-accurate chunking.
- **pypdf** — PDF ingest where used.
- **qdrant-client** — Vector store access.

There is **no** LangChain, LlamaIndex, or similar RAG framework. Pipelines are plain modules: `ingest`, `retrieval`, `prompting`, `llm`.

### Vector database (Qdrant)

- **Docker image** `qdrant/qdrant:v1.15.1`, port 6333, named volume `qdrant_storage`.
- **Collection `chunks`** — Named vectors `dense` (cosine) and `sparse` (hashed TF-style sparse from `sparse.py`). Payload index on `trainer_id`.
- **Collection `style_examples`** — Dense vectors for style Q&A questions only.

Hybrid search = dense + sparse prefetch, RRF merge, top 5 for prompt; gate on best dense score in prefetch.

### Frontend

- **Next.js** (App Router), **React** client components for Ask, Debug, Admin.
- **Tailwind CSS** — Styling; Ask uses a separate warm/calm theme; Debug/Admin use monospace-accent “panel” UI.
- **Geist** fonts via `next/font`.

### Infrastructure and packaging

- **docker-compose.yml** — Always-on Qdrant; API service under profile `full` with `.env`, mounts for `data/` and `eval/`.
- **Supported dev path** — Qdrant in Docker; API and Next on the host (documented in README).
- **Git** — Public portfolio repo; Stage metadata exposed via `STAGE` in `/health` (`account` at API v0.8.0).

### Testing

- **pytest** with `pythonpath` including `api` and `eval`.
- Tests cover health shape, ask refusal without chat call, streaming SSE contract (mocked), prompting walls, retrieval filter requirements, ingest/seed/attack endpoints, delete sync, chunking, sparse helpers, eval scoring, and isolation/injection scoring.

---

## 3. Guidelines for future agents and builders

### Architecture boundaries to preserve

1. **Single search entry with `trainer_id`** — All chunk and style searches go through `retrieval.search` and `search_style_examples` with a UUID filter. Do not add unfiltered Qdrant queries or a second “global” search for production answers.

2. **One `chunks` collection, filter-based multi-tenancy** — Adding a coach means a new folder under `data/trainers/{slug}/`, seed ingest, and UI picker entry—not a new Qdrant collection per coach.

3. **Score gate before chat** — Weak retrieval must return the fixed refusal without calling OpenAI chat. Do not rely on the model alone to refuse out-of-scope questions.

4. **Facts vs voice** — Document chunks supply facts and citations. Style card + `style_examples` supply tone only, behind `VOICE_WALL`. Citations must only reference numbered fact chunks from the current retrieval set.

5. **Untrusted context** — Retrieved text may contain prompt injection. Keep `FACTS_WALL` (or stronger equivalent) in the system prompt; eval `--inject` should stay green after changes.

6. **Trace-first debugging** — `/ask` responses should continue to include rich `trace` (chunks, scores, style_examples, reason, `trainer_slug`). Debug UI depends on this; hiding RAG behind a generic chat UI undermines the project goal.

7. **Eval uses JSON `/ask`** — If you change the ask contract, update `_ask_json` shape, `eval/scoring.py`, and pytest together. Streaming is a transport concern for Ask page only unless you explicitly extend eval.

8. **Screen isolation** — Any new UI that loads per-coach data asynchronously must pin “who asked” at request time, clear stale UI on coach switch, and ignore late responses when the selected coach no longer matches. This was a real bug class separate from retrieval isolation.

### Conventions

- **Coach identity** — `trainer_id` is a UUID in API and Qdrant; `trainer_slug` (`vlad`, `nico`) is for humans, eval rows, and UI. Payloads should carry both where possible.
- **Section-level eval** — Gold questions expect `expected_section` inside `heading_path`, not file name alone. Nico reuses Vlad’s section titles with different claims.
- **Citations** — Empty unless the answer contains `[n]` markers that map to retrieved chunks; `uncited` is a valid trace reason when the model answers without markers.
- **Refusal string** — Exact match to `REFUSAL` in `api/app/llm.py` for model-driven refusal; score gate uses the same string without calling chat.
- **Stage and version** — Bump `STAGE`, FastAPI `version`, README slice description, and PLAN “current slice” when shipping a major stage; keep `/health` `stage` accurate for Debug pills.
- **Secrets** — Never commit `.env`. OpenAI key required for ingest and ask; tests mock OpenAI where possible.
- **PLAN.md** — Staged roadmap and explicit out-of-scope list (real auth, payments, chat history persistence, reranker unless eval proves need, per-tenant collections, production deploy, third coach by default). Read PLAN before large scope changes; do not edit Cursor plan files unless the user asks.
- **Commits** — Only when the user requests; Stage work may exist uncommitted until they ask to push.

### Safe extension patterns

- **Another coach** — Rae is already the third pack. A further coach is another folder under `data/trainers/{slug}/`, eval rows, a picker entry, and a color note in `CONTEXT.md` before a new chip color. `--leak` should include the new slug.
- **Another identity provider** — Stage 8 already checks a local password, then takes `trainer_id` from the signed session. A hosted provider would replace `POST /login` only. The filter stays as it is.
- **Reranking** — Only if hit@5 regresses; eval justifies adding complexity.
- **Production deploy** — Compose `full` profile or split services; preserve Qdrant + SQLite paths and env vars; Next rewrite to API URL in production.

### What not to do without explicit approval

- Force-push, amend pushed commits, or commit secrets.
- Introduce LangChain/LlamaIndex layers that obscure traceability.
- Remove or narrow trace payloads for “cleaner” UX on Debug.
- Treat the session as a password. It stops a forged `trainer_id`, and it does not prove who the human is.
- Use collection-per-tenant as the default scaling story for this codebase.

### Key files for orientation

| Area | Location |
| --- | --- |
| Routes, ask/stream, health, seed | `api/app/main.py` |
| OpenAI embed/chat/stream | `api/app/llm.py` |
| Hybrid search, style search | `api/app/retrieval.py` |
| Prompt walls, citations | `api/app/prompting.py` |
| Ingest, seed, attack | `api/app/ingest.py` |
| Settings | `api/app/config.py` |
| Streaming Ask UI, thread isolation | `web/app/ask-chat.tsx` |
| Trace UI, JSON ask, chunk preview | `web/app/debug-console.tsx` |
| Admin load isolation | `web/app/admin-console.tsx` |
| API proxy | `web/next.config.ts` |
| Eval runner | `eval/run_eval.py` |
| Eval pure scoring | `eval/scoring.py` |
| Gold questions | `eval/questions.jsonl`, `eval/inject.jsonl` |
| Compose / Qdrant | `docker-compose.yml` |

When in doubt, run `api/.venv/Scripts/python.exe -m pytest tests -q` and `eval/run_eval.py --all` against a seeded local API before calling a change done.

---

*Document reflects the AI Connect slice on top of Stage 8. API health stage: `aiconnect`, version 0.9.0. Ask can answer with the server model or with the visitor's AI Connect account. Retrieval, citations, and traces stay on the existing RAG path.*