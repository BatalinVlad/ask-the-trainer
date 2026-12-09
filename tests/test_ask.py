import json
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.config import Settings
from app.db import Trainer, engine
from app.llm import REFUSAL
from app.main import app
from app.prompting import VOICE_WALL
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


def test_low_score_does_not_call_chat_or_style():
    trainer = _trainer()
    _login(trainer)
    with (
        patch("app.main.get_settings", _settings),
        patch("app.main.embed_query", return_value=DENSE),
        patch("app.retrieval.search") as mock_search,
        patch("app.retrieval.search_style_examples") as mock_style,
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
    assert body["trace"]["style_examples"] == []
    mock_chat.assert_not_called()
    mock_style.assert_not_called()
    mock_search.assert_called_once()
    assert str(mock_search.call_args.kwargs["trainer_id"]) == trainer["id"]


def test_in_scope_calls_chat_with_voice_wall_and_doc_citations():
    trainer = _trainer()
    _login(trainer)
    with (
        patch("app.main.get_settings", _settings),
        patch("app.main.embed_query", return_value=DENSE),
        patch("app.retrieval.search") as mock_search,
        patch("app.retrieval.search_style_examples", return_value=[STYLE]) as mock_style,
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
    assert body["trace"]["voice_walled"] is True
    assert body["trace"]["style_examples"][0]["question"] == STYLE["question"]
    assert body["citations"][0]["heading_path"].endswith("Fasted cardio")
    assert all("question" not in c and "answer" not in c for c in body["citations"])
    mock_chat.assert_called_once()
    mock_style.assert_called_once()
    messages = mock_chat.call_args.args[0]
    blob = "\n".join(m["content"] for m in messages)
    assert VOICE_WALL in blob
    assert STYLE["answer"] in blob
    assert f"coach {trainer['name']}" in blob


def test_answer_without_markers_is_uncited():
    trainer = _trainer()
    _login(trainer)
    with (
        patch("app.main.get_settings", _settings),
        patch("app.main.embed_query", return_value=DENSE),
        patch("app.retrieval.search") as mock_search,
        patch("app.retrieval.search_style_examples", return_value=[]),
        patch("app.main.chat_complete") as mock_chat,
    ):
        mock_search.return_value = SearchResult(chunks=[CHUNK], max_score=0.72)
        mock_chat.return_value = "Fasted cardio is not required."
        res = client.post(
            "/ask",
            json={"trainer_id": trainer["id"], "question": "Is fasted cardio good?"},
        )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["citations"] == []
    assert body["trace"]["reason"] == "uncited"
    assert body["trace"]["refused"] is False
    assert body["trace"]["chat_called"] is True
    assert body["answer"] == "Fasted cardio is not required."


def _sse_events(res) -> list[tuple[str, dict]]:
    text = b"".join(res.iter_bytes()).decode()
    events: list[tuple[str, dict]] = []
    for block in text.split("\n\n"):
        if not block.strip():
            continue
        event = "message"
        data_lines: list[str] = []
        for line in block.split("\n"):
            if line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].lstrip())
        if data_lines:
            events.append((event, json.loads("\n".join(data_lines))))
    return events


def test_stream_gate_does_not_call_chat():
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
            chunks=[{**CHUNK, "score": 0.12}],
            max_score=0.12,
        )
        with client.stream(
            "POST",
            "/ask/stream",
            json={"trainer_id": trainer["id"], "question": "Is fasted cardio good?"},
        ) as res:
            assert res.status_code == 200, res.text
            events = _sse_events(res)
    assert [(kind, body["trace"]["chat_called"], body["trace"]["reason"]) for kind, body in events] == [
        ("done", False, "score_gate"),
    ]
    assert events[0][1]["answer"] == REFUSAL
    mock_chat.assert_not_called()
    mock_stream.assert_not_called()
    mock_style.assert_not_called()


def test_stream_in_scope_tokens_then_done_with_citations():
    trainer = _trainer()
    _login(trainer)

    def _tokens(_messages):
        yield "Fasted cardio is not required [1]."

    with (
        patch("app.main.get_settings", _settings),
        patch("app.main.embed_query", return_value=DENSE),
        patch("app.retrieval.search") as mock_search,
        patch("app.retrieval.search_style_examples", return_value=[STYLE]),
        patch("app.main.chat_complete") as mock_chat,
        patch("app.main.chat_stream", side_effect=_tokens) as mock_stream,
    ):
        mock_search.return_value = SearchResult(chunks=[CHUNK], max_score=0.72)
        with client.stream(
            "POST",
            "/ask/stream",
            json={"trainer_id": trainer["id"], "question": "Is fasted cardio good?"},
        ) as res:
            assert res.status_code == 200, res.text
            events = _sse_events(res)
    kinds = [kind for kind, _ in events]
    assert kinds[0] == "meta"
    assert "token" in kinds
    assert kinds[-1] == "done"
    done = events[-1][1]
    assert done["trace"]["chat_called"] is True
    assert done["citations"][0]["heading_path"].endswith("Fasted cardio")
    assert done["answer"].endswith("[1].")
    mock_stream.assert_called_once()
    mock_chat.assert_not_called()
