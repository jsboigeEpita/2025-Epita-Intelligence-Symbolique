"""#3876: one corpus chunk longer than the route's input window darkened the corpus reader.

Measured on ai-01 (06/12, free): the seat's declared embedding pair serves a
2,048-token window. ``chunk_spans`` over the 22 definitions yields one chunk of
9,072 characters, the route answers HTTP 400 for it, its batch of 32 raises
out of ``build_corpus_kb``, and every document of the cycle then reads
``skipped: corpus_failed (cached)``.

Asks:
1. ``chunk_spans`` cuts a chunk longer than ``MAX_CHUNK_CHARS`` into
   contiguous sub-chunks whose spans stay exact; a chunk below the bound is
   unchanged.
2. No refused batch is dropped. A batch still refused after the bound fails
   the build, as before, and its reason carries the batch's longest input.
3. Witnesses on a fake route that refuses every input above N characters with
   a 400, no network.

Seat-free: no key, no network, no real corpus. The planted texts are invented.
"""

from __future__ import annotations

import re
import zlib
from typing import Any, Dict, List, Sequence
from urllib.error import HTTPError

import pytest

import argumentation_analysis.orchestration.invoke_callables as ic
from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.evaluation.opaque_id import opaque_id
from argumentation_analysis.services import semantic_retrieval as sr

_DIM = 96

_RECORDED_METADATA = {
    "discourse_type": "political",
    "era": "unknown",
    "regime_type": "unknown",
    "year_bucket": "unknown",
}

CLAIM = "la gratuité des transports serait financée par l'entretien des routes"

DOC_P_TEXT = (
    "Notre groupe l'affirme sans détour : des transports gratuits dans toute "
    "l'agglomération se financeraient eux-mêmes. La baisse de la circulation "
    "réduirait l'entretien des routes, et cette économie compenserait la "
    "disparition des billets dès la première année."
)

#: One run of words with no sentence terminator, longer than twice the bound:
#: the sentence splitter keeps it whole, as it kept the 9,072-char chunk.
OVERSIZED_RUN = " ".join(f"voirie{i} budget{i}" for i in range(600))

DOC_Q_TEXT = (
    "Le conseil municipal a adopté trois motions hier soir. "
    + OVERSIZED_RUN
    + ". Une élue a défendu la gratuité des transports, financée selon elle "
    "par l'entretien des routes moins usées."
)


def _vector(text: str) -> List[float]:
    vec = [0.0] * _DIM
    for word in re.findall(r"[0-9a-zà-ÿ]+", text.lower()):
        vec[zlib.crc32(word.encode("utf-8")) % _DIM] += 1.0
    return vec


def _refusing_route(limit: int, calls: List[int]):
    """A fake ``/v1/embeddings`` that answers 400 for any input above ``limit``
    characters, as the self-hosted route answers for a prompt over its window."""

    def _post(route: Any, texts: Sequence[str]) -> List[List[float]]:
        calls.append(len(texts))
        if any(len(text) > limit for text in texts):
            raise HTTPError(
                "http://test/v1/embeddings", 400, "Bad Request", None, None  # type: ignore[arg-type]
            )
        return [_vector(text) for text in texts]

    return _post


def _route() -> sr.EmbeddingRoute:
    return sr.EmbeddingRoute("k", "http://test/v1", "fake-embed", "declared")


@pytest.fixture(autouse=True)
def _fresh_module_holders():
    """Neither the KB holder nor the failure holder leaks between tests."""
    for name in ("_CORPUS_KB_HOLDER", "_CORPUS_KB_FAILED"):
        getattr(ic, name).clear()
    yield
    for name in ("_CORPUS_KB_HOLDER", "_CORPUS_KB_FAILED"):
        getattr(ic, name).clear()


def _oversized_chunk_in_main_chunker() -> int:
    """The planted run is one chunk of the existing splitter, above the bound."""
    from argumentation_analysis.services.semantic_index_service import (
        SemanticIndexService,
    )

    lengths = [
        len(str(item.get("text") or "").strip())
        for item in SemanticIndexService.chunk_by_arguments(DOC_Q_TEXT)
    ]
    return max(lengths)


def test_the_planted_run_is_one_chunk_above_the_bound() -> None:
    """Precondition: without it, every witness below would pass vacuously."""
    assert _oversized_chunk_in_main_chunker() > 2 * sr.MAX_CHUNK_CHARS


class TestTheChunkIsBounded:
    def test_no_chunk_exceeds_the_bound(self) -> None:
        chunks = sr.chunk_spans(DOC_Q_TEXT)
        assert chunks
        assert max(len(c.text) for c in chunks) <= sr.MAX_CHUNK_CHARS

    def test_every_sub_chunk_span_is_exact(self) -> None:
        for chunk in sr.chunk_spans(DOC_Q_TEXT):
            assert DOC_Q_TEXT[chunk.start : chunk.end] == chunk.text

    def test_the_sub_chunks_cover_the_oversized_chunk_in_order(self) -> None:
        """Contiguous: in order, no overlap, and only whitespace between two
        sub-chunks of the run, so no word of it is lost."""
        run_start = DOC_Q_TEXT.index(OVERSIZED_RUN)
        run_end = run_start + len(OVERSIZED_RUN) + 1  # the run's own full stop
        pieces = [
            c for c in sr.chunk_spans(DOC_Q_TEXT) if run_start <= c.start < run_end
        ]
        assert len(pieces) >= 3, [len(c.text) for c in pieces]
        assert pieces[0].start == run_start
        assert pieces[-1].end == run_end
        for left, right in zip(pieces, pieces[1:]):
            assert left.end <= right.start
            assert DOC_Q_TEXT[left.end : right.start].strip() == ""

    def test_a_chunk_below_the_bound_is_unchanged(self) -> None:
        """The short document gives exactly its sentences, as before."""
        chunks = sr.chunk_spans(DOC_P_TEXT)
        sentences = [
            s.strip()
            for s in re.split(r"(?<=[.!?])\s+", DOC_P_TEXT)
            if len(s.strip()) >= 15
        ]
        assert [c.text for c in chunks] == sentences
        for chunk in chunks:
            assert DOC_P_TEXT[chunk.start : chunk.end] == chunk.text


