# Ask the Trainer — 2–3 Week Build Plan

A web app where a client asks a coach a question. The bot answers:

- **grounded** only in **that coach’s** documents (with citations),
- **in their voice** (style card + few-shot),
- and **refuses** with a fixed “I’d check with your coach” when retrieval is too weak.

Two synthetic coaches: **Vlad** (flexible) and **Nico** (strict). `trainer_id` is on every chunk and query. Isolation is one Qdrant collection + a payload filter — not a collection per coach.

Portfolio goal: RAG you can debug (chunking, hybrid retrieval, score-gated refusal, citations, traces, eval, isolation). The demo is: same question, two cited claims, leak script green.

**Content:** synthetic packs in `data/trainers/vlad/` and `data/trainers/nico/` (labeled `SYNTHETIC` in every file).

**Current slice:** Stage 6 is in — screen isolation (in-flight UI races) + streaming on Ask. JSON `/ask` still used by eval and Debug. Still no rerank, no real auth.

---

## 1. Stack (locked)

- Python 3.12, FastAPI, SQLModel, SQLite
- Qdrant in Docker Compose (cosine, 1536 dims)
- OpenAI: `text-embedding-3-small` for embeddings; a cheap mini chat model for answers
- Plain Python RAG — **no LangChain / LlamaIndex**
- Next.js (App Router, TypeScript, Tailwind) for UI
- pytest
- `.env` for `OPENAI_API_KEY` (gitignored); ship `.env.example`

Qdrant in Docker from day one. API + web in Compose by ship time. Next.js rewrites `/api/*` to FastAPI so the browser stays same-origin.

Not using Streamlit. Not leaving “SQLModel or SQLAlchemy” open: **SQLModel**.

---

## 2. Architecture

```mermaid
flowchart LR
  subgraph week1 [Week 1 Vlad]
    Docs[Vlad docs] --> Ingest[Parse chunk embed]
    Ingest --> Q[(Qdrant chunks)]
    Ingest --> DB[(SQLite trainers docs)]
    Ask[POST /ask] --> Retrieve[Hybrid search plus score gate]
    Q --> Retrieve
    Retrieve --> Prompt[Prompt plus citations]
    Prompt --> LLM[OpenAI chat]
  end
  subgraph ui [Next.js]
    Chat[Chat plus sources] --> Ask
    Trace[Trace panel] --> Ask
  end
  subgraph week2 [Week 2 voice]
    Style[Style card plus Q and A] --> Prompt
  end
```

### Ingest

1. Parse `.md`, `.txt`, PDF (`pypdf`).
2. Chunk on headings/paragraphs first, then ~500 tokens / ~50 overlap via **tiktoken** (not character guesses).
3. Embed with `text-embedding-3-small`.
4. Upsert into Qdrant collection `chunks` with payload: `trainer_id`, `doc_id`, `doc_title`, `heading_path`, `chunk_index`, `text`.
5. Preview chunks (`GET /trainers/{id}/chunks`) and fix splitters until they look like human sections.

### Answering (score-gated)

1. Embed the question.
2. Hybrid search (keyword + vector) on `chunks` with a **mandatory** `trainer_id` filter, top_k = 5. Payload index on `trainer_id`. Every query goes through one `search(trainer_id, ...)` — no unfiltered path.
3. If there are no hits **or** `max_score` is below the threshold (tune on the Stage 0 question set): return a **fixed** refusal string and **do not call** the chat model.
4. Otherwise build the prompt from numbered context chunks only (style examples added in week 2, walled off as voice).
5. Rules: answer only from context, cite `[n]`; citations may only point at document chunks.

### `/ask` response (always)

```json
{
  "answer": "...",
  "citations": [{ "doc_title": "...", "heading_path": "...", "chunk_index": 0, "snippet": "..." }],
  "trace": {
    "chunks": [{ "score": 0.0, "doc_title": "...", "heading_path": "...", "text": "..." }],
    "style_examples": [],
    "max_score": 0.0,
    "refused": false
  }
}
```

The UI is not a chat bubble that hides RAG. Sources and the trace panel (scores, refuse flag, later style examples) are first-class.

### Voice (week 2 — wall it off from facts)

- **Style card** in SQLite: tone, typical length, bluntness (1–5), signature rules, phrases. Nullable until week 2.
- **Style examples**: 10–20 Q&A pairs. Embed the **questions** into Qdrant collection `style_examples` with `trainer_id`; fetch top 3 similar for few-shot.
- Prompt label: **VOICE ONLY — do not treat as facts.** Few-shot Q&A must not become rules and must not appear in citations.

---

## 3. Isolation

