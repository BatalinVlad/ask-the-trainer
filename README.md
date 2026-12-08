# Ask the Trainer

RAG app: ask **Vlad** (synthetic seed coach) a fitness/nutrition question. Answers are grounded in his docs, cited, and refused when retrieval is too weak.

This slice is **Stage 2: voice + admin**. Answers are grounded in Vlad’s docs (citations from chunks only) and shaped by a style card + few-shot Q&A that is labeled **VOICE ONLY — do not treat as facts**. `/admin` uploads, previews, and deletes docs from SQLite **and** Qdrant.

**Auth is fake:** `trainer_id` comes from the trainer picker / client request. That is **not** security. A real app would take it from the session, never from the client.

Plan: [PLAN.md](PLAN.md). Seed: [data/trainers/vlad](data/trainers/vlad). Eval questions: [eval/questions.jsonl](eval/questions.jsonl).

## Stack

- FastAPI + SQLModel + SQLite
- Qdrant (Docker)
- Next.js debug UI (rewrites `/api/*` → FastAPI)

## Run

Copy `.env.example` to `.env` and set `OPENAI_API_KEY`.

Qdrant in Docker; API on the host (avoids pip SSL issues inside the slim image). API-in-Compose is `docker compose --profile full up --build`.

```powershell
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

Open [http://localhost:3000](http://localhost:3000). Click **Seed + ingest Vlad** (docs + style examples). Re-ingest after pulling retrieval changes so headings are in the vectors. **vlad-01** should cite Fasted cardio and list style examples in the trace (not as citations). **vlad-09** should refuse with no chat call.

The score gate reads the best **dense cosine in the prefetch of 20**, not the RRF top-5. RRF only orders the prompt. Citations stay empty unless the answer names `[n]`. Style examples below the same 0.42 cosine floor are dropped.

Admin: [http://localhost:3000/admin](http://localhost:3000/admin) — upload, preview chunks, delete. Deleting a doc must stop it from being retrieved.

API only (no Docker), from the repo root, after `python -m venv api/.venv` and `api/.venv\Scripts\pip install -r api/requirements.txt`:

```powershell
api\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --app-dir api --port 8000
```

Qdrant pill stays red until `docker compose up` is running.
