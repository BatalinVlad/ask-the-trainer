"""Parse → chunk → embed → upsert. Always tags points with trainer_id."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

from qdrant_client.http import models as qmodels
from sqlmodel import Session, select

from app.chunking import chunk_text, embeddable_text, parse_file
from app.config import get_settings
from app.db import Document, StyleExample, Trainer
from app.llm import embed_texts
from app.qdrant_store import (
    DENSE_NAME,
    SPARSE_NAME,
    STYLE_COLLECTION,
    delete_doc_points,
    delete_stale_doc_points,
    delete_style_point_ids,
    ensure_collection,
    upsert_points,
)
from app.sparse import text_to_sparse

# Bump when the embedded string or sparse weighting changes so a matching
# file is re-indexed instead of skipped.
INDEX_VERSION = "v2-heading-tf"


def _content_hash(text: str, *, chunk_tokens: int, chunk_overlap: int, embed_model: str) -> str:
    raw = f"{INDEX_VERSION}|{chunk_tokens}|{chunk_overlap}|{embed_model}|{text}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _style_point_id(trainer_id: UUID, example_id: UUID) -> str:
    return str(uuid5(NAMESPACE_URL, f"style:{trainer_id}:{example_id}"))


def ingest_text(
    session: Session,
    trainer: Trainer,
    *,
    filename: str,
    text: str,
) -> dict:
    settings = get_settings()
    ensure_collection()
    title, chunks = chunk_text(
        text,
        filename=filename,
        max_tokens=settings.chunk_tokens,
        overlap=settings.chunk_overlap,
    )
    if not chunks:
        raise ValueError(f"no chunks produced from {filename}")

    digest = _content_hash(
        text,
        chunk_tokens=settings.chunk_tokens,
        chunk_overlap=settings.chunk_overlap,
        embed_model=settings.openai_embed_model,
    )
    doc = session.exec(
        select(Document).where(
            Document.trainer_id == trainer.id,
            Document.filename == filename,
        )
    ).first()
    if (
        doc is not None
        and doc.content_hash == digest
        and doc.index_status == "indexed"
    ):
        return {
            "doc_id": str(doc.id),
            "title": doc.title,
            "filename": filename,
            "chunk_count": len(chunks),
            "headings": [c.heading_path for c in chunks],
            "skipped": True,
        }

    if doc is None:
        doc = Document(
            trainer_id=trainer.id,
            title=title,
            filename=filename,
            text="",
            index_status="pending",
        )
        session.add(doc)
        session.commit()
        session.refresh(doc)
    else:
        doc.index_status = "pending"
        session.add(doc)
        session.commit()

    indexed = [embeddable_text(c.heading_path, c.text) for c in chunks]
    try:
        embeddings = embed_texts(indexed)
        points: list[qmodels.PointStruct] = []
        keep_ids: list[str] = []
        for chunk, vector, indexed_text in zip(chunks, embeddings, indexed, strict=True):
            sparse = text_to_sparse(indexed_text)
            named: dict = {DENSE_NAME: vector}
            if sparse is not None:
                named[SPARSE_NAME] = sparse
            point_id = str(
                uuid5(
                    NAMESPACE_URL,
                    f"{trainer.id}:{doc.id}:{chunk.chunk_index}",
                )
            )
            keep_ids.append(point_id)
            points.append(
                qmodels.PointStruct(
                    id=point_id,
                    vector=named,
                    payload={
                        "trainer_id": str(trainer.id),
                        "doc_id": str(doc.id),
                        "doc_title": title,
                        "filename": filename,
                        "heading_path": chunk.heading_path,
                        "chunk_index": chunk.chunk_index,
                        "text": chunk.text,
                    },
                )
            )
        upsert_points(points)
        delete_stale_doc_points(trainer.id, doc.id, keep_ids)
    except Exception:
        doc.index_status = "failed"
        session.add(doc)
        session.commit()
        raise

    doc.title = title
    doc.text = text
    doc.content_hash = digest
    doc.index_status = "indexed"
    session.add(doc)
    session.commit()
    session.refresh(doc)
    return {
        "doc_id": str(doc.id),
        "title": title,
        "filename": filename,
        "chunk_count": len(chunks),
        "headings": [c.heading_path for c in chunks],
        "skipped": False,
    }


def ingest_bytes(
    session: Session,
    trainer: Trainer,
    *,
    filename: str,
    data: bytes,
) -> dict:
    return ingest_text(
        session,
        trainer,
        filename=filename,
        text=parse_file(filename, data),
    )


def ingest_vlad_docs(session: Session, trainer: Trainer) -> dict:
    settings = get_settings()
    docs_dir = Path(settings.data_dir) / "trainers" / "vlad" / "docs"
    if not docs_dir.exists():
        raise FileNotFoundError(f"missing {docs_dir}")
    results = []
    for path in sorted(docs_dir.glob("*.md")):
        results.append(
            ingest_text(
                session,
                trainer,
                filename=path.name,
                text=path.read_text(encoding="utf-8"),
            )
        )
    return {
        "trainer_id": str(trainer.id),
        "documents": results,
        "chunk_count": sum(item["chunk_count"] for item in results),
    }


def delete_document(session: Session, trainer: Trainer, doc_id: UUID) -> dict:
    doc = session.get(Document, doc_id)
    if doc is None or doc.trainer_id != trainer.id:
        raise KeyError("document not found")
    filename = doc.filename
    delete_doc_points(trainer.id, doc.id)
    session.delete(doc)
    session.commit()
    return {"deleted": True, "doc_id": str(doc_id), "filename": filename}


def _upsert_style_points(trainer: Trainer, rows: list[StyleExample]) -> int:
    ensure_collection()
    if not rows:
        return 0
    embeddings = embed_texts([row.question for row in rows])
    points: list[qmodels.PointStruct] = []
    for example, vector in zip(rows, embeddings, strict=True):
        point_id = _style_point_id(trainer.id, example.id)
        points.append(
            qmodels.PointStruct(
                id=point_id,
                vector={DENSE_NAME: vector},
                payload={
                    "trainer_id": str(trainer.id),
                    "kind": "style_example",
                    "example_id": str(example.id),
                    "example_index": 0,
                    "question": example.question,
                    "answer": example.answer,
                },
            )
        )
    for i, point in enumerate(points):
        point.payload["example_index"] = i
    upsert_points(points, collection=STYLE_COLLECTION)
    return len(points)


def ingest_style_examples(
    session: Session,
    trainer: Trainer,
    rows: list[dict],
    *,
    replace: bool = False,
) -> dict:
    created: list[StyleExample] = []
    for item in rows:
        question = (item.get("question") or "").strip()
        answer = (item.get("answer") or "").strip()
        if not question or not answer:
            continue
        example = StyleExample(
            trainer_id=trainer.id,
            question=question,
            answer=answer,
        )
        session.add(example)
        created.append(example)
    session.commit()
    for example in created:
        session.refresh(example)

    count = _upsert_style_points(trainer, created)
    if replace:
        created_ids = {example.id for example in created}
        stale = session.exec(
            select(StyleExample).where(StyleExample.trainer_id == trainer.id)
        ).all()
        stale = [row for row in stale if row.id not in created_ids]
        delete_style_point_ids([_style_point_id(trainer.id, row.id) for row in stale])
        for row in stale:
            session.delete(row)
        session.commit()

    return {"example_count": count, "added": len(created)}


def ingest_vlad_style_examples(session: Session, trainer: Trainer) -> dict:
    path = Path(get_settings().data_dir) / "trainers" / "vlad" / "qa_examples.jsonl"
    if not path.exists():
        raise FileNotFoundError(f"missing {path}")
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return ingest_style_examples(session, trainer, rows, replace=True)
