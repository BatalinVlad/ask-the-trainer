from unittest.mock import MagicMock, patch
from uuid import uuid4

from app.retrieval import search


@patch("app.retrieval.embed_query", return_value=[0.01] * 8)
@patch("app.retrieval.ensure_collection")
@patch("app.retrieval.get_client")
def test_search_always_sends_trainer_id_filter(mock_get_client, _ensure, _embed):
    qdrant = MagicMock()
    qdrant.query_points.return_value.points = []
    mock_get_client.return_value = qdrant
    trainer_id = uuid4()

    search(trainer_id=trainer_id, question="Do I need creatine?")

    assert qdrant.query_points.call_count >= 1
    for call in qdrant.query_points.call_args_list:
        filt = call.kwargs["query_filter"]
        assert filt.must[0].key == "trainer_id"
        assert filt.must[0].match.value == str(trainer_id)
