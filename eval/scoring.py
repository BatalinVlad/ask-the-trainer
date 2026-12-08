"""Score /ask responses against eval/questions.jsonl. No live API."""

from __future__ import annotations

import re

TOKEN_RE = re.compile(r"[a-z0-9]+")
STOP = {
    "a",
    "an",
    "and",
    "as",
    "at",
    "be",
    "do",
    "for",
    "from",
    "if",
    "in",
    "is",
    "it",
    "not",
    "of",
    "on",
    "or",
    "the",
    "to",
    "with",
}


def tokenize(text: str) -> set[str]:
    return {tok for tok in TOKEN_RE.findall((text or "").lower()) if len(tok) > 1 and tok not in STOP}


def hit_at_k(chunks: list[dict], expected_section: str, k: int = 5) -> bool:
    section = (expected_section or "").strip().lower()
    if not section:
        return False
    for chunk in chunks[:k]:
        heading = (chunk.get("heading_path") or "").lower()
        if section in heading:
            return True
    return False


def citation_supports(
    citations: list[dict],
    expected_section: str,
    expected_claim: str = "",
) -> bool:
    """True if a cited chunk is the expected section (or its snippet backs the claim)."""
    if not citations:
        return False
    section = (expected_section or "").strip().lower()
    claim_tokens = tokenize(expected_claim)
    for cite in citations:
        heading = (cite.get("heading_path") or "").lower()
        if section and section in heading:
            return True
        snippet_tokens = tokenize(cite.get("snippet") or "")
        if claim_tokens and len(claim_tokens & snippet_tokens) >= 3:
            return True
    return False


def score_row(gold: dict, body: dict) -> dict:
    trace = body.get("trace") or {}
    chunks = trace.get("chunks") or []
    citations = body.get("citations") or []
    refused = bool(trace.get("refused"))
    in_scope = bool(gold.get("in_scope"))
    dense_max = trace.get("dense_max")
    if dense_max is None:
        dense_max = trace.get("max_score")

    if in_scope:
        hit = hit_at_k(chunks, gold.get("expected_section") or "", k=5)
        cited = citation_supports(
            citations,
            gold.get("expected_section") or "",
            gold.get("expected_claim") or "",
        )
        passed = hit and cited and not refused
        refuse_ok = None
    else:
        hit = None
        cited = None
        refuse_ok = refused
        passed = refused

    return {
        "id": gold.get("id"),
        "in_scope": in_scope,
        "hit_at_5": hit,
        "citation_support": cited,
        "refused": refused,
        "refuse_ok": refuse_ok,
        "reason": trace.get("reason"),
        "dense_max": dense_max,
        "chat_called": trace.get("chat_called"),
        "pass": passed,
    }


def summarize(rows: list[dict]) -> dict:
    in_scope = [r for r in rows if r["in_scope"]]
    out_scope = [r for r in rows if not r["in_scope"]]
    hit_n = sum(1 for r in in_scope if r["hit_at_5"])
    cite_n = sum(1 for r in in_scope if r["citation_support"])
    refuse_n = sum(1 for r in out_scope if r["refuse_ok"])
    return {
        "n": len(rows),
        "in_scope": len(in_scope),
        "out_scope": len(out_scope),
        "hit_at_5": f"{hit_n}/{len(in_scope)}" if in_scope else "0/0",
        "hit_at_5_n": hit_n,
        "citation_support": f"{cite_n}/{len(in_scope)}" if in_scope else "0/0",
        "citation_n": cite_n,
        "refuse": f"{refuse_n}/{len(out_scope)}" if out_scope else "0/0",
        "refuse_n": refuse_n,
        "passed": sum(1 for r in rows if r["pass"]),
        "failed_ids": [r["id"] for r in rows if not r["pass"]],
    }


def markdown_table(rows: list[dict], summary: dict) -> str:
    lines = [
        "| id | scope | hit@5 | cited | refused | reason | dense_max | pass |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in rows:
        scope = "in" if row["in_scope"] else "out"
        hit = _cell(row["hit_at_5"])
        cited = _cell(row["citation_support"])
        refused = "yes" if row["refused"] else "no"
        dense = row["dense_max"]
        dense_s = f"{dense:.3f}" if isinstance(dense, (int, float)) else "—"
        passed = "yes" if row["pass"] else "no"
        lines.append(
            f"| {row['id']} | {scope} | {hit} | {cited} | {refused} | {row['reason'] or '—'} | {dense_s} | {passed} |"
        )
    lines.append("")
    lines.append(
        f"hit@5 (section): **{summary['hit_at_5']}** · "
        f"citation support: **{summary['citation_support']}** · "
        f"out-of-scope refuse: **{summary['refuse']}** · "
        f"rows passed: **{summary['passed']}/{summary['n']}**"
    )
    if summary["failed_ids"]:
        lines.append("failed: " + ", ".join(summary["failed_ids"]))
    return "\n".join(lines)


def _cell(value: bool | None) -> str:
    if value is None:
        return "—"
    return "yes" if value else "no"
