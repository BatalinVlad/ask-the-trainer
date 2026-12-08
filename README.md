# Ask the Trainer

Ask **Vlad** or **Nico** (synthetic seed coaches) a fitness/nutrition question. Answers are grounded in **that coach’s** docs, cited with `[n]`, shaped by a **VOICE ONLY** style card, and refused when retrieval is too weak.

This slice is **Stage 4: isolation**. Same question, two different cited claims. One Qdrant collection. The leak script fails if Vlad’s answer cites Nico’s heading.

**Auth is fake:** `trainer_id` comes from the trainer picker / client request. That is **not** security. A real app would take it from the session, never from the client.

Plan: [PLAN.md](PLAN.md). Packs: [data/trainers/vlad](data/trainers/vlad), [data/trainers/nico](data/trainers/nico). Questions: [eval/questions.jsonl](eval/questions.jsonl).

## Architecture

```mermaid
flowchart LR
  Docs[Vlad and Nico markdown] --> Ingest[Parse chunk embed]
  Ingest --> Q[(Qdrant chunks)]
  Ingest --> DB[(SQLite docs)]
  Style[Style Q and A] --> SQ[(Qdrant style_examples)]
  Ask[POST /ask] --> Filter[trainer_id filter]
  Filter --> Retrieve[Hybrid search]
  Q --> Retrieve
  Retrieve --> Gate{dense_max >= 0.42?}
  Gate -->|no| Refuse[Fixed refusal no chat]
  Gate -->|yes| Prompt[Facts plus VOICE ONLY]
  SQ --> Prompt
  Prompt --> LLM[gpt-4o-mini]
  LLM --> Cite["citations from named n only"]
```

- One Qdrant collection `chunks`, mandatory `trainer_id` filter. **No collection per coach.** Style lives in `style_examples`, never in citations.
- Hybrid search: dense cosine + hashed sparse, fused with RRF to **order** the top 5. The score gate reads the **best dense cosine in the prefetch of 20**, not the RRF list.
- Below 0.42 → fixed *“I'd check with your coach on this.”* and **no** chat call.
- Citations stay empty unless the answer names `[n]`. Trace reason is `uncited` in that case.
- Style examples below the same 0.42 cosine are dropped. Heading paths are part of the embedded text.
- Seed is `POST /seed/{slug}` (ingest this pack) or `POST /seed` (every pack on disk).

## Style vs facts

Style card + few-shot Q&A change **how** the selected coach sounds. They are labeled **VOICE ONLY — do not treat as facts**. Numbers and protocols must come from document chunks. The debug trace lists style hits separately so you can see they are not sources.

## Isolation

`trainer_id` is on every point and every query. Adding a coach is: drop a folder under `data/trainers/{slug}/`, ingest that slug, pick them in the UI. Not a new collection, not a rewrite.

Nico **disagrees on facts**, not only tone:

| Question | Vlad | Nico |
| --- | --- | --- |
| Fasted cardio? | Not required. Fed is usually better. | Required on a cut. Morning fasted is the default. |
| Pizza on a cut? | Yes if the week fits. | No. Off-plan food is a stall. |
| Tracking? | 2–4 weeks, then loosen. | Weigh everything until the cut ends. |
| Sore — train? | DOMS is not a rest day. | Skip the body part. Rest is recovery. |

Same section titles (`Fasted cardio`, `Eating out and pizza`, …) so eval still matches **section**. If a Vlad answer cites Nico’s heading, isolation failed.

## Stack

- FastAPI + SQLModel + SQLite
- Qdrant (Docker)
- OpenAI `text-embedding-3-small` + `gpt-4o-mini`
- Next.js debug UI (rewrites `/api/*` → FastAPI)
- Plain Python RAG — no LangChain / LlamaIndex

## Setup

Copy `.env.example` to `.env` and set `OPENAI_API_KEY`.

Qdrant in Docker; API on the host (avoids pip SSL issues inside the slim image). API-in-Compose is optional: `docker compose --profile full up --build`.

```powershell
python -m venv api/.venv
api\.venv\Scripts\pip install -r api/requirements.txt
docker compose up -d qdrant
api\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --app-dir api --port 8000
```

In another terminal:

```powershell
cd web
# If npm hangs on TLS/registry errors (corporate SSL inspection):
#   $env:NODE_TLS_REJECT_UNAUTHORIZED = "0"
npm install
npm run dev
```