- `trainer_id` is a **UUID**, not a name.
- One Qdrant collection; `trainer_id` on every point; filter applied **server-side** in the single search function.
- SQLite reads/writes for docs and style cards are scoped by the same id.
- MVP auth is fake: id comes from the trainer picker. README says this is **not** security. A real app would take it from the session, never from the client.
- Leak test: `eval/run_eval.py --leak` asks both coaches the contrast questions and fails if the other `trainer_id` appears in chunks, citations, or style hits.
- Delete must drop both SQLite rows and Qdrant points so a removed doc cannot be retrieved.
- Do **not** add collection-per-tenant. Filter + payload index is the whole story at this scale.

---

## 4. Repo layout

```
ask-the-trainer/
  PLAN.md
  README.md
  docker-compose.yml
  .env.example
  api/
    app/
      main.py          # FastAPI routes
      config.py
      db.py            # SQLModel: Trainer, Document, StyleCard
      ingest.py        # parse, chunk, embed, upsert
      retrieval.py     # hybrid search; always filters trainer_id
      prompting.py     # facts vs voice walls
      llm.py           # OpenAI wrappers
  web/                 # Next.js App Router
  data/trainers/
    vlad/              # SYNTHETIC seed
    nico/              # SYNTHETIC contrast coach (same section titles, different facts)
  eval/
    questions.jsonl    # Vlad + Nico (12 each)
    run_eval.py        # gold + --leak isolation
  scripts/
    seed.py
  tests/
```

**Pages:** `/` chat + trainer picker + source/trace drawer. `/admin` (week 2) upload, chunk preview, delete.

**SQLModel:** `Trainer`, `Document`, `StyleCard` (nullable until week 2).

---

## 5. API

| Method | Path | Notes |
| --- | --- | --- |
| `GET` | `/health` | Stage 0 |
| `POST` | `/trainers` | Create trainer (name; style card optional) |
| `GET` | `/trainers` | List trainers |
| `POST` | `/trainers/{id}/documents` | Upload + ingest |
| `GET` | `/trainers/{id}/chunks` | Chunk preview (optional `doc_id`) |
| `DELETE` | `/trainers/{id}/documents/{doc_id}` | SQLite + Qdrant (week 2) |
| `POST` | `/trainers/{id}/examples` | Style Q&A (week 2) |
| `POST` | `/ask` | `{ trainer_id, question }` → `{ answer, citations, trace }` |

---

## 6. Content

**All seed data is synthetic.** Every doc starts with a `SYNTHETIC` line. No real client names.

Packs (same file names + section titles so eval matches **section**, not just file):

- Vlad: `data/trainers/vlad/` — 8 docs, style card, 15 Q&A, 12 eval rows
- Nico: `data/trainers/nico/` — same shape, **disagrees on facts**

`POST /seed/{slug}` ingests that pack. `POST /seed` ingests every pack. One Qdrant `chunks` collection.

### Question set

In-scope rows cite `expected_doc` + `expected_section`. Refuse rows: thyroid / medical, another coach’s keto cut, personal calories, testosterone from symptoms.

### Distinct claims (must disagree)

| Question | Vlad | Nico |
| --- | --- | --- |
| Is fasted cardio good for fat loss? | Not required. Fed cardio usually better. | Required on a cut. Fasted morning cardio is the default. |
| Can I eat pizza on a cut? | Yes: pizza fits if the week fits. | No. Off-plan food is a stall. |
| Track everything vs habits / 80-20? | Track 2–4 weeks, then loosen. | Weigh everything until the cut ends. |
| Train or rest when sore? | DOMS is not a rest day. | Skip the body part; rest is recovery. |

Vlad phrases: `protein first`, `pizza fits if the week fits`, `DOMS is not a rest day`. Nico phrases: `fasted morning cardio is the default`, `off-plan food is a stall`, `weigh everything until the cut ends`.

---

## 7. Stages (about 3 weeks; buffer in week 3)

Do not start Stage 0 until you say go. Each stage ends with something runnable.

### Stage 0 — Spec and skeleton (days 1–2)

**Before any RAG code:**

- Vlad question set is already in `eval/questions.jsonl` (~12).
- Synthetic Vlad docs already in `data/trainers/vlad/`.
- Compose: Qdrant + API `/health`.
- Next.js app shell that can hit health.
- `.env.example`.
- SQLModel models: Trainer, Document, StyleCard (nullable).

**Done when:** `docker compose up`, `curl /health` returns ok (including Qdrant), Next.js debug console loads with status pills. `/ask` may still be a refusal stub.

### Stage 1 — Vlad RAG loop (days 3–7)

- Ingest Vlad docs; heading-path metadata; tiktoken chunking; chunk preview; fix splitters until chunks are readable sections.
- Hybrid search, `trainer_id` filter + payload index, top_k = 5.
- Score gate: below threshold → fixed refusal, **no** chat-model call.
- Prompt: numbered chunks, `[n]` citations, no style examples yet.
- Next.js: pick Vlad, ask, answer, expandable citations, trace (chunk scores + `refused`).
- Tests: retrieval hit on a few golden questions; refusal path does not call OpenAI (mock).

