"""Identity-gated corpus cache; all routes are in-process doubles."""

import json
from urllib.error import HTTPError

import pytest

from argumentation_analysis.services import semantic_retrieval as sr


@pytest.fixture
def route():
    return sr.EmbeddingRoute("dummy", "https://example.test/v1", "requested", "test")


def test_reuse_identity_invalidation_and_privacy(tmp_path, monkeypatch, route):
    state = {"model": "model-a", "probe": [1.0, 0.0], "calls": []}

    def post(_route, texts):
        state["calls"].append(list(texts))
        vectors = [
            state["probe"] if t == sr.CORPUS_IDENTITY_PROBE else [0.2, 0.8]
            for t in texts
        ]
        return sr.EmbeddingResponse(vectors, state["model"])

    monkeypatch.setattr(sr, "_post_embeddings", post)
    texts = ["private sample alpha", "private sample beta"]
    first = {}
    sr._corpus_vectors(texts, route, first, cache_dir=tmp_path)
    assert first["batches_asked"] == 1
    assert len(state["calls"]) == 2
    second = {}
    sr._corpus_vectors(texts, route, second, cache_dir=tmp_path)
    assert len(state["calls"]) == 3
    assert second["cache_state"] == "reused"
    assert second["batches_cached"] == 1
    state["model"] = "model-b"
    changed = {}
    sr._corpus_vectors(texts, route, changed, cache_dir=tmp_path)
    assert changed["cache_state"] == "new_generation"
    state["probe"] = [0.0, 1.0]
    changed_again = {}
    sr._corpus_vectors(texts, route, changed_again, cache_dir=tmp_path)
    assert changed_again["cache_state"] == "new_generation"
    for path in tmp_path.glob("*.json"):
        data = path.read_text(encoding="utf-8")
        assert all(text not in data for text in texts)
        assert set(json.loads(data)) == {"model", "probe", "vectors"}


def test_unnamed_model_never_reuses_cache(tmp_path, monkeypatch, route):
    calls = []

    def post(_route, texts):
        calls.append(texts)
        return [[1.0, 0.0] for _ in texts]

    monkeypatch.setattr(sr, "_post_embeddings", post)
    for _ in range(2):
        stats = {}
        sr._corpus_vectors(["private"], route, stats, cache_dir=tmp_path)
        assert stats["cache_state"] == "no_answered_model"
    assert len(calls) == 4
    assert list(tmp_path.iterdir()) == []


def test_probe_retry_failure_does_not_read_cache(tmp_path, monkeypatch, route):
    calls, waits = [], []

    def post(_route, texts):
        calls.append(texts)
        raise HTTPError("https://example.test", 429, "refused", None, None)

    monkeypatch.setattr(sr, "_post_embeddings", post)
    with pytest.raises(sr.EmbeddingBatchRefused) as failure:
        sr._corpus_vectors(
            ["private"], route, {}, cache_dir=tmp_path, sleep=waits.append
        )
    assert len(calls) == 4
    assert waits == [2, 5, 15]
    assert failure.value.stats["probe_retries"] == 3
    assert list(tmp_path.iterdir()) == []


def test_model_change_during_build_refuses(tmp_path, monkeypatch, route):
    def post(_route, texts):
        model = "a" if texts == [sr.CORPUS_IDENTITY_PROBE] else "b"
        return sr.EmbeddingResponse([[1.0, 0.0] for _ in texts], model)

    monkeypatch.setattr(sr, "_post_embeddings", post)
    with pytest.raises(ValueError, match="model changed"):
        sr._corpus_vectors(["private"], route, {}, cache_dir=tmp_path)
    assert list(tmp_path.iterdir()) == []
