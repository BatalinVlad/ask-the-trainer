from fastapi.testclient import TestClient

from app.main import app


def test_health_shape():
    client = TestClient(app)
    res = client.get("/health")
    assert res.status_code == 200
    body = res.json()
    assert body["api"] == "ok"
    assert body["stage"] == "aiconnect"
    assert body["auth"] == "account"
    assert body["aiconnect"] is True
    assert body["chat_key_required_for_aiconnect"] is False
    assert body["auth_dev_header"] is False
    assert body["rag_wired"] is True
    assert "style_points" in body
    assert "qdrant" in body
    assert "openai_key_set" in body
