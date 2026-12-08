from unittest.mock import patch
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.db import Document, engine
from app.main import app

client = TestClient(app)


def test_delete_document_removes_sqlite_and_qdrant_points():
    slug = f"t-{uuid4().hex[:8]}"
    trainer = client.post("/trainers", json={"name": "Test", "slug": slug}).json()
    trainer_id = trainer["id"]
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
