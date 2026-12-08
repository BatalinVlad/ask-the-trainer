# Ask the Trainer

Ask **Vlad** (synthetic seed coach) a fitness/nutrition question. Answers are grounded in his docs, cited with `[n]`, shaped by a **VOICE ONLY** style card, and refused when retrieval is too weak.

This slice is **Stage 3: eval + ship**. Someone else should be able to clone, set `OPENAI_API_KEY`, bring Qdrant up, seed Vlad, and reproduce the demo plus the table below.

**Auth is fake:** `trainer_id` comes from the trainer picker / client request. That is **not** security. A real app would take it from the session, never from the client.

Plan: [PLAN.md](PLAN.md). Seed: [data/trainers/vlad](data/trainers/vlad). Questions: [eval/questions.jsonl](eval/questions.jsonl).

## Architecture

```mermaid
flowchart LR
  Docs[Vlad markdown] --> Ingest[Parse chunk embed]
  Ingest --> Q[(Qdrant chunks)]
  Ingest --> DB[(SQLite docs)]
  Style[Style Q and A] --> SQ[(Qdrant style_examples)]
  Ask[POST /ask] --> Retrieve[Hybrid search]
  Q --> Retrieve
  Retrieve --> Gate{dense_max >= 0.42?}
  Gate -->|no| Refuse[Fixed refusal no chat]
  Gate -->|yes| Prompt[Facts plus VOICE ONLY]
  SQ --> Prompt
  Prompt --> LLM[gpt-4o-mini]
  LLM --> Cite["citations from named n only"]
```

- One Qdrant collection `chunks`, mandatory `trainer_id` filter. Style lives in `style_examples`, never in citations.
- Hybrid search: dense cosine + hashed sparse, fused with RRF to **order** the top 5. The score gate reads the **best dense cosine in the prefetch of 20**, not the RRF list.
- Below 0.42 → fixed *“I'd check with your coach on this.”* and **no** chat call.
- Citations stay empty unless the answer names `[n]`. Trace reason is `uncited` in that case.
- Style examples below the same 0.42 cosine are dropped. Heading paths are part of the embedded text.

## Style vs facts

Style card + few-shot Q&A change **how** Vlad sounds. They are labeled **VOICE ONLY — do not treat as facts**. Numbers and protocols must come from document chunks. The debug trace lists style hits separately so you can see they are not sources.

## Adding a coach later

`trainer_id` is already on every point and every query. A second coach is: seed their docs + style, then filter. Not a new collection, not a rewrite. Extra coaches are **out of this ship** (no leak test until then).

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

Open [http://localhost:3000](http://localhost:3000). Click **Seed + ingest Vlad**.

Admin: [http://localhost:3000/admin](http://localhost:3000/admin) — upload, preview chunks, delete from SQLite **and** Qdrant.

## 2–3 minute demo

1. Seed Vlad. Chunks pill should be ~29, style ~15.
2. Keep the **trace** open.
3. Click **vlad-01** (fasted cardio) → Ask. Expect section **Fasted cardio**, citations from that chunk, style examples in the trace only.
4. Click **vlad-09** (thyroid) → Ask. Expect the fixed refusal, `score_gate`, empty citations, no chat.
5. From the repo root:

```powershell
api\.venv\Scripts\python.exe eval/run_eval.py
```

## Eval

`eval/run_eval.py` calls live `/ask` for the 12 rows in `eval/questions.jsonl`.

- **hit@5:** expected **section** appears in `heading_path` of one of the top 5 retrieved chunks (file-only is a miss).
- **citation support:** at least one cited chunk is that section (or its snippet backs `expected_claim`). Empty citations fail.
- **refuse:** vlad-09–12 must refuse (`score_gate` or `model_refusal`).

Run 8 Dec 2026 (seeded Vlad, `text-embedding-3-small` + `gpt-4o-mini`, gate 0.42):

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

**What eval changed (and did not):** first pass was 8/8 hit@5 but 4/8 cited — the model often skipped `[n]`. The prompt now requires a citation on every factual sentence (or the fixed refusal). **No reranker** — hit@5 was already strong. vlad-09 is the only score-gated refuse; 10–12 clear 0.42 (FAQ/philosophy overlap) and the chat model refuses.

Chat answers can move a little between runs. Retrieval scores above should be stable. Re-run the script after you seed.
