"""Transient embedding failures retry only the refused batch (#4056)."""

import urllib.error

import pytest

from argumentation_analysis.services import semantic_retrieval as sr

ROUTE = sr.EmbeddingRoute("key", "https://example.invalid", "model", "test")


def test_fifth_batch_retries_without_losing_previous_vectors(monkeypatch):
    calls, waits = [], []

    def post(route, batch):
        calls.append(list(batch))
        if len(calls) == 5:
            raise urllib.error.HTTPError("url", 502, "failed", {}, None)
        return [[float(text)] for text in batch]

    monkeypatch.setattr(sr, "_post_embeddings", post)
    texts = [str(i) for i in range(160)]
    assert sr.embed_texts(texts, ROUTE, sleep=waits.append) == [
        [float(i)] for i in texts
    ]
    assert len(calls) == 6 and calls[4] == calls[5]
    assert waits == [2]


@pytest.mark.parametrize("code,expected", [(502, 4), (429, 4), (400, 1)])
def test_exhaustion_preserves_batch_and_cause(monkeypatch, code, expected):
    calls, waits = [], []

    def post(route, batch):
        calls.append(batch)
        raise urllib.error.HTTPError("url", code, "failed", {}, None)

    monkeypatch.setattr(sr, "_post_embeddings", post)
    with pytest.raises(sr.EmbeddingBatchRefused, match="batch 0-1") as error:
        sr.embed_texts(["a"], ROUTE, sleep=waits.append)
    assert isinstance(error.value.__cause__, urllib.error.HTTPError)
    assert len(calls) == expected
    assert waits == ([2, 5, 15] if expected == 4 else [])


@pytest.mark.parametrize(
    "error",
    [TimeoutError(), ConnectionResetError(), urllib.error.URLError(TimeoutError())],
)
def test_transport_failures_are_retryable(error):
    assert sr._retryable_embedding_error(error)


def test_non_transport_errors_are_not_retryable():
    assert not sr._retryable_embedding_error(ValueError("bad shape"))
    assert not sr._retryable_embedding_error(urllib.error.URLError("bad route"))
