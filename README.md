# Ask the Trainer

RAG app: ask **Vlad** (synthetic seed coach) a fitness/nutrition question. Answers are grounded in his docs, cited, and refused when retrieval is too weak.

This slice is **Stage 1: Vlad RAG**. Seed ingests the synthetic docs into Qdrant. `/ask` hybrid-searches with a `trainer_id` filter, refuses below the score gate (no chat call), otherwise answers with citations. The UI is a debug console (health, eval chips, chunk preview, traces), not a chat skin.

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

Open [http://localhost:3000](http://localhost:3000). Status pills should show API + Qdrant + OpenAI key. Click **Seed + ingest Vlad**, then eval chip **vlad-01**, then **Ask**. The trace should cite Fasted cardio. **vlad-09** (thyroid) should refuse.

API only (no Docker), from the repo root, after `python -m venv api/.venv` and `api/.venv\Scripts\pip install -r api/requirements.txt`:

```powershell
api\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --app-dir api --port 8000
```

Qdrant pill stays red until `docker compose up` is running.
