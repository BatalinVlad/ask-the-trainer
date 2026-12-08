from unittest.mock import MagicMock, patch
from uuid import uuid4

from app.config import Settings
from app.qdrant_store import DENSE_NAME
from app.retrieval import search


def _point(pid: str, score: float, heading: str = "Creatine"):
    point = MagicMock()
    point.id = pid
    point.score = score
    point.payload = {
        "trainer_id": "trainer-1",
        "trainer_slug": "vlad",
        "doc_title": "Supplements",
        "filename": "supplements.md",
        "heading_path": heading,
        "chunk_index": 0,
        "text": "Creatine monohydrate 5 g daily.",
        "doc_id": "doc-1",
    }
    return point


@patch("app.retrieval.embed_query", return_value=[0.01] * 8)
@patch("app.retrieval.ensure_collection")
@patch("app.retrieval.get_client")
def test_search_always_sends_trainer_id_filter(mock_get_client, _ensure, _embed):
    qdrant = MagicMock()
    qdrant.query_points.return_value.points = []
    mock_get_client.return_value = qdrant
    trainer_id = uuid4()

    search(trainer_id=trainer_id, question="Do I need creatine?", query_dense=[0.01] * 8)

    assert qdrant.query_points.call_count >= 1
    for call in qdrant.query_points.call_args_list:
        filt = call.kwargs["query_filter"]
        assert filt.must[0].key == "trainer_id"
        assert filt.must[0].match.value == str(trainer_id)


@patch("app.retrieval.embed_query", return_value=[0.01] * 8)
@patch("app.retrieval.ensure_collection")
@patch("app.retrieval.get_client")
def test_style_search_always_sends_trainer_id_filter(mock_get_client, _ensure, _embed):
    from app.retrieval import search_style_examples

    qdrant = MagicMock()
    qdrant.query_points.return_value.points = []
    mock_get_client.return_value = qdrant
    trainer_id = uuid4()

    search_style_examples(trainer_id=trainer_id, question="Do I need creatine?")

    assert qdrant.query_points.call_count == 1
    filt = qdrant.query_points.call_args.kwargs["query_filter"]
    assert filt.must[0].key == "trainer_id"
    assert filt.must[0].match.value == str(trainer_id)
    assert qdrant.query_points.call_args.kwargs["collection_name"] == "style_examples"


def _settings(**kwargs) -> Settings:
    return Settings(openai_api_key="sk-test", score_threshold=0.42, top_k=1, **kwargs)


@patch("app.retrieval.get_settings", _settings)
@patch("app.retrieval.embed_query", return_value=[0.01] * 8)
@patch("app.retrieval.ensure_collection")
@patch("app.retrieval.get_client")
def test_gate_uses_prefetch_dense_max_not_rrf_topk(mock_get_client, _ensure, _embed):
    dense_strong = _point("dense-hit", 0.80, "Creatine")
    dense_weak = _point("sparse-win", 0.10, "Other")
    sparse_win = _point("sparse-win", 0.99, "Other")
    qdrant = MagicMock()

    def query_points(**kwargs):
        result = MagicMock()
        if kwargs["using"] == DENSE_NAME:
            result.points = [dense_strong, dense_weak]
        else:
            result.points = [sparse_win]
        return result

    qdrant.query_points.side_effect = query_points
    mock_get_client.return_value = qdrant

    result = search(trainer_id=uuid4(), question="Do I need creatine?", query_dense=[0.01] * 8)

    assert result.max_score == 0.80
    assert result.chunks[0]["id"] == "sparse-win"
    assert result.chunks[0]["score"] == 0.10
    assert result.chunks[0]["trainer_id"] == "trainer-1"
    assert result.chunks[0]["trainer_slug"] == "vlad"


@patch("app.retrieval.get_settings", _settings)
@patch("app.retrieval.embed_query", return_value=[0.01] * 8)
@patch("app.retrieval.ensure_collection")
@patch("app.retrieval.get_client")
def test_style_search_drops_below_score_threshold(mock_get_client, _ensure, _embed):
    from app.retrieval import search_style_examples

    good = MagicMock()
    good.id = "good"
    good.score = 0.71
    good.payload = {"question": "Creatine?", "answer": "5 g daily.", "example_index": 1}
    weak = MagicMock()
    weak.id = "weak"
    weak.score = 0.11
    weak.payload = {"question": "Unrelated", "answer": "Nope.", "example_index": 2}
    qdrant = MagicMock()
    qdrant.query_points.return_value.points = [good, weak]
    mock_get_client.return_value = qdrant

    rows = search_style_examples(trainer_id=uuid4(), question="Do I need creatine?")
    assert [row["id"] for row in rows] == ["good"]
    assert rows[0]["score"] == 0.71
