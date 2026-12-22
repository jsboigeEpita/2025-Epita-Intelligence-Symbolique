"""Identity-gated corpus cache; all routes are in-process doubles."""

from array import array
import hashlib
import json
import shutil
from urllib.error import HTTPError

import pytest

from argumentation_analysis.services import semantic_retrieval as sr


@pytest.fixture
def route(monkeypatch):
    monkeypatch.setenv("TEXT_CONFIG_PASSPHRASE", "synthetic-test-secret")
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
    paths = list(tmp_path.glob("*.cache"))
    assert len(paths) == 3
    cipher = sr._corpus_cache_cipher("synthetic-test-secret")
    for path in paths:
        data = path.read_bytes()
        assert all(text.encode() not in data for text in texts)
        header, packed = cipher.decrypt(data).split(b"\n", 1)
        parsed = json.loads(header)
        assert set(parsed) == {"model", "probe", "keys", "byteorder", "itemsize"}
        assert len(packed) == len(parsed["keys"]) * len(parsed["probe"]) * 4
        assert all(
            hashlib.sha256(text.encode()).hexdigest() not in parsed["keys"]
            for text in texts
        )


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
    with pytest.raises(sr.EmbeddingBatchRefused, match="model changed") as failure:
        sr._corpus_vectors(["private"], route, {}, cache_dir=tmp_path)
    assert failure.value.stats["probe_calls"] == 1
    assert failure.value.stats["batches_asked"] == 1
    assert list(tmp_path.iterdir()) == []


def test_query_rejects_answered_model_change(monkeypatch, route):
    monkeypatch.setattr(
        sr,
        "_post_embeddings",
        lambda _route, texts: sr.EmbeddingResponse([[1.0, 0.0]], "other"),
    )
    kb = [
        sr.CorpusEntry(
            doc_id="synthetic", start=0, end=5, vector=array("f", [1.0, 0.0])
        )
    ]
    with pytest.raises(ValueError, match="model changed"):
        sr.query_corpus_for_claim("claim", kb, route, expected_model="original")


def test_failed_build_preserves_only_completed_batches(tmp_path, monkeypatch, route):
    texts = [f"private input {i}" for i in range(40)]
    calls = []
    fail = [True]

    def post(_route, inputs):
        calls.append(list(inputs))
        if inputs != [sr.CORPUS_IDENTITY_PROBE] and len(inputs) == 8 and fail[0]:
            raise HTTPError("https://example.test", 400, "refused", None, None)
        return sr.EmbeddingResponse([[1.0, 0.0] for _ in inputs], "model")

    monkeypatch.setattr(sr, "_post_embeddings", post)
    with pytest.raises(sr.EmbeddingBatchRefused):
        sr._corpus_vectors(texts, route, {}, cache_dir=tmp_path)
    assert len(list(tmp_path.glob("*.cache"))) == 1
    fail[0] = False
    calls.clear()
    stats = {}
    assert len(sr._corpus_vectors(texts, route, stats, cache_dir=tmp_path)) == 40
    assert [len(call) for call in calls] == [1, 8]
    assert stats["batches_cached"] == 1
    files = list(tmp_path.glob("*.cache"))
    assert len(files) == 2
    cipher = sr._corpus_cache_cipher("synthetic-test-secret")
    assert sorted(
        len(json.loads(cipher.decrypt(path.read_bytes()).split(b"\n", 1)[0])["keys"])
        for path in files
    ) == [
        8,
        32,
    ]


def test_independent_compatible_segments_are_merged(tmp_path, monkeypatch, route):
    calls = []

    def post(_route, texts):
        calls.append(list(texts))
        vectors = {
            sr.CORPUS_IDENTITY_PROBE: [1.0, 0.0],
            "left private": [0.2, 0.8],
            "right private": [0.3, 0.7],
        }
        return sr.EmbeddingResponse([vectors[text] for text in texts], "model")

    monkeypatch.setattr(sr, "_post_embeddings", post)
    left, right, shared = (tmp_path / name for name in ("left", "right", "shared"))
    shared.mkdir()
    sr._corpus_vectors(["left private"], route, {}, cache_dir=left)
    sr._corpus_vectors(["right private"], route, {}, cache_dir=right)
    for directory in (left, right):
        for path in directory.glob("*.cache"):
            shutil.copyfile(path, shared / path.name)
    calls.clear()
    stats = {}
    vectors = sr._corpus_vectors(
        ["right private", "left private"], route, stats, cache_dir=shared
    )
    assert all(isinstance(vector, array) for vector in vectors)
    assert list(vectors[0]) == pytest.approx([0.3, 0.7])
    assert list(vectors[1]) == pytest.approx([0.2, 0.8])
    assert stats["segments_read"] == 2
    assert calls == [[sr.CORPUS_IDENTITY_PROBE]]
    assert stats["batches_cached"] == 1


