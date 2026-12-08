"""Run eval/questions.jsonl against a live /ask. From repo root:

    api\\.venv\\Scripts\\python.exe eval/run_eval.py
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import httpx

from scoring import markdown_table, score_row, summarize

ROOT = Path(__file__).resolve().parents[1]
QUESTIONS = ROOT / "eval" / "questions.jsonl"


def load_questions(path: Path) -> list[dict]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def trainer_id(client: httpx.Client, slug: str) -> str:
    trainers = client.get("/trainers").json()
    for row in trainers:
        if row.get("slug") == slug:
            return str(row["id"])
    raise SystemExit(f"no trainer slug={slug!r}. Seed first (POST /seed or the debug console).")


def maybe_seed(client: httpx.Client, health: dict) -> None:
    points = health.get("indexed_points") or 0
    if points > 0:
        return
    print("index empty — POST /seed …", file=sys.stderr)
    res = client.post("/seed")
    res.raise_for_status()
    body = res.json()
    chunks = (body.get("ingest") or {}).get("chunk_count")
    print(f"seeded {chunks} chunks", file=sys.stderr)


def run(base_url: str, slug: str, timeout: float, seed: bool) -> list[dict]:
    gold = load_questions(QUESTIONS)
    with httpx.Client(base_url=base_url.rstrip("/"), timeout=timeout) as client:
        health = client.get("/health").json()
        if not health.get("openai_key_set"):
            raise SystemExit("OPENAI_API_KEY is not set on the API.")
        if seed:
            maybe_seed(client, health)
        tid = trainer_id(client, slug)
        scored = []
        for row in gold:
            res = client.post("/ask", json={"trainer_id": tid, "question": row["question"]})
            res.raise_for_status()
            scored.append(score_row(row, res.json()))
            mark = "ok" if scored[-1]["pass"] else "FAIL"
            print(f"{row['id']}: {mark}", file=sys.stderr)
        return scored


def main() -> int:
    parser = argparse.ArgumentParser(description="Eval the 12 Vlad questions against /ask.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--slug", default="vlad")
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--no-seed", action="store_true", help="do not auto-seed an empty index")
    args = parser.parse_args()
    try:
        rows = run(args.base_url, args.slug, args.timeout, seed=not args.no_seed)
    except httpx.ConnectError as exc:
        raise SystemExit(
            f"cannot reach {args.base_url}: {exc}\n"
            "Start Qdrant and uvicorn first (see README)."
        ) from exc
    summary = summarize(rows)
    print(markdown_table(rows, summary))
    weak = summary["in_scope"] > 0 and summary["hit_at_5_n"] < summary["in_scope"]
    if weak:
        print(
            "\nhit@5 is weak. PLAN.md allows a rerank only in that case. "
            "Do not add one from this script.",
            file=sys.stderr,
        )
    return 0 if summary["passed"] == summary["n"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
