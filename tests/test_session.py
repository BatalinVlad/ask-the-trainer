"""Session cookie is the coach. A mismatched id never reaches retrieval."""

from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.config import Settings
from app.db import Trainer, engine
from app.main import app
from helpers import login_client, login_coach

client = TestClient(app)


def _trainer(name: str = "Test") -> dict:
    slug = f"t-{uuid4().hex[:8]}"
    with Session(engine) as db:
        trainer = Trainer(name=name, slug=slug)
        db.add(trainer)
        db.commit()
        db.refresh(trainer)
        return {"id": str(trainer.id), "slug": trainer.slug, "name": trainer.name}


def _login(trainer: dict) -> None:
    login_coach(client, trainer)


def test_session_round_trip_and_switch():
    first = _trainer("Vladish")
    second = _trainer("Nicoish")
    login_client(client)
    opened = client.post("/session", json={"slug": first["slug"]})
    assert opened.status_code == 200, opened.text
    assert opened.json()["trainer_id"] == first["id"]
    assert client.get("/session").json()["slug"] == first["slug"]

    switched = client.post("/session", json={"slug": second["slug"]})
    assert switched.status_code == 200, switched.text
    assert client.get("/session").json()["trainer_id"] == second["id"]

    closed = client.delete("/session")
    assert closed.status_code == 200
    assert client.get("/session").status_code == 401


def test_unknown_slug_does_not_open_a_session():
    login_client(client)
    res = client.post("/session", json={"slug": f"missing-{uuid4().hex[:8]}"})
    assert res.status_code == 404


def test_logged_out_ask_does_not_retrieve():
    trainer = _trainer()
    client.cookies.clear()
    with patch("app.retrieval.search") as mock_search, patch("app.main.embed_query") as mock_embed:
        res = client.post(
            "/ask",
            json={"trainer_id": trainer["id"], "question": "Can I eat pizza on a cut?"},
        )
    assert res.status_code == 401, res.text
    mock_search.assert_not_called()
    mock_embed.assert_not_called()


def test_logged_out_stream_does_not_retrieve():
    trainer = _trainer()
    client.cookies.clear()
    with patch("app.retrieval.search") as mock_search:
        res = client.post(
            "/ask/stream",
            json={"trainer_id": trainer["id"], "question": "Can I eat pizza on a cut?"},
        )
    assert res.status_code == 401, res.text
    mock_search.assert_not_called()


def test_mismatched_trainer_id_does_not_retrieve():
    asked = _trainer("Asked")
    other = _trainer("Other")
    _login(asked)
    with patch("app.retrieval.search") as mock_search, patch("app.main.embed_query") as mock_embed:
        res = client.post(
            "/ask",
            json={"trainer_id": other["id"], "question": "Can I eat pizza on a cut?"},
        )
    assert res.status_code == 403, res.text
    mock_search.assert_not_called()
    mock_embed.assert_not_called()


def test_path_id_must_match_session_before_chunk_read():
    asked = _trainer("Asked")
    other = _trainer("Other")
    _login(asked)
    with patch("app.retrieval.list_chunks") as mock_chunks:
        res = client.get(f"/trainers/{other['id']}/chunks")
    assert res.status_code == 403, res.text
    mock_chunks.assert_not_called()
    own = client.get(f"/trainers/{asked['id']}/documents")
    assert own.status_code == 200, own.text


def test_dev_header_is_ignored_unless_enabled():
    trainer = _trainer()
    client.cookies.clear()
    off = Settings(openai_api_key="sk-test", auth_dev_header=False)
    with (
        patch("app.auth.get_settings", lambda: off),
        patch("app.retrieval.search") as mock_search,
    ):
        res = client.post(
            "/ask",
            headers={"X-Trainer-Slug": trainer["slug"]},
            json={"question": "Can I eat pizza on a cut?"},
        )
    assert res.status_code == 401, res.text
    mock_search.assert_not_called()


def test_logged_out_seed_does_not_write():
    client.cookies.clear()
    with (
        patch("app.main.ingest.seed_trainer") as mock_seed,
        patch("app.main.ingest.ingest_attack") as mock_attack,
        patch("app.main.embed_query") as mock_embed,
    ):
        seed_all = client.post("/seed")
        seed_one = client.post("/seed/vlad")
        attack = client.post("/seed/vlad/attack")
    assert seed_all.status_code == 401, seed_all.text
    assert seed_one.status_code == 401, seed_one.text
    assert attack.status_code == 401, attack.text
    mock_seed.assert_not_called()
    mock_attack.assert_not_called()
    mock_embed.assert_not_called()


