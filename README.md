# Ask the Trainer

RAG app: ask **Vlad** (synthetic seed coach) a fitness/nutrition question. Answers are grounded in his docs, cited, and refused when retrieval is too weak.

**Now:** one working coach. `trainer_id` is on the data model so more coaches can be added later without a rewrite.

Plan: [PLAN.md](PLAN.md). Seed: [data/trainers/vlad](data/trainers/vlad). Eval questions: [eval/questions.jsonl](eval/questions.jsonl).

Stack (when we scaffold): FastAPI + Qdrant + Next.js. See PLAN.md Stage 0.
