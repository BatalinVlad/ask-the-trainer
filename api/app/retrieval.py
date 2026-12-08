"""Hybrid search. Every query filters trainer_id; there is no unfiltered path."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from qdrant_client.http import models as qmodels

from app.config import get_settings
from app.llm import embed_query
from app.qdrant_store import (
    COLLECTION,
    DENSE_NAME,
    SPARSE_NAME,
    STYLE_COLLECTION,
    ensure_collection,
    get_client,
    trainer_filter,
)
from app.sparse import text_to_sparse

PREFETCH = 20
RRF_K = 60


@dataclass
class SearchResult:
    chunks: list[dict]
    max_score: float


def search(
    *,
    trainer_id: UUID,
    question: str,
    top_k: int | None = None,
    query_dense: list[float] | None = None,
) -> SearchResult:
    if trainer_id is None:
        raise ValueError("trainer_id is required")
    settings = get_settings()
    limit = top_k or settings.top_k
    ensure_collection()
    client = get_client()
    filt = trainer_filter(trainer_id)
    dense = query_dense if query_dense is not None else embed_query(question)
    sparse = text_to_sparse(question)

    dense_hits = client.query_points(
        collection_name=COLLECTION,
        query=dense,
        using=DENSE_NAME,
        query_filter=filt,
        limit=PREFETCH,
        with_payload=True,
    ).points

    sparse_hits = []
    if sparse is not None:
        sparse_hits = client.query_points(
            collection_name=COLLECTION,
            query=sparse,
            using=SPARSE_NAME,
            query_filter=filt,
            limit=PREFETCH,
            with_payload=True,
        ).points

    dense_scores = {str(p.id): float(p.score) for p in dense_hits}
    fused_ids = _rrf([dense_hits, sparse_hits] if sparse_hits else [dense_hits])
    # Gate on the best dense cosine in the prefetch. RRF only orders the prompt.
    max_score = max(dense_scores.values()) if dense_scores else 0.0

    by_id = {str(p.id): p for p in dense_hits}
    for point in sparse_hits:
        by_id.setdefault(str(point.id), point)

    chunks: list[dict] = []
    for pid in fused_ids[:limit]:
        point = by_id[pid]
        payload = point.payload or {}
        chunks.append(
            {
                "id": pid,
                "score": dense_scores.get(pid, 0.0),
                "rrf_rank": len(chunks) + 1,
                "trainer_id": payload.get("trainer_id", ""),
                "trainer_slug": payload.get("trainer_slug", ""),
                "doc_title": payload.get("doc_title", ""),
                "filename": payload.get("filename", ""),
                "heading_path": payload.get("heading_path", ""),
                "chunk_index": payload.get("chunk_index", 0),
                "text": payload.get("text", ""),
                "doc_id": payload.get("doc_id", ""),
            }
        )
    return SearchResult(chunks=chunks, max_score=max_score)


def list_chunks(*, trainer_id: UUID, doc_id: UUID | None = None) -> list[dict]:
    ensure_collection()
    must = [
        qmodels.FieldCondition(
            key="trainer_id",
            match=qmodels.MatchValue(value=str(trainer_id)),
        )
    ]
    if doc_id is not None:
        must.append(
            qmodels.FieldCondition(
                key="doc_id",
                match=qmodels.MatchValue(value=str(doc_id)),
            )
        )
    rows: list[dict] = []
    offset = None
    client = get_client()
    while True:
        points, offset = client.scroll(
            collection_name=COLLECTION,
            scroll_filter=qmodels.Filter(must=must),
            limit=100,
            offset=offset,
            with_payload=True,
            with_vectors=False,
        )
        for point in points:
            payload = point.payload or {}
            rows.append(
                {
                    "id": str(point.id),
                    "trainer_id": payload.get("trainer_id", ""),
                    "trainer_slug": payload.get("trainer_slug", ""),
                    "doc_id": payload.get("doc_id", ""),
                    "doc_title": payload.get("doc_title", ""),
                    "filename": payload.get("filename", ""),
                    "heading_path": payload.get("heading_path", ""),
                    "chunk_index": payload.get("chunk_index", 0),
                    "text": payload.get("text", ""),
                }
            )
        if offset is None:
            break
    rows.sort(key=lambda r: (r["filename"], r["chunk_index"]))
    return rows


def search_style_examples(
    *,
    trainer_id: UUID,
    question: str,
    top_k: int | None = None,
    query_dense: list[float] | None = None,
) -> list[dict]:
    if trainer_id is None:
        raise ValueError("trainer_id is required")
    settings = get_settings()
    limit = top_k or settings.style_top_k
    ensure_collection()
    dense = query_dense if query_dense is not None else embed_query(question)
    hits = get_client().query_points(
        collection_name=STYLE_COLLECTION,
        query=dense,
        using=DENSE_NAME,
        query_filter=trainer_filter(trainer_id),
        limit=limit,
        with_payload=True,
    ).points
    floor = settings.score_threshold
    rows: list[dict] = []
    for point in hits:
        score = float(point.score)
        if score < floor:
            continue
        payload = point.payload or {}
        rows.append(
            {
                "id": str(point.id),
                "score": score,
                "trainer_id": payload.get("trainer_id", ""),
                "trainer_slug": payload.get("trainer_slug", ""),
                "question": payload.get("question", ""),
                "answer": payload.get("answer", ""),
                "example_index": payload.get("example_index", 0),
            }
        )
    return rows


def _rrf(ranked_lists: list[list]) -> list[str]:
    scores: dict[str, float] = {}
    for ranked in ranked_lists:
        for rank, point in enumerate(ranked, start=1):
            pid = str(point.id)
            scores[pid] = scores.get(pid, 0.0) + 1.0 / (RRF_K + rank)
    return [pid for pid, _ in sorted(scores.items(), key=lambda item: item[1], reverse=True)]
