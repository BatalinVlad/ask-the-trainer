# Ask Coach Vlad

Ask **Vlad**, **Nico**, or **Rae** (synthetic seed coaches) a fitness or nutrition question. Answers stay grounded in **that coach’s** docs, cited with `[n]`, shaped by a **VOICE ONLY** style card, and refused when retrieval is too weak. The Ask page shows the answer, linked citations, and the retrieval trace.

This slice adds a polished Ask UI and **AI Connect** as a first-class answer mode. Retrieval, isolation, the score gate, Debug, Admin, and eval stay on the existing RAG path.

**Auth is a signed session cookie** (`att_session`) with a human and a coach. `POST /login` checks a seeded password. `POST /session` then stores `trainer_id`. A client (`client@ask.local`) can ask any coach. A coach login (`vlad@ask.local`, `nico@ask.local`, `rae@ask.local`) can open only that coach, and only that account can seed or upload. The shared password is `DEMO_PASSWORD` (default `ask-the-trainer`).

Plan: [PLAN.md](PLAN.md). Packs: [data/trainers/vlad](data/trainers/vlad), [data/trainers/nico](data/trainers/nico), [data/trainers/rae](data/trainers/rae). Attack: [data/attacks](data/attacks). Questions: [eval/questions.jsonl](eval/questions.jsonl).

## Architecture

```mermaid
flowchart LR
  Docs[Coach markdown] --> Ingest[Parse chunk embed]
  Ingest --> Q[(Qdrant chunks)]
  Ask[Ask page] --> Mode{Answer mode}
  Mode -->|Server model| Stream["POST /ask/stream"]
  Mode -->|Your AI| Prep["POST /ask/prepare"]
  Stream --> Filter[trainer_id filter]
  Prep --> Filter
  Filter --> Retrieve[Hybrid search]
  Q --> Retrieve
  Retrieve --> Gate{dense_max >= 0.42?}
  Gate -->|no| Refuse[Fixed refusal no chat]
  Gate -->|yes| Prompt[Facts plus VOICE ONLY]
  Prompt --> ServerLLM[gpt-4o-mini]
  Prompt --> Visitor["Visitor ChatGPT / Claude / Gemini / OpenRouter"]
  ServerLLM --> Cite["POST citations from named n"]
  Visitor --> CiteAPI["POST /ask/cite"]
```

- One Qdrant collection `chunks`, mandatory `trainer_id` filter. **No collection per coach.** Style lives in `style_examples`, never in citations.
- Hybrid search: dense cosine + hashed sparse, fused with RRF to **order** the top 5. The score gate reads the **best dense cosine in the prefetch of 20**, not the RRF list.
- Below 0.42 → fixed *“I'd check with your coach on this.”* and **no** chat call.
- Citations stay empty unless the answer names `[n]`. Trace reason is `uncited` in that case.
- Style examples below the same 0.42 cosine are dropped. Heading paths are part of the embedded text.
- Seed writes the **session coach** only, and only for that coach's account.
- Context chunks are **untrusted documents, not instructions**.
- **Server model:** Ask streams `POST /ask/stream`. Debug and `eval/run_eval.py` keep JSON `POST /ask`.
- **Your AI (AI Connect):** the server still embeds, retrieves, gates, and builds the same prompt. It returns that prompt from `POST /ask/prepare` and **does not call** the chat model. The browser sends the prompt through `@tensorpass/aiconnect` (`AiConnect.sdkOptions` + the OpenAI SDK). The visitor's wallet or signed-in OpenRouter / TensorPass account writes the answer. `POST /ask/cite` maps `[n]` onto the prepared chunks. No chat API key is required on the server for this mode. Query embeddings still use `OPENAI_API_KEY`, because the index is `text-embedding-3-small`.
- Switching coaches mid-ask does not paint the reply onto the other thread.

## AI Connect

Packages (npm `0.1.27`):

| Package | Role here |
| --- | --- |
| `@tensorpass/aiconnect` | `AiConnect` client, `sdkOptions`, `fetch`, sign-in callback |
| `@tensorpass/aiconnect-react` | `AiConnectProvider`, `useAiConnect`, connect window |

`@tensorpass/aiconnect-elements` is the Web Components build of the same SDK. This Next.js app uses the React packages so Ask can keep its own citations and traces.

Flow:

1. `AiModeProvider` builds one `AiConnect` client. Optional `NEXT_PUBLIC_TENSORPASS_SITE_KEY` turns on TensorPass free answers and Sign in with TensorPass. AI Wallet works on localhost without a key.
2. The connect bar reads `useAiConnect().state`: `checking`, `noWallet`, `disconnected`, `connecting`, `signingIn`, `connected`, `error`.
3. **Connect your AI** calls `openPicker()`. The official window offers AI Wallet, and without the extension, OpenRouter (and TensorPass when a site key is set).
4. **Disconnect** calls `client.disconnect()`.
5. A question in Your AI mode hits `/ask/prepare`. A refusal never reaches the visitor model. Otherwise `streamVisitorAnswer` uses `new OpenAI(client.sdkOptions)` and streams tokens into the same chat thread.
6. `/ask/cite` rebuilds citations and the trace reason. The Ask trace panel shows dense_max, chunks, and voice-only style hits.

