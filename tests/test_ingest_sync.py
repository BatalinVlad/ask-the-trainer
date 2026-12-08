from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlmodel import Session, select

from app.db import StyleExample, Trainer, engine, init_db
from app.ingest import ingest_style_examples, ingest_text


def _trainer(session: Session) -> Trainer:
    trainer = Trainer(name="Ingest", slug=f"ing-{uuid4().hex[:8]}")
    session.add(trainer)
    session.commit()
    session.refresh(trainer)
    return trainer


def test_reindex_upserts_before_deleting_stale_points_and_skips_same_text():
    init_db()
    text = "# Protein\n\nProtein first at every meal.\n"
    order: list[str] = []
    with Session(engine) as session:
        trainer = _trainer(session)
        with (
            patch("app.ingest.ensure_collection"),
            patch("app.ingest.embed_texts", return_value=[[0.1, 0.2]]) as embed,
            patch("app.ingest.upsert_points", side_effect=lambda *a, **k: order.append("upsert")),
            patch(
                "app.ingest.delete_stale_doc_points",
                side_effect=lambda *a, **k: order.append("delete"),
            ),
        ):
            first = ingest_text(session, trainer, filename="note.md", text=text)
            assert order == ["upsert", "delete"]
            assert first["skipped"] is False
            embedded = embed.call_args.args[0][0]
            assert embedded.startswith("Protein")
            assert "Protein first" in embedded
            order.clear()
            second = ingest_text(session, trainer, filename="note.md", text=text)
            assert second["skipped"] is True
            assert order == []
            embed.assert_called_once()


def test_style_replace_upserts_before_deleting_old_points():
    init_db()
    order: list[str] = []
    with Session(engine) as session:
        trainer = _trainer(session)
        old = StyleExample(trainer_id=trainer.id, question="old question", answer="old answer")
        session.add(old)
        session.commit()
        with (
            patch("app.ingest.ensure_collection"),
            patch("app.ingest.embed_texts", return_value=[[0.2, 0.3]]),
            patch("app.ingest.upsert_points", side_effect=lambda *a, **k: order.append("upsert")),
            patch(
                "app.ingest.delete_style_point_ids",
                side_effect=lambda ids: order.append("delete"),
            ),
        ):
            ingest_style_examples(
                session,
                trainer,
                [{"question": "new question", "answer": "new answer"}],
                replace=True,
            )
        assert order == ["upsert", "delete"]
        rows = session.exec(
            select(StyleExample).where(StyleExample.trainer_id == trainer.id)
        ).all()
        assert [row.question for row in rows] == ["new question"]


def test_style_replace_keeps_old_row_when_point_delete_fails():
    init_db()
    with Session(engine) as session:
        trainer = _trainer(session)
        old = StyleExample(trainer_id=trainer.id, question="keep me", answer="still here")
        session.add(old)
        session.commit()
        with (
            patch("app.ingest.ensure_collection"),
            patch("app.ingest.embed_texts", return_value=[[0.2, 0.3]]),
            patch("app.ingest.upsert_points"),
            patch("app.ingest.delete_style_point_ids", side_effect=RuntimeError("qdrant down")),
            pytest.raises(RuntimeError, match="qdrant down"),
        ):
            ingest_style_examples(
                session,
                trainer,
                [{"question": "new question", "answer": "new answer"}],
                replace=True,
            )
        rows = session.exec(
            select(StyleExample).where(StyleExample.trainer_id == trainer.id)
        ).all()
        assert "keep me" in [row.question for row in rows]