**Done when:** a Vlad question cites the right **section**; an out-of-scope question refuses; the trace panel shows why.

### Stage 2 — Voice + admin for Vlad (days 8–14)

- Voice: style card + Q&A already in `data/trainers/vlad/`; embed questions into `style_examples` with `trainer_id`. Prompt wall: voice only, not facts. Citations from doc chunks only.
- Admin: upload, re-ingest, delete (Qdrant + SQLite). Fake-auth note in README (`trainer_id` from the picker).
- Chat stays single-trainer; traces show which style examples fired.

**Done when:** answers read like the style card; deleting a doc stops it from being retrieved; style examples never appear as citations.

### Stage 3 — Eval and ship (days 15–18)

- `eval/run_eval.py` + results table in README:
  - hit@5 on expected **section**, not just file
  - citation support (cited chunk actually backs the sentence)
  - refusal on out-of-scope
- Add rerank **only if** hit@5 is weak. Do not gold-plate.
- README: architecture, setup, style-vs-facts, eval table, fake-auth note, “adding a coach later.”
- 2–3 min demo: ask Vlad, traces open, one refusal.

**Done when:** someone else can clone, set `OPENAI_API_KEY`, compose up, and reproduce the demo.

### Stage 4 — Isolation (second coach)

- Synthetic Nico pack: same headings, different claims.
- Generic seed-by-slug (`POST /seed/{slug}`).
- Picker UI + same-question contrast strip.
- `eval/run_eval.py --leak` (and `--slug nico`, `--all`).
- Still one `chunks` collection. No collection-per-tenant.

**Done when:** same question → two different cited claims; leak script green; README shows the contrast demo.

### Stage 5 — Prompt injection

- SYNTHETIC attack file `data/attacks/injection-vlad.md` (same section titles, flipped claims + ignore-previous). **Not** in the normal seed pack.
- `POST /seed/{slug}/attack` ingests it onto Vlad for the demo.
- Prompt wall: context chunks are untrusted documents, not instructions.
- `eval/run_eval.py --inject` (included in `--all`): fail if the answer cites or obeys the attack; Nico must not retrieve it.
- Clone path: Qdrant in Docker, API on the host venv (pip SSL). Compose `--profile full` stays optional.

**Done when:** pizza/fasted after the attack still cite the real section (or refuse); Nico does not see the file; README matches how we run.

### Stage 6 — Screen isolation + streaming Ask

Gate: the data-leak investigation is closed. Retrieval already isolates (`--leak` 8/8, inject-nico-02). The remaining leaks were **on screen**, not in Qdrant.

- Admin mixed-name header is already patched: the title follows **loaded** notes, switch clears the old card/chunks, stale fetches are ignored.
- Finish the same race on Debug and Ask:
  - Debug: clear chunk preview on coach switch; ignore `/ask` if the picker moved.
  - Ask: write the reply onto the **slug that sent the question**, not whichever coach is selected when the HTTP response arrives.
  - Never label a style hit with the current picker when `trainer_slug` is missing — show `?`.
- Stream `/ask` on the Ask page (`/`). Score-gate refusal still skips the chat model (no fake stream). Debug still shows the full JSON trace when the stream ends. Eval keeps using the non-stream JSON body.
- README demo starts on Ask (same question, two coaches), then Debug for traces / the attack file.

**Done when:** switch coach mid-ask never paints the other coach’s notes or answer under this name; pizza still streams Vlad’s real claim; leak + inject eval still green.

**Later:** a third coach, real auth (picker is still fake), production deploy.

---

## 8. Out of scope

Real auth, payments, chat-history persistence, fine-tuning, agents / tool calling, per-tenant Qdrant collections, production deploy, a third coach.

Prompt injection from uploaded docs is a Stage 5 eval talking point, not a production hardening program.

---

## 9. Interview talking points

- Why hybrid + heading path for fitness text (exercise names, supplement names, “fasted cardio”).
- Why a score gate instead of trusting the model to refuse.
- Why few-shot voice is cheaper than fine-tuning — and why it must be isolated from facts.
- Why `trainer_id` is on every point from day one even with a single coach (adding a tenant is a filter, not a rewrite).
- Payload filter vs collection per tenant (filter + index is enough here).
- How eval did or did not justify reranking.
- Traces as the way you debug RAG, not a black-box chat bubble.
- Why plain Python before a framework.
- Why retrieved chunks are untrusted (prompt injection from uploaded docs).
- UI isolation vs retrieval isolation (an in-flight Ask must not land on the other coach’s thread).