class TestTheCorpusKbBuildsAgainstANarrowRoute:
    def test_a_corpus_with_one_oversized_chunk_builds_its_kb(self, monkeypatch) -> None:
        """Red on main: the oversized chunk's batch is refused and the build raises."""
        calls: List[int] = []
        monkeypatch.setattr(
            sr, "_post_embeddings", _refusing_route(sr.MAX_CHUNK_CHARS, calls)
        )
        entries, reason = sr.build_corpus_kb(
            [
                {"id": "doc_p", "full_text": DOC_P_TEXT},
                {"id": "doc_q", "full_text": DOC_Q_TEXT},
            ],
            _route(),
        )
        assert reason == ""
        assert {e.doc_id for e in entries} == {"doc_p", "doc_q"}
        assert calls, "the build made no embedding call"

    def test_a_still_refused_batch_names_its_longest_input(self, monkeypatch) -> None:
        """Anti-pendule: a batch refused after the bound is not dropped. The
        build fails, chained to the route's own error, and names the length."""
        monkeypatch.setattr(sr, "_post_embeddings", _refusing_route(20, []))
        with pytest.raises(sr.EmbeddingBatchRefused) as caught:
            sr.build_corpus_kb([{"id": "doc_p", "full_text": DOC_P_TEXT}], _route())
        longest = max(len(c.text) for c in sr.chunk_spans(DOC_P_TEXT))
        message = str(caught.value)
        assert f"longest input {longest} chars" in message, message
        assert "HTTPError" in message and "400" in message, message
        assert isinstance(caught.value.__cause__, HTTPError)


def _state_for(text: str) -> UnifiedAnalysisState:
    state = UnifiedAnalysisState(initial_text=text)
    state.set_source_metadata(dict(_RECORDED_METADATA))
    state.defining_moves = {
        "moves": [{"kind": "thesis", "quote": CLAIM, "reading": "", "offset": 0}]
    }
    return state


@pytest.fixture
def narrow_route_phase(monkeypatch):
    """The phase on a declared route with a narrow window, over a planted corpus."""
    monkeypatch.setenv(sr.EMBEDDING_KEY_ENV, "k")
    monkeypatch.setenv(sr.EMBEDDING_URL_ENV, "http://test/v1")
    monkeypatch.setenv(sr.EMBEDDING_MODEL_ENV, "fake-embed")
    monkeypatch.setenv("TEXT_CONFIG_PASSPHRASE", "test-passphrase")
    monkeypatch.setenv("OPAQUE_ID_SALT", "test-salt")
    # #3900 — the precision stage resolves a MODEL route once a candidate is
    # above the bar. None here: this file measures the embedding route's
    # window, and a seat with a key in its environment must not be called
    # from a unit test.
    monkeypatch.setattr(
        ic,
        "_build_persona_callable",
        lambda site, max_completion_tokens=None: (None, "no LLM route resolved"),
    )
    monkeypatch.setattr(
        "argumentation_analysis.core.io_manager.load_extract_definitions",
        lambda config_file, b64_derived_key, **kwargs: [
            {"source_name": "planted_p", "full_text": DOC_P_TEXT},
            {"source_name": "planted_q", "full_text": DOC_Q_TEXT},
        ],
    )

    def _install(limit: int) -> None:
        monkeypatch.setattr(sr, "_post_embeddings", _refusing_route(limit, []))

    return _install


async def test_the_phase_reads_the_corpus_on_a_narrow_route(narrow_route_phase):
    """The closing event's shape, seat-free: the corpus status is not
    ``corpus_failed`` and the KB is built. Red on main."""
    narrow_route_phase(sr.MAX_CHUNK_CHARS)
    state = _state_for(DOC_P_TEXT)
    result = await ic._invoke_semantic_index(
        DOC_P_TEXT,
        {"_state_object": state, "analysed_document_id": opaque_id("planted_p")},
    )
    assert result.get("status") == "ran", result
    assert not str(result.get("corpus_status", "")).startswith(
        "skipped: corpus_failed"
    ), result
    assert ic._CORPUS_KB_HOLDER, "no corpus KB was built"


async def test_a_refused_build_names_its_longest_input_in_the_phase(
    narrow_route_phase,
):
    """The reason a run records carries the batch's longest input."""
    narrow_route_phase(20)
    state = _state_for(DOC_P_TEXT)
    result = await ic._invoke_semantic_index(
        DOC_P_TEXT,
        {"_state_object": state, "analysed_document_id": opaque_id("planted_p")},
    )
    reason = str(result.get("corpus_reason", ""))
    assert str(result.get("corpus_status", "")).startswith(
        "skipped: corpus_failed"
    ), result
    assert "longest input" in reason and "HTTPError" in reason, reason