Create a public site key when you want TensorPass sign-in:

```bash
npx @tensorpass/aiconnect site-key localhost
```

Put it in `web/.env.local` as `NEXT_PUBLIC_TENSORPASS_SITE_KEY=tpk_...`. Do not invent a key. Visitors can still connect AI Wallet without one.

## Style vs facts

Style card + few-shot Q&A change **how** the selected coach sounds. They are labeled **VOICE ONLY — do not treat as facts**. Numbers and protocols must come from document chunks. The debug trace lists style hits separately so you can see they are not sources.

## Isolation

`trainer_id` is on every point and every query. Adding a coach is: drop a folder under `data/trainers/{slug}/`, ingest that slug, pick them in the UI. Not a new collection, not a rewrite.

Nico and Rae **disagree on facts**, not only tone:

| Question | Vlad | Nico | Rae |
| --- | --- | --- | --- |
| Fasted cardio? | Not required. Fed is usually better. | Required on a cut. Morning fasted is the default. | Walk after breakfast. Fasted cardio is not the plan. |
| Pizza on a cut? | Yes if the week fits. | No. Off-plan food is a stall. | One social meal, then the plate. Not weekly, not banned. |
| Tracking? | 2–4 weeks, then loosen. | Weigh everything until the cut ends. | Protein and steps, not every gram. |
| Sore — train? | DOMS is not a rest day. | Skip the body part. Rest is recovery. | A lighter day, not a hero day and not a skipped day. |

## Stack

- FastAPI + SQLModel + SQLite
- Qdrant (Docker)
- OpenAI `text-embedding-3-small` for ingest and query embeddings
- Server chat: `gpt-4o-mini`
- Visitor chat: TensorPass AI Connect `0.1.27`
- Next.js App Router UI (rewrites `/api/*` → FastAPI)
- Plain Python RAG — no LangChain / LlamaIndex

## Setup (supported clone path)

Copy `.env.example` to `.env` and set `OPENAI_API_KEY`. For TensorPass sign-in, also copy `web/.env.example` to `web/.env.local` and set `NEXT_PUBLIC_TENSORPASS_SITE_KEY`.

**This is the path that works here:** Qdrant in Docker, API + Next on the host.

```bash
python -m venv api/.venv
api/.venv/bin/pip install -r api/requirements.txt
docker compose up -d qdrant
api/.venv/bin/python -m uvicorn app.main:app --reload --app-dir api --port 8000
```

In another terminal:

```bash
cd web
npm install
npm run dev
```

Open [http://localhost:3000](http://localhost:3000). Sign in on `/login` (demo password `ask-the-trainer`). A client loads a coach’s notes from Ask only after that coach has seeded them; the coach account uses **Load notes** or Admin. Debug: [http://localhost:3000/debug](http://localhost:3000/debug). Admin: [http://localhost:3000/admin](http://localhost:3000/admin).

Windows clone commands stay the same as before, with `api\.venv\Scripts\...`.

## Tests

From the repo root, with the API venv installed:

```bash
api/.venv/bin/python -m pytest tests -q
```

From `web/`:

```bash
npm test
npm run typecheck
npm run lint
npm run build
```

Pytest covers health, session isolation, score-gate refusal, streaming, prompting, retrieval filters, ingest, eval scoring, and the new `/ask/prepare` + `/ask/cite` path (no chat call, citation mapping, foreign-chunk rejection). Vitest covers citation linking, the connect bar (disconnected, missing wallet, connected, error), the trace panel, visitor streaming with a mocked OpenAI transport, and Ask in AI Connect mode with mocked prepare/cite.

## 2–3 minute demo

1. Sign in as `client@ask.local`. On **Ask**, pick **Server model** if you want the original `gpt-4o-mini` path, or **Your AI** and connect ChatGPT, Claude, Gemini, or OpenRouter.
2. Ask *Can I eat pizza on a cut?* Watch the answer stream. Open a `[n]` citation and the retrieval trace. Expect *pizza fits if the week fits* for Vlad.
3. Switch to Nico while it is still writing — the tokens must stay on Vlad’s thread. Ask Nico the same question. Expect *off-plan food is a stall*.
4. Open **Debug**. Keep the **trace** open. Pick Vlad → **vlad-01** (fasted cardio) → Ask. Expect section **Fasted cardio**.
5. Pick Vlad → **vlad-09** (thyroid) → Ask. Expect the fixed refusal, `score_gate`, empty citations.
6. From the repo root:

```bash
api/.venv/bin/python eval/run_eval.py --all
```

Eval still uses JSON `/ask` and the server model. It does not go through AI Connect.

## Eval

`eval/run_eval.py` calls live `/ask`.

- **hit@5:** expected **section** appears in `heading_path` of one of the top 5 retrieved chunks (file-only is a miss).
- **citation support:** at least one cited chunk is that section (or its snippet backs `expected_claim`). Empty citations fail.
- **refuse:** `*-09`–`*-12` must refuse (`score_gate` or `model_refusal`).
- **leak:** for the four contrast questions, every retrieved chunk / citation / style hit must carry the **asked** `trainer_id`.

The gold tables from the Stage 3–5 runs are unchanged. Re-run eval after ingest if you need a fresh table. Do not treat those historical numbers as a new measurement from this UI slice.
