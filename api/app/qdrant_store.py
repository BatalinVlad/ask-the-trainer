"""Qdrant collection + payload index. Named dense + sparse vectors."""

from __future__ import annotations

from uuid import UUID

from qdrant_client import QdrantClient
from qdrant_client.http import models as qmodels

from app.config import get_settings

COLLECTION = "chunks"
DENSE_NAME = "dense"
SPARSE_NAME = "sparse"

_client: QdrantClient | None = None


def get_client() -> QdrantClient:
    global _client
    if _client is None:
        _client = QdrantClient(url=get_settings().qdrant_url, timeout=30.0)
    return _client


def trainer_filter(trainer_id: UUID) -> qmodels.Filter:
    return qmodels.Filter(
        must=[
            qmodels.FieldCondition(
                key="trainer_id",
                match=qmodels.MatchValue(value=str(trainer_id)),
            )
        ]
    )


def ensure_collection() -> None:
    settings = get_settings()
    client = get_client()
    names = {c.name for c in client.get_collections().collections}
    if COLLECTION not in names:
        client.create_collection(
            collection_name=COLLECTION,
            vectors_config={
                DENSE_NAME: qmodels.VectorParams(
                    size=settings.embed_dims,
                    distance=qmodels.Distance.COSINE,
                )
            },
            sparse_vectors_config={
                SPARSE_NAME: qmodels.SparseVectorParams(),
            },
        )
    for field in ("trainer_id", "doc_id"):
        try:
            client.create_payload_index(
                collection_name=COLLECTION,
                field_name=field,
                field_schema=qmodels.PayloadSchemaType.KEYWORD,
            )
        except Exception:
            pass


def points_count() -> int:
    try:
        info = get_client().get_collection(COLLECTION)
        return int(info.points_count or 0)
    except Exception:
        return 0


def delete_doc_points(trainer_id: UUID, doc_id: UUID) -> None:
    get_client().delete(
        collection_name=COLLECTION,
        points_selector=qmodels.FilterSelector(
            filter=qmodels.Filter(
                must=[
                    qmodels.FieldCondition(
                        key="trainer_id",
                        match=qmodels.MatchValue(value=str(trainer_id)),
                    ),
                    qmodels.FieldCondition(
                        key="doc_id",
                        match=qmodels.MatchValue(value=str(doc_id)),
                    ),
                ]
            )
        ),
    )


def upsert_points(points: list[qmodels.PointStruct]) -> None:
    if not points:
        return
    get_client().upsert(collection_name=COLLECTION, points=points)
