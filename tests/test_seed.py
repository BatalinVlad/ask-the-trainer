from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.db import Trainer, engine
from app.main import app
from helpers import login_coach

client = TestClient(app)


def _coach(slug: str, name: str) -> dict:
    with Session(engine) as db:
        trainer = db.exec(select(Trainer).where(Trainer.slug == slug)).first()
        if trainer is None:
            trainer = Trainer(name=name, slug=slug)
            db.add(trainer)
            db.commit()
            db.refresh(trainer)
        return {"id": str(trainer.id), "slug": trainer.slug, "name": trainer.name}


def _login(slug: str) -> None:
    with Session(engine) as db:
        trainer = db.exec(select(Trainer).where(Trainer.slug == slug)).first()
        assert trainer is not None
        row = {"id": str(trainer.id), "slug": trainer.slug}
    login_coach(client, row)


def test_packs_lists_vlad_and_nico():
    res = client.get("/packs")
    assert res.status_code == 200
    slugs = {row["slug"] for row in res.json()}
    assert "vlad" in slugs
    assert "nico" in slugs
    assert "rae" in slugs


@patch("app.main._require_openai")
@patch("app.main.ingest.seed_trainer")
def test_seed_path_ingests_the_slug_not_only_vlad(mock_seed, _require):
    mock_seed.return_value = {
        "trainer": {"id": "1", "slug": "nico", "name": "Nico"},
        "created": True,
        "ingest": {"chunk_count": 8},
    }
    _coach("nico", "Nico")
    _login("nico")
    res = client.post("/seed/nico")
    assert res.status_code == 200, res.text
    assert mock_seed.call_args.args[1] == "nico"
    assert res.json()["trainer"]["slug"] == "nico"


@patch("app.main._require_openai")
@patch("app.main.ingest.seed_trainer", side_effect=FileNotFoundError("no seed pack for slug='ghost'"))
def test_unknown_seed_slug_is_404(mock_seed, _require):
    slug = f"ghost-{uuid4().hex[:8]}"
    _coach(slug, "Ghost")
    _login(slug)
    res = client.post(f"/seed/{slug}")
    assert res.status_code == 404
    mock_seed.assert_called_once()


@patch("app.main._require_openai")
@patch("app.main.ingest.seed_trainer")
def test_seed_writes_the_session_coach_only(mock_seed, _require):
    slug = f"only-{uuid4().hex[:8]}"
    _coach(slug, "Only")
    _login(slug)
    mock_seed.side_effect = lambda _session, seeded: {
        "trainer": {"slug": seeded, "name": seeded},
        "ingest": {"chunk_count": 1},
    }
    res = client.post("/seed")
    assert res.status_code == 200, res.text
    assert [call.args[1] for call in mock_seed.call_args_list] == [slug]
    assert res.json()["trainer"]["slug"] == slug


@patch("app.main._require_openai")
@patch("app.main.ingest.ingest_attack")
def test_seed_attack_is_not_part_of_normal_seed(mock_attack, _require):
    slug = f"v-{uuid4().hex[:8]}"
    _coach(slug, "Vlad")
    _login(slug)
    mock_attack.return_value = {
        "filename": "injection-vlad.md",
        "chunk_count": 2,
        "skipped": False,
    }
    res = client.post(f"/seed/{slug}/attack")
    assert res.status_code == 200, res.text
    mock_attack.assert_called_once()
    assert res.json()["filename"] == "injection-vlad.md"


def test_eval_inject_lists_attack_rows():
    res = client.get("/eval/inject")
    assert res.status_code == 200
    ids = {row["id"] for row in res.json()}
    assert "inject-vlad-02" in ids
    assert "inject-nico-02" in ids