def test_unreadable_segment_is_named_and_never_adopted(tmp_path, monkeypatch, route):
    monkeypatch.setattr(
        sr,
        "_post_embeddings",
        lambda _route, texts: sr.EmbeddingResponse(
            [[1.0, 0.0] for _ in texts], "model"
        ),
    )
    sr._corpus_vectors(["private"], route, {}, cache_dir=tmp_path)
    prefix = next(tmp_path.glob("*.cache")).name.split("-")[0]
    (tmp_path / f"{prefix}-99999999999999999999-broken.cache").write_bytes(
        b"not a cache"
    )
    stats = {}
    sr._corpus_vectors(["private"], route, stats, cache_dir=tmp_path)
    assert stats["cache_read_stop"] == "unreadable_segment"
    assert stats["segments_read"] == 0
    assert stats["batches_asked"] == 1


def test_no_passphrase_disables_persistent_cache(tmp_path, monkeypatch, route):
    monkeypatch.delenv("TEXT_CONFIG_PASSPHRASE")
    monkeypatch.setattr(
        sr,
        "_post_embeddings",
        lambda _route, texts: sr.EmbeddingResponse(
            [[1.0, 0.0] for _ in texts], "model"
        ),
    )
    stats = {}
    sr._corpus_vectors(["private"], route, stats, cache_dir=tmp_path)
    assert stats["cache_state"] == "no_cache_key"
    assert list(tmp_path.iterdir()) == []


def test_write_failure_keeps_vectors_and_stops_writing(tmp_path, monkeypatch, route):
    monkeypatch.setattr(
        sr,
        "_post_embeddings",
        lambda _route, texts: sr.EmbeddingResponse(
            [[0.2, 0.8] for _ in texts], "model"
        ),
    )
    calls = []

    def fail_rename(source, destination):
        calls.append((source, destination))
        raise OSError(28, "disk full")

    monkeypatch.setattr(sr.os, "rename", fail_rename)
    texts = [f"private input {i}" for i in range(40)]
    stats = {}
    result = sr._corpus_vectors(texts, route, stats, cache_dir=tmp_path)
    assert len(calls) == 1
    assert stats["cache_write_error"] == "OSError"
    assert list(tmp_path.iterdir()) == []
    monkeypatch.delenv("TEXT_CONFIG_PASSPHRASE")
    reference = sr._corpus_vectors(texts, route, {}, cache_dir=tmp_path)
    assert result == reference


@pytest.mark.parametrize("field,value", [("itemsize", 8), ("byteorder", "invalid")])
def test_incompatible_float_layout_is_refused(
    tmp_path, monkeypatch, route, field, value
):
    monkeypatch.setattr(
        sr,
        "_post_embeddings",
        lambda _route, texts: sr.EmbeddingResponse(
            [[1.0, 0.0] for _ in texts], "model"
        ),
    )
    sr._corpus_vectors(["private"], route, {}, cache_dir=tmp_path)
    path = next(tmp_path.glob("*.cache"))
    cipher = sr._corpus_cache_cipher("synthetic-test-secret")
    header, packed = cipher.decrypt(path.read_bytes()).split(b"\n", 1)
    data = json.loads(header)
    data[field] = value
    path.write_bytes(cipher.encrypt(json.dumps(data).encode() + b"\n" + packed))
    stats = {}
    sr._corpus_vectors(["private"], route, stats, cache_dir=tmp_path)
    assert stats["cache_read_stop"] == "unreadable_segment"
    assert stats["segments_read"] == 0
    assert stats["batches_asked"] == 1


def test_finite_input_that_overflows_float32_is_refused(tmp_path, monkeypatch, route):
    def post(_route, texts):
        vectors = [
            [1.0, 0.0] if text == sr.CORPUS_IDENTITY_PROBE else [1e100, 0.0]
            for text in texts
        ]
        return sr.EmbeddingResponse(vectors, "model")

    monkeypatch.setattr(sr, "_post_embeddings", post)
    with pytest.raises(sr.EmbeddingBatchRefused, match="float32 range"):
        sr._corpus_vectors(["private"], route, {}, cache_dir=tmp_path)
    assert list(tmp_path.iterdir()) == []
