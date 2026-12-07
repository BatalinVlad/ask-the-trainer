"""Parse → chunk → embed → upsert. Always tags points with trainer_id."""

from __future__ import annotations

from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from qdrant_client.http import models as qmodels
from sqlmodel import Session, select

from app.chunking import chunk_text, parse_file
from app.config import get_settings
from app.db import Document, Trainer
from app.llm import embed_texts
from app.qdrant_store import (
    DENSE_NAME,
    SPARSE_NAME,
    delete_doc_points,
    ensure_collection,
    upsert_points,
)
from app.sparse import text_to_sparse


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

    doc = session.exec(
        select(Document).where(
            Document.trainer_id == trainer.id,
            Document.filename == filename,
        )
    ).first()
    if doc is None:
        doc = Document(
            trainer_id=trainer.id,
            title=title,
            filename=filename,
            text=text,
        )
        session.add(doc)
        session.commit()
        session.refresh(doc)
    else:
        doc.title = title
        doc.text = text
        session.add(doc)
        session.commit()
        session.refresh(doc)

    delete_doc_points(trainer.id, doc.id)
    embeddings = embed_texts([c.text for c in chunks])
    points: list[qmodels.PointStruct] = []
    for chunk, vector in zip(chunks, embeddings, strict=True):
        sparse = text_to_sparse(chunk.text)
        named: dict = {DENSE_NAME: vector}
        if sparse is not None:
            named[SPARSE_NAME] = sparse
        point_id = uuid5(
            NAMESPACE_URL,
            f"{trainer.id}:{doc.id}:{chunk.chunk_index}",
        )
        points.append(
            qmodels.PointStruct(
                id=str(point_id),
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
    return {
        "doc_id": str(doc.id),
        "title": title,
        "filename": filename,
        "chunk_count": len(chunks),
        "headings": [c.heading_path for c in chunks],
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
