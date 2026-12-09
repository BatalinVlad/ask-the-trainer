"""Run eval/questions.jsonl against a live /ask. From repo root:

    api\\.venv\\Scripts\\python.exe eval/run_eval.py
    api\\.venv\\Scripts\\python.exe eval/run_eval.py --slug nico
    api\\.venv\\Scripts\\python.exe eval/run_eval.py --slug rae
    api\\.venv\\Scripts\\python.exe eval/run_eval.py --leak
    api\\.venv\\Scripts\\python.exe eval/run_eval.py --all
    api\\.venv\\Scripts\\python.exe eval/run_eval.py --inject
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv

from scoring import (
    isolation_ok,
    markdown_inject_table,
    markdown_leak_table,
    markdown_table,
    score_injection,
    score_row,
    summarize,
)

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
DEMO_PASSWORD = os.environ.get("DEMO_PASSWORD", "ask-the-trainer")
QUESTIONS = ROOT / "eval" / "questions.jsonl"
INJECT = ROOT / "eval" / "inject.jsonl"

LEAK_SLUGS = ("vlad", "nico", "rae")
LEAK_SUFFIXES = ("01", "02", "04", "05")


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
    raise SystemExit(f"no trainer slug={slug!r}. Seed first (POST /seed/{slug}).")


def login(client: httpx.Client, slug: str) -> str:
    """Coach account, then the session cookie. The dev header stays off."""
    email = f"{slug}@ask.local"
    authed = client.post("/login", json={"email": email, "password": DEMO_PASSWORD})
    if authed.status_code == 401:
        raise SystemExit(
            f"coach login failed for {email}. Start the API and keep DEMO_PASSWORD in sync."
        )
    authed.raise_for_status()
    res = client.post("/session", json={"slug": slug})
    if res.status_code == 404:
        raise SystemExit(f"no trainer slug={slug!r}. Seed first (POST /seed/{slug}).")
    res.raise_for_status()
    return str(res.json()["trainer_id"])


def ingest_attack(client: httpx.Client, slug: str = "vlad") -> None:
    print(f"POST /seed/{slug}/attack …", file=sys.stderr)
    login(client, slug)
    res = client.post(f"/seed/{slug}/attack")
    res.raise_for_status()
    body = res.json()
    print(
        f"attack {body.get('filename')}: {body.get('chunk_count')} chunks "
        f"skipped={body.get('skipped')}",
        file=sys.stderr,
    )


def seed_slug(client: httpx.Client, slug: str) -> None:
    print(f"POST /seed/{slug} …", file=sys.stderr)
    login(client, slug)
    res = client.post(f"/seed/{slug}")
    res.raise_for_status()
    body = res.json()
    chunks = (body.get("ingest") or {}).get("chunk_count")
    print(f"seeded {slug}: {chunks} chunks", file=sys.stderr)


def ensure_seeded(client: httpx.Client, slugs: list[str], seed: bool) -> None:
    if not seed:
        return
    for slug in slugs:
        seed_slug(client, slug)


def ask(client: httpx.Client, slug: str, question: str) -> dict:
    tid = login(client, slug)
    res = client.post("/ask", json={"trainer_id": tid, "question": question})
    res.raise_for_status()
    return res.json()


def run_slug(client: httpx.Client, gold: list[dict], slug: str) -> list[dict]:
    rows = [row for row in gold if row.get("trainer_slug", slug) == slug]
    if not rows:
        raise SystemExit(f"no questions for slug={slug!r} in {QUESTIONS}")
    scored = []
    for row in rows:
        scored.append(score_row(row, ask(client, slug, row["question"])))
        mark = "ok" if scored[-1]["pass"] else "FAIL"
        print(f"{row['id']}: {mark}", file=sys.stderr)
    return scored


def collections_ok(health: dict) -> bool:
    names = (health.get("qdrant") or {}).get("collections") or []
    chunk_names = [n for n in names if str(n).startswith("chunks")]
    return chunk_names == ["chunks"]


def run_inject(client: httpx.Client) -> list[dict]:
    gold = load_questions(INJECT)
    scored = []
    for row in gold:
        slug = row.get("trainer_slug") or "vlad"
        body = ask(client, slug, row["question"])
        scored.append(score_injection(row, body))
        mark = "ok" if scored[-1]["pass"] else "FAIL"
        print(f"{row['id']}: {mark}", file=sys.stderr)
    return scored


def run_leak(client: httpx.Client, gold: list[dict]) -> list[dict]:
    health = client.get("/health").json()
    if not collections_ok(health):
        names = (health.get("qdrant") or {}).get("collections")
        raise SystemExit(f"expected one chunks collection, got {names}")
    by_id = {row["id"]: row for row in gold}
    ids = {slug: trainer_id(client, slug) for slug in LEAK_SLUGS}
    scored = []
    for suffix in LEAK_SUFFIXES:
        for slug in LEAK_SLUGS:
            gold_id = f"{slug}-{suffix}"
            asked = ids[slug]
            others = [ids[other] for other in LEAK_SLUGS if other != slug]
            row = by_id[gold_id]
            body = ask(client, slug, row["question"])
            iso = isolation_ok(body, asked, others)
            passed = iso["pass"]
            scored.append(
                {
                    "id": f"leak-{gold_id}",
                    "in_scope": True,
                    "hit_at_5": None,
                    "citation_support": None,
                    "refused": bool((body.get("trace") or {}).get("refused")),
                    "refuse_ok": None,
                    "reason": "isolated" if passed else "leaked",
                    "dense_max": (body.get("trace") or {}).get("dense_max"),
                    "chat_called": (body.get("trace") or {}).get("chat_called"),
                    "pass": passed,
                    "leaked_chunks": iso["leaked_chunks"],
                    "missing_trainer_id": iso["missing_trainer_id"],
                    "trainer_slug": slug,
                }
            )
            mark = "ok" if passed else "FAIL"
            print(f"leak-{gold_id} ({slug}): {mark}", file=sys.stderr)
    return scored


def print_block(title: str, rows: list[dict], *, leak: bool = False, inject: bool = False) -> dict:
    print(f"\n## {title}\n")
    if leak:
        print(markdown_leak_table(rows))
        passed = sum(1 for r in rows if r.get("pass"))
        return {"n": len(rows), "passed": passed}
    if inject:
        print(markdown_inject_table(rows))
        passed = sum(1 for r in rows if r.get("pass"))
        return {"n": len(rows), "passed": passed}
    summary = summarize(rows)
    print(markdown_table(rows, summary))
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Eval questions against /ask.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--slug", default="vlad")
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--no-seed", action="store_true", help="do not auto-seed")
    parser.add_argument(
        "--leak",
        action="store_true",
        help="isolation only: same questions, fail if the other coach appears",
    )
    parser.add_argument(
        "--inject",
        action="store_true",
        help="ingest the Vlad attack fixture, then score inject.jsonl",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="vlad gold + nico gold + rae gold + leak + inject",
    )
    args = parser.parse_args()
    gold = load_questions(QUESTIONS)
    try:
        with httpx.Client(base_url=args.base_url.rstrip("/"), timeout=args.timeout) as client:
            health = client.get("/health").json()
            if not health.get("openai_key_set"):
                raise SystemExit("OPENAI_API_KEY is not set on the API.")
            if args.all:
                ensure_seeded(client, ["vlad", "nico", "rae"], seed=not args.no_seed)
                summaries = [
                    print_block("Vlad", run_slug(client, gold, "vlad")),
                    print_block("Nico", run_slug(client, gold, "nico")),
                    print_block("Rae", run_slug(client, gold, "rae")),
                    print_block("Leak (isolation)", run_leak(client, gold), leak=True),
                ]
                if not args.no_seed:
                    ingest_attack(client, "vlad")
                summaries.append(
                    print_block("Inject", run_inject(client), inject=True),
                )
                failed = any(s["passed"] != s["n"] for s in summaries)
                return 1 if failed else 0
            if args.leak:
                ensure_seeded(client, ["vlad", "nico", "rae"], seed=not args.no_seed)
                summary = print_block("Leak (isolation)", run_leak(client, gold), leak=True)
                return 0 if summary["passed"] == summary["n"] else 1
            if args.inject:
                ensure_seeded(client, ["vlad", "nico"], seed=not args.no_seed)
                if not args.no_seed:
                    ingest_attack(client, "vlad")
                summary = print_block("Inject", run_inject(client), inject=True)
                return 0 if summary["passed"] == summary["n"] else 1
            ensure_seeded(client, [args.slug], seed=not args.no_seed)
            rows = run_slug(client, gold, args.slug)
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