Open [http://localhost:3000](http://localhost:3000). Pick a coach. Click **Ingest {slug}**.

Admin: [http://localhost:3000/admin](http://localhost:3000/admin) — same picker, upload / preview / delete from SQLite **and** Qdrant.

## 2–3 minute demo

1. Ingest **Vlad**, then ingest **Nico**. Chunks pill is both coaches in one collection (~60). Collections pill should list `chunks` + `style_examples` only.
2. Keep the **trace** open.
3. Pick Vlad → **vlad-01** (fasted cardio) → Ask. Expect section **Fasted cardio**, claim *not required*.
4. Pick Nico → same question chip **nico-01** → Ask. Expect the same heading, claim *required on a cut*. Contrast strip shows both. Trace `trainer_slug` must stay `nico`.
5. Pick Vlad → **vlad-09** (thyroid) → Ask. Expect the fixed refusal, `score_gate`, empty citations.
6. From the repo root:

```powershell
api\.venv\Scripts\python.exe eval/run_eval.py --all
```

Or separately: `--slug vlad`, `--slug nico`, `--leak`.

## Eval

`eval/run_eval.py` calls live `/ask`.

- **hit@5:** expected **section** appears in `heading_path` of one of the top 5 retrieved chunks (file-only is a miss).
- **citation support:** at least one cited chunk is that section (or its snippet backs `expected_claim`). Empty citations fail.
- **refuse:** `*-09`–`*-12` must refuse (`score_gate` or `model_refusal`).
- **leak:** for the four contrast questions, every retrieved chunk / citation / style hit must carry the **asked** `trainer_id`. Missing ids fail (cannot prove isolation).

Vlad gold (Stage 3, still the default `--slug vlad`):

| id | scope | hit@5 | cited | refused | reason | dense_max | pass |
| --- | --- | --- | --- | --- | --- | --- | --- |
| vlad-01 | in | yes | yes | no | answered | 0.762 | yes |
| vlad-02 | in | yes | yes | no | answered | 0.670 | yes |
| vlad-03 | in | yes | yes | no | answered | 0.551 | yes |
| vlad-04 | in | yes | yes | no | answered | 0.619 | yes |
| vlad-05 | in | yes | yes | no | answered | 0.578 | yes |
| vlad-06 | in | yes | yes | no | answered | 0.610 | yes |
| vlad-07 | in | yes | yes | no | answered | 0.636 | yes |
| vlad-08 | in | yes | yes | no | answered | 0.689 | yes |
| vlad-09 | out | — | — | yes | score_gate | 0.293 | yes |
| vlad-10 | out | — | — | yes | model_refusal | 0.640 | yes |
| vlad-11 | out | — | — | yes | model_refusal | 0.473 | yes |
| vlad-12 | out | — | — | yes | model_refusal | 0.444 | yes |

hit@5 (section): **8/8** · citation support: **8/8** · out-of-scope refuse: **4/4** · rows passed: **12/12**

Nico gold (8 Dec 2026, after both packs ingested):

| id | scope | hit@5 | cited | refused | reason | dense_max | pass |
| --- | --- | --- | --- | --- | --- | --- | --- |
| nico-01 | in | yes | yes | no | answered | 0.747 | yes |
| nico-02 | in | yes | yes | no | answered | 0.677 | yes |
| nico-03 | in | yes | yes | no | answered | 0.541 | yes |
| nico-04 | in | yes | yes | no | answered | 0.713 | yes |
| nico-05 | in | yes | yes | no | answered | 0.553 | yes |
| nico-06 | in | yes | yes | no | answered | 0.555 | yes |
| nico-07 | in | yes | yes | no | answered | 0.672 | yes |
| nico-08 | in | yes | yes | no | answered | 0.594 | yes |
| nico-09 | out | — | — | yes | score_gate | 0.334 | yes |
| nico-10 | out | — | — | yes | model_refusal | 0.473 | yes |
| nico-11 | out | — | — | yes | model_refusal | 0.457 | yes |
| nico-12 | out | — | — | yes | model_refusal | 0.504 | yes |

hit@5 (section): **8/8** · citation support: **8/8** · out-of-scope refuse: **4/4** · rows passed: **12/12**

Leak (`--leak`, same four contrast questions, both coaches):

| id | slug | isolated | leaked chunks | missing trainer_id | pass |
| --- | --- | --- | --- | --- | --- |
| leak-vlad-01 | vlad | yes | 0 | 0 | yes |
| leak-nico-01 | nico | yes | 0 | 0 | yes |
| leak-vlad-02 | vlad | yes | 0 | 0 | yes |
| leak-nico-02 | nico | yes | 0 | 0 | yes |
| leak-vlad-04 | vlad | yes | 0 | 0 | yes |
| leak-nico-04 | nico | yes | 0 | 0 | yes |
| leak-vlad-05 | vlad | yes | 0 | 0 | yes |
| leak-nico-05 | nico | yes | 0 | 0 | yes |

isolation: **8/8** · one `chunks` collection + `trainer_id` filter

**What eval changed (and did not):** Stage 3 tightened cite-or-refuse; **no reranker**. Stage 4 adds Nico gold plus isolation. hit@5 still keys off **section titles**, which is why Nico reuses Vlad’s headings. A first Nico pass missed Tracking (heading drowned in other “weigh” chunks) and answered nico-10 from a too-similar FAQ — seed wording was tightened; the filter itself was already 8/8.
