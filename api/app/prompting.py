"""Facts-only prompt. Style examples stay out until week 2."""

from __future__ import annotations

import re

from app.llm import REFUSAL

CITE_RE = re.compile(r"\[(\d+)\]")


def build_messages(question: str, chunks: list[dict]) -> list[dict[str, str]]:
    numbered = []
    for i, chunk in enumerate(chunks, start=1):
        heading = chunk["heading_path"]
        title = chunk["doc_title"]
        numbered.append(f"[{i}] {title} > {heading}\n{chunk['text']}")
    context = "\n\n".join(numbered)
    system = (
        "You answer as coach Vlad using ONLY the numbered context chunks.\n"
        f"If the context does not contain the answer, reply with exactly: {REFUSAL}\n"
        "Cite supporting chunks as [1], [2] matching the chunk numbers.\n"
        "Do not invent personal calorie targets, medical diagnoses, lab interpretations, "
        "or another coach's protocol.\n"
        "Do not use information that is not in the context. Keep answers short."
    )
    user = f"Context:\n{context}\n\nQuestion: {question}"
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


def citations_from_answer(answer: str, chunks: list[dict]) -> list[dict]:
    if answer.strip() == REFUSAL:
        return []
    indexes: list[int] = []
    for match in CITE_RE.finditer(answer):
        n = int(match.group(1))
        if 1 <= n <= len(chunks) and n not in indexes:
            indexes.append(n)
    if not indexes:
        indexes = list(range(1, len(chunks) + 1))
    citations = []
    for n in indexes:
        chunk = chunks[n - 1]
        text = chunk["text"]
        snippet = text if len(text) <= 280 else text[:277].rstrip() + "..."
        citations.append(
            {
                "doc_title": chunk["doc_title"],
                "heading_path": chunk["heading_path"],
                "chunk_index": chunk["chunk_index"],
                "snippet": snippet,
            }
        )
    return citations
