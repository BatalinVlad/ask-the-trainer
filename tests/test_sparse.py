from app.sparse import text_to_sparse


def test_sparse_values_are_raw_term_counts():
    vec = text_to_sparse("creatine creatine for")
    assert vec is not None
    assert sorted(vec.values) == [1.0, 2.0]