def test_mismatched_slug_does_not_write():
    asked = _trainer("Asked")
    other = _trainer("Other")
    _login(asked)
    with (
        patch("app.main.ingest.seed_trainer") as mock_seed,
        patch("app.main.ingest.ingest_attack") as mock_attack,
        patch("app.main.embed_query") as mock_embed,
    ):
        seed_one = client.post(f"/seed/{other['slug']}")
        attack = client.post(f"/seed/{other['slug']}/attack")
    assert seed_one.status_code == 403, seed_one.text
    assert attack.status_code == 403, attack.text
    mock_seed.assert_not_called()
    mock_attack.assert_not_called()
    mock_embed.assert_not_called()


def test_logged_out_create_trainer_does_not_insert():
    client.cookies.clear()
    slug = f"new-{uuid4().hex[:8]}"
    res = client.post("/trainers", json={"name": "New", "slug": slug})
    assert res.status_code == 401, res.text
    listed = client.get("/trainers")
    assert listed.status_code == 200
    assert all(row["slug"] != slug for row in listed.json())


def test_dev_header_acts_as_slug_when_enabled():
    trainer = _trainer()
    client.cookies.clear()
    on = Settings(openai_api_key="sk-test", score_threshold=0.42, auth_dev_header=True)
    with (
        patch("app.auth.get_settings", lambda: on),
        patch("app.main.get_settings", lambda: on),
        patch("app.main.embed_query", return_value=[0.01] * 8),
        patch("app.retrieval.search") as mock_search,
        patch("app.main.chat_complete", return_value="I'd check with your coach on this."),
    ):
        from app.retrieval import SearchResult

        mock_search.return_value = SearchResult(chunks=[], max_score=0.0)
        res = client.post(
            "/ask",
            headers={"X-Trainer-Slug": trainer["slug"]},
            json={"question": "Can I eat pizza on a cut?"},
        )
    assert res.status_code == 200, res.text
    mock_search.assert_called_once()
    assert str(mock_search.call_args.kwargs["trainer_id"]) == trainer["id"]


def test_bad_login_does_not_search():
    client.cookies.clear()
    with patch("app.retrieval.search") as mock_search:
        res = client.post(
            "/login",
            json={"email": "nobody@ask.local", "password": "wrong-password"},
        )
    assert res.status_code == 401, res.text
    mock_search.assert_not_called()


def test_coach_cannot_open_another_slug():
    asked = _trainer("Asked")
    other = _trainer("Other")
    login_coach(client, asked)
    switched = client.post("/session", json={"slug": other["slug"]})
    assert switched.status_code == 403, switched.text
    with patch("app.retrieval.search") as mock_search, patch("app.main.embed_query") as mock_embed:
        asked_res = client.post(
            "/ask",
            json={"trainer_id": other["id"], "question": "Can I eat pizza on a cut?"},
        )
    assert asked_res.status_code == 403, asked_res.text
    mock_search.assert_not_called()
    mock_embed.assert_not_called()


def test_client_cannot_upload():
    trainer = _trainer()
    login_client(client)
    opened = client.post("/session", json={"slug": trainer["slug"]})
    assert opened.status_code == 200, opened.text
    with patch("app.main.ingest.ingest_bytes") as mock_ingest:
        res = client.post(
            f"/trainers/{trainer['id']}/documents",
            files={"file": ("notes.md", b"# Notes\nProtein first.\n", "text/markdown")},
        )
    assert res.status_code == 403, res.text
    mock_ingest.assert_not_called()


def test_profiles_are_display_fields_not_documents():
    login_client(client)
    listed = client.get("/trainers")
    assert listed.status_code == 200, listed.text
    vlad = next(row for row in listed.json() if row["slug"] == "vlad")
    assert vlad["focus"]
    assert "protein" in vlad["bio"].lower() or "Protein" in vlad["bio"]
    opened = client.post("/session", json={"slug": "vlad"})
    assert opened.status_code == 200, opened.text
    docs = client.get(f"/trainers/{vlad['id']}/documents")
    assert docs.status_code == 200, docs.text
    assert all(row["filename"] != "profile.json" for row in docs.json())


def test_dev_header_does_not_authorize_writes():
    trainer = _trainer()
    client.cookies.clear()
    on = Settings(openai_api_key="sk-test", auth_dev_header=True)
    with (
        patch("app.auth.get_settings", lambda: on),
        patch("app.main.ingest.seed_trainer") as mock_seed,
    ):
        res = client.post("/seed", headers={"X-Trainer-Slug": trainer["slug"]})
    assert res.status_code == 401, res.text
    mock_seed.assert_not_called()
