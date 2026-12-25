"""AI Connect prepare/cite: retrieval stays on the server; chat does not."""

from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.config import Settings
from app.db import Trainer, engine
from app.llm import REFUSAL
from app.main import app
from app.retrieval import SearchResult
from helpers import login_coach

client = TestClient(app)

CHUNK = {
    "id": "1",
    "score": 0.72,
    "rrf_rank": 1,
    "doc_title": "Cardio and fat loss",
    "filename": "cardio-and-fat-loss.md",
    "heading_path": "Cardio and fat loss > Fasted cardio",
    "chunk_index": 0,
    "text": "Fasted cardio is not required for fat loss. Fed cardio is usually better.",
    "doc_id": "doc-1",
}

STYLE = {
    "id": "s1",
    "score": 0.81,
    "question": "Can I do fasted squats to burn more fat?",
    "answer": "No. No fasted lifting. Eat something with protein first.",
    "example_index": 9,
}

DENSE = [0.01] * 8


def _settings() -> Settings:
    return Settings(openai_api_key="sk-test", score_threshold=0.42)


def _trainer() -> dict:
    slug = f"t-{uuid4().hex[:8]}"
    with Session(engine) as db:
        trainer = Trainer(name="Test", slug=slug)
        db.add(trainer)
        db.commit()
        db.refresh(trainer)
        return {"id": str(trainer.id), "slug": trainer.slug, "name": trainer.name}


def _login(trainer: dict) -> None:
    login_coach(client, trainer)


def test_prepare_gate_does_not_call_chat():
    trainer = _trainer()
    _login(trainer)
    with (
        patch("app.main.get_settings", _settings),
        patch("app.main.embed_query", return_value=DENSE),
        patch("app.retrieval.search") as mock_search,
        patch("app.retrieval.search_style_examples") as mock_style,
        patch("app.main.chat_complete") as mock_chat,
        patch("app.main.chat_stream") as mock_stream,
    ):
        mock_search.return_value = SearchResult(
            chunks=[{**CHUNK, "score": 0.12, "trainer_id": trainer["id"]}],
            max_score=0.12,
        )
        res = client.post(
            "/ask/prepare",
            json={"trainer_id": trainer["id"], "question": "Is fasted cardio good?"},
        )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["ready"] is False
    assert body["answer"] == REFUSAL
    assert body["messages"] is None
    assert body["trace"]["reason"] == "score_gate"
    assert body["trace"]["chat_called"] is False
    mock_chat.assert_not_called()
    mock_stream.assert_not_called()
    mock_style.assert_not_called()


def test_prepare_in_scope_returns_messages_without_chat():
    trainer = _trainer()
    _login(trainer)
    chunk = {**CHUNK, "trainer_id": trainer["id"], "trainer_slug": trainer["slug"]}
    with (
        patch("app.main.get_settings", _settings),
        patch("app.main.embed_query", return_value=DENSE),
        patch("app.retrieval.search") as mock_search,
        patch("app.retrieval.search_style_examples", return_value=[STYLE]),
        patch("app.main.chat_complete") as mock_chat,
        patch("app.main.chat_stream") as mock_stream,
    ):
        mock_search.return_value = SearchResult(chunks=[chunk], max_score=0.72)
        res = client.post(
            "/ask/prepare",
            json={"trainer_id": trainer["id"], "question": "Is fasted cardio good?"},
        )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["ready"] is True
    assert body["answer"] is None
    assert body["generation"] == "aiconnect"
    assert body["trace"]["reason"] == "prepared"
    assert body["trace"]["chat_called"] is False
    assert body["trace"]["chunks"][0]["heading_path"].endswith("Fasted cardio")
    blob = "\n".join(m["content"] for m in body["messages"])
    assert "VOICE ONLY" in blob
    assert "[1]" in blob
    mock_chat.assert_not_called()
    mock_stream.assert_not_called()


def test_cite_maps_markers_and_never_retrieves():
    trainer = _trainer()
    _login(trainer)
    chunk = {**CHUNK, "trainer_id": trainer["id"], "trainer_slug": trainer["slug"]}
    with (
        patch("app.retrieval.search") as mock_search,
        patch("app.main.embed_query") as mock_embed,
        patch("app.main.chat_complete") as mock_chat,
    ):
        res = client.post(
            "/ask/cite",
            json={
                "trainer_id": trainer["id"],
                "question": "Is fasted cardio good?",
                "answer": "Fasted cardio is not required. Fed cardio is usually better [1].",
                "chunks": [chunk],
                "style_examples": [STYLE],
                "max_score": 0.72,
                "threshold": 0.42,
            },
        )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["citations"][0]["heading_path"].endswith("Fasted cardio")
    assert body["trace"]["reason"] == "answered"
    assert body["trace"]["generation"] == "aiconnect"
    assert body["trace"]["chat_called"] is True
    mock_search.assert_not_called()
    mock_embed.assert_not_called()
    mock_chat.assert_not_called()


def test_cite_without_markers_is_uncited():
    trainer = _trainer()
    _login(trainer)
    chunk = {**CHUNK, "trainer_id": trainer["id"]}
    res = client.post(
        "/ask/cite",
        json={
            "trainer_id": trainer["id"],
            "question": "Is fasted cardio good?",
            "answer": "Fasted cardio is not required.",
            "chunks": [chunk],
            "max_score": 0.72,
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["citations"] == []
    assert body["trace"]["reason"] == "uncited"


def test_cite_rejects_another_coach_chunk():
    trainer = _trainer()
    other = _trainer()
    _login(trainer)
    res = client.post(
        "/ask/cite",
        json={
            "trainer_id": trainer["id"],
            "question": "Is fasted cardio good?",
            "answer": "Something [1].",
            "chunks": [{**CHUNK, "trainer_id": other["id"]}],
            "max_score": 0.72,
        },
    )
    assert res.status_code == 403, res.text


def test_logged_out_prepare_does_not_retrieve():
    trainer = _trainer()
    client.cookies.clear()
    with patch("app.retrieval.search") as mock_search, patch("app.main.embed_query") as mock_embed:
        res = client.post(
            "/ask/prepare",
            json={"trainer_id": trainer["id"], "question": "Can I eat pizza on a cut?"},
        )
    assert res.status_code == 401, res.text
    mock_search.assert_not_called()
    mock_embed.assert_not_called()


def test_prepare_does_not_need_chat_when_key_missing_is_still_embed():
    """Prepare still needs the embedding key. It must not call the chat helpers."""
    trainer = _trainer()
    _login(trainer)
    missing = Settings(openai_api_key="", score_threshold=0.42)
    with (
        patch("app.main.get_settings", lambda: missing),
        patch("app.main.chat_complete") as mock_chat,
    ):
        res = client.post(
            "/ask/prepare",
            json={"trainer_id": trainer["id"], "question": "Is fasted cardio good?"},
        )
    assert res.status_code == 503, res.text
    mock_chat.assert_not_called()
