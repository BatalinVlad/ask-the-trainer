from unittest.mock import patch
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.db import Document, Trainer, engine
from app.main import app
from helpers import login_coach

client = TestClient(app)


def test_delete_document_removes_sqlite_and_qdrant_points():
    slug = f"t-{uuid4().hex[:8]}"
    with Session(engine) as db:
        trainer = Trainer(name="Test", slug=slug)
        db.add(trainer)
        db.commit()
        db.refresh(trainer)
        trainer_id = str(trainer.id)
    login_coach(client, {"id": trainer_id, "slug": slug})
    with Session(engine) as session:
        doc = Document(
            trainer_id=UUID(trainer_id),
            title="Throwaway",
            filename="throwaway.md",
            text="This should vanish.",
        )
        session.add(doc)
        session.commit()
        session.refresh(doc)
        doc_id = str(doc.id)

    with patch("app.ingest.delete_doc_points") as mock_del:
        res = client.delete(f"/trainers/{trainer_id}/documents/{doc_id}")
    assert res.status_code == 200, res.text
    mock_del.assert_called_once()
    listed = client.get(f"/trainers/{trainer_id}/documents")
    assert listed.status_code == 200
    assert listed.json() == []
    with Session(engine) as session:
        leftover = session.exec(select(Document).where(Document.filename == "throwaway.md")).all()
        assert leftover == []
