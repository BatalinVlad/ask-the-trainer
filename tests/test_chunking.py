from pathlib import Path

from app.chunking import chunk_text, embeddable_text

DOCS = Path(__file__).resolve().parents[1] / "data" / "trainers" / "vlad" / "docs"

EXPECTED_SECTIONS = {
    "cardio-and-fat-loss.md": "Fasted cardio",
    "nutrition-rules.md": "Eating out and pizza",
    "recovery-and-soreness.md": "DOMS vs pain",
    "supplements.md": "Creatine",
    "training.md": "Split",
    "lifestyle-phuket.md": "Heat and sweating",
}


def test_heading_paths_keep_eval_sections():
    for filename, section in EXPECTED_SECTIONS.items():
        raw = (DOCS / filename).read_text(encoding="utf-8")
        _title, chunks = chunk_text(raw, filename=filename)
        paths = {c.heading_path for c in chunks}
        assert any(section in path for path in paths), (filename, paths)


def test_chunks_are_readable_sections():
    raw = (DOCS / "cardio-and-fat-loss.md").read_text(encoding="utf-8")
    title, chunks = chunk_text(raw, filename="cardio-and-fat-loss.md")
    assert title == "Cardio and fat loss"
    assert chunks
    assert all(c.token_count <= 500 for c in chunks)
    assert all("SYNTHETIC" not in c.text for c in chunks)
    fasted = next(c for c in chunks if "Fasted cardio" in c.heading_path)
    assert "not required" in fasted.text.lower()


def test_embeddable_text_prefixes_heading_path():
    text = embeddable_text("Cardio and fat loss > Fasted cardio", "Fed cardio is usually better.")
    assert text.startswith("Cardio and fat loss > Fasted cardio")
    assert "Fed cardio is usually better." in text
