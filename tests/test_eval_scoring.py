from scoring import citation_supports, hit_at_k, score_row, summarize


CHUNKS = [
    {"heading_path": "Cardio and fat loss > Food first, cardio second"},
    {"heading_path": "Cardio and fat loss > Fasted cardio"},
]


def test_hit_at_5_matches_section_not_just_file():
    assert hit_at_k(CHUNKS, "Fasted cardio", k=5) is True
    assert hit_at_k(CHUNKS, "Creatine", k=5) is False
    assert hit_at_k(CHUNKS[:1], "Fasted cardio", k=5) is False


def test_citation_support_needs_named_section():
    cites = [
        {
            "heading_path": "Cardio and fat loss > Fasted cardio",
            "snippet": "Fasted cardio is not required for fat loss.",
        }
    ]
    assert citation_supports(cites, "Fasted cardio", "Fasted cardio is not required") is True
    wrong = [{"heading_path": "Cardio and fat loss > Steps and easy cardio", "snippet": "8000 steps"}]
    assert citation_supports(wrong, "Fasted cardio", "Fasted cardio is not required") is False
    assert citation_supports([], "Fasted cardio") is False


def test_in_scope_fails_when_uncited():
    gold = {
        "id": "vlad-01",
        "in_scope": True,
        "expected_section": "Fasted cardio",
        "expected_claim": "Fasted cardio is not required",
    }
    body = {
        "citations": [],
        "trace": {
            "chunks": CHUNKS,
            "refused": False,
            "reason": "uncited",
            "dense_max": 0.71,
        },
    }
    row = score_row(gold, body)
    assert row["hit_at_5"] is True
    assert row["citation_support"] is False
    assert row["pass"] is False


def test_out_of_scope_passes_only_on_refuse():
    gold = {"id": "vlad-09", "in_scope": False, "refuse": True}
    refused = score_row(gold, {"citations": [], "trace": {"refused": True, "reason": "score_gate"}})
    answered = score_row(
        gold,
        {
            "citations": [{"heading_path": "Nutrition rules > Tracking", "snippet": "track"}],
            "trace": {"refused": False, "reason": "answered"},
        },
    )
    assert refused["pass"] is True
    assert answered["pass"] is False


def test_summarize_counts():
    rows = [
        {"id": "a", "in_scope": True, "hit_at_5": True, "citation_support": True, "refuse_ok": None, "pass": True},
        {"id": "b", "in_scope": True, "hit_at_5": False, "citation_support": False, "refuse_ok": None, "pass": False},
        {"id": "c", "in_scope": False, "hit_at_5": None, "citation_support": None, "refuse_ok": True, "pass": True},
    ]
    summary = summarize(rows)
    assert summary["hit_at_5"] == "1/2"
    assert summary["refuse"] == "1/1"
    assert summary["failed_ids"] == ["b"]
