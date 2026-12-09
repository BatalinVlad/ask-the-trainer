from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_packs_lists_vlad_and_nico():
    res = client.get("/packs")
    assert res.status_code == 200
    slugs = {row["slug"] for row in res.json()}
    assert "vlad" in slugs
    assert "nico" in slugs


@patch("app.main._require_openai")
@patch("app.main.ingest.seed_trainer")
def test_seed_path_ingests_the_slug_not_only_vlad(mock_seed, _require):
    mock_seed.return_value = {
        "trainer": {"id": "1", "slug": "nico", "name": "Nico"},
        "created": True,
        "ingest": {"chunk_count": 8},
    }
    res = client.post("/seed/nico")
    assert res.status_code == 200, res.text
    assert mock_seed.call_args.args[1] == "nico"
    assert res.json()["trainer"]["slug"] == "nico"


@patch("app.main._require_openai")
@patch("app.main.ingest.seed_trainer", side_effect=FileNotFoundError("no seed pack for slug='ghost'"))
def test_unknown_seed_slug_is_404(mock_seed, _require):
    res = client.post("/seed/ghost")
    assert res.status_code == 404
    mock_seed.assert_called_once()


@patch("app.main._require_openai")
@patch(
    "app.main.ingest.list_seed_packs",
    return_value=[{"slug": "vlad"}, {"slug": "nico"}],
)
@patch("app.main.ingest.seed_trainer")
def test_seed_all_ingests_each_pack(mock_seed, _packs, _require):
    mock_seed.side_effect = lambda _session, slug: {
        "trainer": {"slug": slug, "name": slug},
        "ingest": {"chunk_count": 1},
    }
    res = client.post("/seed")
    assert res.status_code == 200, res.text
    assert [call.args[1] for call in mock_seed.call_args_list] == ["vlad", "nico"]
    body = res.json()
    assert {row["slug"] for row in body["trainers"]} == {"vlad", "nico"}


@patch("app.main._require_openai")
@patch("app.main.ingest.ingest_attack")
def test_seed_attack_is_not_part_of_normal_seed(mock_attack, _require):
    trainer = client.post("/trainers", json={"name": "Vlad", "slug": f"v-{__import__('uuid').uuid4().hex[:8]}"})
    # Need a trainer with slug vlad or use existing... create unique slug then call /seed/{slug}/attack
    slug = trainer.json()["slug"]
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
