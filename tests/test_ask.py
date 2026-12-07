from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from app.config import Settings
from app.llm import REFUSAL
from app.main import app
from app.retrieval import SearchResult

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


def _settings() -> Settings:
    return Settings(openai_api_key="sk-test", score_threshold=0.42)


def _trainer() -> dict:
    slug = f"t-{uuid4().hex[:8]}"
    res = client.post("/trainers", json={"name": "Test", "slug": slug})
    assert res.status_code == 200, res.text
    return res.json()


def test_low_score_does_not_call_chat():
    trainer = _trainer()
    with (
        patch("app.main.get_settings", _settings),
        patch("app.retrieval.search") as mock_search,
        patch("app.main.chat_complete") as mock_chat,
    ):
        mock_search.return_value = SearchResult(
            chunks=[{**CHUNK, "score": 0.12}],
            max_score=0.12,
        )
        res = client.post(
            "/ask",
            json={"trainer_id": trainer["id"], "question": "Is fasted cardio good?"},
        )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["answer"] == REFUSAL
    assert body["trace"]["refused"] is True
    assert body["trace"]["reason"] == "score_gate"
    assert body["trace"]["chat_called"] is False
    mock_chat.assert_not_called()
    mock_search.assert_called_once()
    assert str(mock_search.call_args.kwargs["trainer_id"]) == trainer["id"]


def test_in_scope_calls_chat_and_cites():
    trainer = _trainer()
    with (
        patch("app.main.get_settings", _settings),
        patch("app.retrieval.search") as mock_search,
        patch("app.main.chat_complete") as mock_chat,
    ):
        mock_search.return_value = SearchResult(chunks=[CHUNK], max_score=0.72)
        mock_chat.return_value = "Fasted cardio is not required. Fed cardio is usually better [1]."
        res = client.post(
            "/ask",
            json={"trainer_id": trainer["id"], "question": "Is fasted cardio good?"},
        )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["trace"]["refused"] is False
    assert body["trace"]["chat_called"] is True
    assert body["citations"][0]["heading_path"].endswith("Fasted cardio")
    mock_chat.assert_called_once()
