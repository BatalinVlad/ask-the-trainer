"""Qdrant collections + payload indexes. Named dense + sparse vectors."""

from __future__ import annotations

from uuid import UUID

from qdrant_client import QdrantClient
from qdrant_client.http import models as qmodels

from app.config import get_settings

COLLECTION = "chunks"
STYLE_COLLECTION = "style_examples"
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


def _sparse_params() -> qmodels.SparseVectorParams:
    return qmodels.SparseVectorParams(modifier=qmodels.Modifier.IDF)


def _sparse_idf_enabled(name: str) -> bool:
    info = get_client().get_collection(name)
    sparse = info.config.params.sparse_vectors or {}
    cfg = sparse.get(SPARSE_NAME)
    if cfg is None or cfg.modifier is None:
        return False
    return str(cfg.modifier).lower() == "idf"


def _ensure_named_collection(name: str, *, sparse: bool) -> None:
    settings = get_settings()
    client = get_client()
    names = {c.name for c in client.get_collections().collections}
    if name not in names:
        vectors = {
            DENSE_NAME: qmodels.VectorParams(
                size=settings.embed_dims,
                distance=qmodels.Distance.COSINE,
            )
        }
        if sparse:
            client.create_collection(
                collection_name=name,
                vectors_config=vectors,
                sparse_vectors_config={SPARSE_NAME: _sparse_params()},
            )
        else:
            client.create_collection(collection_name=name, vectors_config=vectors)
    elif sparse and not _sparse_idf_enabled(name):
        client.update_collection(
            collection_name=name,
            sparse_vectors_config={SPARSE_NAME: _sparse_params()},
        )
    for field in ("trainer_id", "doc_id"):
        try:
            client.create_payload_index(
                collection_name=name,
                field_name=field,
                field_schema=qmodels.PayloadSchemaType.KEYWORD,
            )
        except Exception:
            pass


def ensure_collection() -> None:
    _ensure_named_collection(COLLECTION, sparse=True)
    _ensure_named_collection(STYLE_COLLECTION, sparse=False)


def points_count(collection: str = COLLECTION) -> int:
    try:
        info = get_client().get_collection(collection)
        return int(info.points_count or 0)
    except Exception:
        return 0


def _doc_filter(trainer_id: UUID, doc_id: UUID) -> list[qmodels.FieldCondition]:
    return [
        qmodels.FieldCondition(
            key="trainer_id",
            match=qmodels.MatchValue(value=str(trainer_id)),
        ),
        qmodels.FieldCondition(
            key="doc_id",
            match=qmodels.MatchValue(value=str(doc_id)),
        ),
    ]


def delete_doc_points(trainer_id: UUID, doc_id: UUID) -> None:
    get_client().delete(
        collection_name=COLLECTION,
        points_selector=qmodels.FilterSelector(
            filter=qmodels.Filter(must=_doc_filter(trainer_id, doc_id))
        ),
    )


def delete_stale_doc_points(trainer_id: UUID, doc_id: UUID, keep_ids: list[str]) -> None:
    """Drop this doc's points that are not in the set just upserted."""
    must_not: list[qmodels.Condition] = []
    if keep_ids:
        must_not.append(qmodels.HasIdCondition(has_id=keep_ids))
    get_client().delete(
        collection_name=COLLECTION,
        points_selector=qmodels.FilterSelector(
            filter=qmodels.Filter(must=_doc_filter(trainer_id, doc_id), must_not=must_not or None)
        ),
    )


def delete_style_point_ids(point_ids: list[str]) -> None:
    if not point_ids:
        return
    get_client().delete(
        collection_name=STYLE_COLLECTION,
        points_selector=qmodels.PointIdsList(points=point_ids),
    )


def upsert_points(
    points: list[qmodels.PointStruct],
    collection: str = COLLECTION,
) -> None:
    if not points:
        return
    get_client().upsert(collection_name=collection, points=points)
