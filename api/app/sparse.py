"""Hashed term-frequency sparse vectors for hybrid search.

Qdrant applies inverse document frequency at query time (Modifier.IDF on the
chunks collection). Values stored here are raw term counts, which is the term
frequency that modifier expects. A token that appears in every chunk is then
down-weighted; a token that appears in one section is not.
"""

from __future__ import annotations

import hashlib
import re

from qdrant_client.http import models as qmodels

TOKEN_RE = re.compile(r"[a-z0-9]+")
SPARSE_DIM = 2**18


def tokenize(text: str) -> list[str]:
    return [tok for tok in TOKEN_RE.findall(text.lower()) if len(tok) > 1]


def text_to_sparse(text: str) -> qmodels.SparseVector | None:
    counts: dict[int, float] = {}
    for tok in tokenize(text):
        digest = hashlib.md5(tok.encode("utf-8")).hexdigest()[:8]
        index = int(digest, 16) % SPARSE_DIM
        counts[index] = counts.get(index, 0.0) + 1.0
    if not counts:
        return None
    indices = sorted(counts)
    values = [counts[i] for i in indices]
    return qmodels.SparseVector(indices=indices, values=values)
