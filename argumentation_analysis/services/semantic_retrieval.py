"""Corpus retrieval for the analysed document (#3387 repoint).

The semantic-index phase used to index the run's OWN extracted arguments and
search them back, filtered on the run's namespace (measured in R1300: no
corpus was ever indexed, and nothing outside the writer read the refs). The
repoint decided on 2026-11-05 indexes the document under analysis instead —
``chunk_by_arguments`` over its own text — and answers the run's question:
the central thesis the first reading named (#3415).

Privacy (CLAUDE.md "Dataset Privacy Discipline", rules 1, 4, 5 and 7):

- decrypted text and spans remain in memory; corpus vectors and keyed content
  digests are encrypted under the gitignored evaluation results directory;
  these derived data remain sensitive and must not be published;
- the phase never writes document text into a tracked file or a commit; this
  module returns OFFSETS into the text the caller already holds, so the state
  records where to look, not what is there.

The only external requirement is an OpenAI-compatible ``/v1/embeddings``
endpoint. Its **key and base URL are read as a PAIR from one source**
(decision 2, the rule #3414 established for the judge): a key from one place
and a URL from another is how a run silently points at the wrong host. The
default source is the pipeline's own provider route
(``llm_service.resolve_chat_endpoint``), which is a PAID route — this module
makes no "free" claim; a dedicated endpoint is declared as a pair and used
alone.
"""

from __future__ import annotations

from array import array

import hashlib
import hmac
import json
import logging
import math
import os
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from cryptography.fernet import Fernet, InvalidToken

logger = logging.getLogger(__name__)

#: Default embedding model when the route does not name one. Declared here
#: once so the phase, the tests and the docs cannot spell three defaults.
DEFAULT_EMBEDDING_MODEL = "text-embedding-3-small"

#: The dedicated-endpoint pair. Both or neither: half a pair is not a route
#: (see :func:`resolve_embedding_route`), and the caller names the reason.
EMBEDDING_KEY_ENV = "SEMANTIC_INDEX_EMBEDDING_API_KEY"
EMBEDDING_URL_ENV = "SEMANTIC_INDEX_EMBEDDING_BASE_URL"
EMBEDDING_MODEL_ENV = "SEMANTIC_INDEX_EMBEDDING_MODEL"

#: Chunks per HTTP call. A document's own text yields a few hundred chunks at
#: panel scale; batching keeps the request body bounded.
EMBED_BATCH_SIZE = 32

#: How many spans the phase hands the budget selector. Small on purpose: the
#: selector keeps its own budget, and a hint that names half the document
#: stops being a hint.
DEFAULT_TOP_K = 5

#: Longest chunk, in characters, that :func:`chunk_spans` hands the embedder
#: (#3876). Sized for the narrowest route served: the fleet's self-hosted
#: endpoint has a 2,048-token window, and the refused corpus chunk measured on
#: 06/12 was 9,072 characters for at least 2,049 tokens. 4,000 characters
#: keeps a margin of about half the window. A chunk at or below the bound is
#: left as it is.
MAX_CHUNK_CHARS = 4000


class EmbeddingBatchRefused(RuntimeError):
    """A batch the embeddings route refused, named with its longest input.

    Raised from the route's own failure (``__cause__``), never instead of it:
    the reason a run records still carries the original type and message, and
    the batch's longest input says whether the input window is the cause
    without a probe (#3876 ask 2). Nothing is dropped: the whole build fails,
    as it did before.
    """


@dataclass(frozen=True)
class EmbeddingRoute:
    """Where to embed, and which source said so.

    ``source`` is written into the phase output so a run can say whether it
    spent the provider route or a declared local endpoint. It is a fact about
    the run, never a claim that the call was free.
    """

    api_key: str
    base_url: str
    model: str
    source: str


@dataclass(frozen=True)
class Chunk:
    """One in-memory chunk: its span in the document, and its text."""

    start: int
    end: int
    text: str


def resolve_embedding_route() -> Tuple[Optional[EmbeddingRoute], str]:
    """Resolve the embedding route, or name why there is none.

    Returns ``(route, reason)``. ``reason`` is ``""`` when a route exists and
    otherwise names the absent source — an honest skip, never a silent one.

    The dedicated pair wins when both halves are set; half a pair is refused
    rather than completed from the other source (that completion is exactly
    the key-here-URL-there drift #3414 removed).
    """
    key = (os.environ.get(EMBEDDING_KEY_ENV) or "").strip()
    url = (os.environ.get(EMBEDDING_URL_ENV) or "").strip()
    model = (
        os.environ.get(EMBEDDING_MODEL_ENV) or ""
    ).strip() or DEFAULT_EMBEDDING_MODEL
    if key and url:
        return EmbeddingRoute(key, url.rstrip("/"), model, "declared"), ""
    if key or url:
        missing = EMBEDDING_URL_ENV if key else EMBEDDING_KEY_ENV
        return (
            None,
            (
                f"{EMBEDDING_KEY_ENV} and {EMBEDDING_URL_ENV} are a PAIR read "
                f"from one source: {missing} is unset while its half is set "
                "(a key from one place and a URL from another is how a run "
                "points at the wrong host)"
            ),
        )
    # Default: the pipeline's provider route — one resolver, so key and URL
    # come from the same declaration. #3667 ask 1: the named Anthropic route
    # (#3096 item 6) serves no ``/v1/embeddings`` — its absence is named
    # BEFORE any call (c21 measured 8 documents of 404 over a phase table
    # that read ``completed``). Read from the resolver's own route identity,
    # never from the model name (anti-pendule). A declared pair above wins.
    from argumentation_analysis.core.llm_service import (
        _resolve_named_anthropic_route,
        resolve_chat_endpoint,
    )

    if _resolve_named_anthropic_route() is not None:
        return (
            None,
            (
                "no embedding route: the named Anthropic chat route serves no "
                f"/v1/embeddings endpoint — declare the {EMBEDDING_KEY_ENV} / "
                f"{EMBEDDING_URL_ENV} pair to give the semantic lens a route"
            ),
        )
    api_key, base_url, _chat_model = resolve_chat_endpoint()
    if not api_key:
        return None, "no embedding route: no provider key and no declared pair"
    return EmbeddingRoute(api_key, base_url.rstrip("/"), model, "provider"), ""


class EmbeddingResponse(list):  # type: ignore[type-arg]
    """Vectors with the model actually named by the endpoint, if any."""

    def __init__(self, vectors: List[List[float]], model: str) -> None:
        super().__init__(vectors)
        self.model = model


def _post_embeddings(route: EmbeddingRoute, texts: Sequence[str]) -> List[List[float]]:
    """One ``/v1/embeddings`` call. Raises on transport or shape failure."""
    body = json.dumps({"model": route.model, "input": list(texts)}).encode("utf-8")
    request = urllib.request.Request(
        f"{route.base_url}/embeddings",
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {route.api_key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(
        request, timeout=60
    ) as response:  # noqa: S310 — the route is configured, not user input
        payload = json.loads(response.read().decode("utf-8"))
    data = payload.get("data")
    if not isinstance(data, list) or len(data) != len(texts):
        raise ValueError(
            "embeddings endpoint returned %s vectors for %d inputs"
            % (len(data) if isinstance(data, list) else "no", len(texts))
        )
    vectors: List[List[float]] = []
    for item in data:
        vector = item.get("embedding") if isinstance(item, dict) else None
        if not isinstance(vector, list) or not vector:
            raise ValueError("embeddings endpoint returned an empty vector")
        vectors.append([float(x) for x in vector])
    model = payload.get("model")
    return EmbeddingResponse(vectors, model.strip() if isinstance(model, str) else "")


def _retryable_embedding_error(exc: Exception) -> bool:
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code == 429 or 500 <= exc.code < 600
    if isinstance(exc, urllib.error.URLError):
        return isinstance(exc.reason, (TimeoutError, ConnectionError))
    return isinstance(exc, (TimeoutError, ConnectionError))


def embed_texts(
    texts: Sequence[str],
    route: EmbeddingRoute,
    *,
    sleep: Callable[[float], None] = time.sleep,
) -> List[List[float]]:
    """Embed every text, in bounded batches, preserving input order.

    A refused batch is not dropped (a KB with a hole would still read
    ``ran``): the failure propagates as :class:`EmbeddingBatchRefused`,
    chained to the route's own exception, with the batch's position and its
    longest input length in the message (#3876 ask 2).
    """
    vectors: List[List[float]] = []
    answered_models: List[str] = []
    for start in range(0, len(texts), EMBED_BATCH_SIZE):
        batch = list(texts[start : start + EMBED_BATCH_SIZE])
        for attempt in range(4):
            try:
                response = _post_embeddings(route, batch)
                answered_models.append(getattr(response, "model", ""))
                vectors.extend(response)
                break
            except Exception as exc:
                if attempt < 3 and _retryable_embedding_error(exc):
                    sleep((2, 5, 15)[attempt])
                    continue
                longest = max((len(text) for text in batch), default=0)
                raise EmbeddingBatchRefused(
                    f"batch {start}-{start + len(batch)} of {len(texts)} inputs "
                    f"refused (longest input {longest} chars): "
                    f"{type(exc).__name__}: {exc}"
                ) from exc
    model = (
        answered_models[0] if answered_models and len(set(answered_models)) == 1 else ""
    )
    return EmbeddingResponse(vectors, model)


def _bounded_pieces(text: str, start: int, end: int, limit: int) -> List[Chunk]:
    """Cut ``text[start:end]`` into contiguous pieces of at most ``limit`` chars.

    Each piece is cut at the last whitespace in the second half of its window
    (a hard cut at ``limit`` when there is none), and its surrounding
    whitespace is trimmed by moving the offsets, never by editing the text:
    every piece satisfies ``text[piece.start:piece.end] == piece.text``. A
    span at or below the bound comes back as one piece, unchanged.
    """
    if end - start <= limit:
        return [Chunk(start=start, end=end, text=text[start:end])]
    pieces: List[Chunk] = []
    cursor = start
    while cursor < end:
        cut = min(cursor + limit, end)
        if cut < end:
            for index in range(cut, cursor + limit // 2, -1):
                if text[index].isspace():
                    cut = index
                    break
        piece_start, piece_end = cursor, cut
        while piece_start < piece_end and text[piece_start].isspace():
            piece_start += 1
        while piece_end > piece_start and text[piece_end - 1].isspace():
            piece_end -= 1
        if piece_end > piece_start:
            pieces.append(
                Chunk(
                    start=piece_start, end=piece_end, text=text[piece_start:piece_end]
                )
            )
        cursor = cut
    return pieces


def chunk_spans(text: str) -> List[Chunk]:
    """Chunk the document's own text, with the span of each chunk.

    Reuses the existing ``chunk_by_arguments`` chunker (its sentence fallback
    answers for a document with no fact-extraction output) rather than
    introducing a second splitter. The chunker returns stripped strings, so
    the span is recovered by walking a cursor through the source: a chunk the
    text does not carry verbatim has no span and is dropped — an offset that
    does not point at the quote is worse than no offset.

    A chunk longer than :data:`MAX_CHUNK_CHARS` is cut into contiguous
    sub-chunks with exact spans (#3876): one oversized chunk refused by the
    route used to fail its whole batch, and with it the corpus KB for the
    whole cycle.
    """
    from argumentation_analysis.services.semantic_index_service import (
        SemanticIndexService,
    )

    raw = SemanticIndexService.chunk_by_arguments(text)
    chunks: List[Chunk] = []
    cursor = 0
    for item in raw:
        chunk_text = str(item.get("text") or "").strip()
        if not chunk_text:
            continue
        start = text.find(chunk_text, cursor)
        if start < 0:
            start = text.find(chunk_text)
        if start < 0:
            continue
        end = start + len(chunk_text)
        chunks.extend(_bounded_pieces(text, start, end, MAX_CHUNK_CHARS))
        cursor = max(cursor, end)
    return chunks


def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
    dot = sum(a * b for a, b in zip(left, right))
    norm = math.sqrt(sum(a * a for a in left)) * math.sqrt(sum(b * b for b in right))
    return dot / norm if norm else 0.0


#: Minimum cosine for a corpus chunk to become a CANDIDATE (#3548 ask 4). The
#: bar is a PRE-FILTER, not a verdict (#3900): above it, a chunk is a topic
#: neighbour until the precision stage says otherwise. Measured on 07/12
#: (R1269, free read on the real embedding route, 10 states of c23a): 5 of
#: the 7 documents with a match got a passage that does not make their claim,
#: and invented generic political sentences scored as high as the true
#: matches. No bar on the score alone separates them, so the value is not
#: tuned: it decides what ``corpus_match_verifier`` reads, and only that
#: stage's ``same_claim`` reaches the reader.
#: On the planted witness corpus (crc32 bag-of-words fake) the bar is
#: measured: the paraphrase chunk scores 0.5951 against the claim, the corpus
#: with the paraphrase removed never exceeds 0.4281 (function-word overlap),
#: and an off-topic document stays under 0.26 — 0.5 keeps the finding as a
#: candidate and drops the noise. The value rides in the answer so a run
#: reports the bar it applied.
CORPUS_MATCH_THRESHOLD = 0.5


@dataclass(frozen=True)
class CorpusEntry:
    """One in-memory corpus chunk: its document (opaque id), its span, its vector.

    Shape A of the design note — volatile, built for one run, dropped with
    the process. The chunk's TEXT never enters an entry: the corpus is
    decrypted in memory and stays there (rules 1, 5 and 7).
    """

    doc_id: str
    start: int
    end: int
    #: Compact float32 storage (#3548 R1205): at panel scale (31k chunks,
    #: 1536 dims) Python float tuples compute to about 1.5 GB held for the
    #: whole process; ``array('f')`` holds the same vectors in about a tenth.
    vector: "array[float]"


def corpus_text_of(item: Dict[str, Any]) -> str:
    """The text a definition contributes to the corpus.

    The ONE rule both ends of a corpus match address: ``build_corpus_kb``
    chunks this text, so a recorded span is an offset into IT — stripped —
    and :func:`read_corpus_passages` slices the same one.
    """
    return str(item.get("full_text") or item.get("text") or "").strip()


def read_corpus_passages(
    definitions: Sequence[Dict[str, Any]], matches: Sequence[Dict[str, Any]]
) -> Dict[Tuple[str, int, int], str]:
    """The passage behind each recorded match (#3900), in memory only.

    ``definitions`` is the decrypted corpus as ``load_extract_definitions``
    returns it, each item already carrying its opaque ``id`` — the shape
    ``build_corpus_kb`` consumed. Returns ``{(doc, start, end): passage}``. A
    match whose document or span is not in the corpus has no entry, and the
    caller names the absence. Nothing here is written anywhere: the passages
    live for the precision stage's call and are dropped with it.
    """
    texts = {
        str(item.get("id") or ""): corpus_text_of(item)
        for item in definitions or []
        if isinstance(item, dict)
    }
    passages: Dict[Tuple[str, int, int], str] = {}
    for match in matches or []:
        if not isinstance(match, dict):
            continue
        doc = str(match.get("doc") or "")
        start, end = match.get("start"), match.get("end")
        text = texts.get(doc)
        if (
            text is None
            or isinstance(start, bool)
            or isinstance(end, bool)
            or not isinstance(start, int)
            or not isinstance(end, int)
            or start < 0
            or end <= start
        ):
            continue
        passages[(doc, start, end)] = text[start:end]
    return passages


# A public, fixed sentence: this probe never contains corpus text.
CORPUS_IDENTITY_PROBE = "Hi."
CORPUS_CACHE_DIR = (
    Path(__file__).resolve().parents[2]
    / "argumentation_analysis"
    / "evaluation"
    / "results"
    / "corpus_embedding_cache"
)


def _corpus_cache_cipher(passphrase: str) -> Fernet:
    """Use a domain-separated key from the project's established KDF."""
    from argumentation_analysis.services.crypto_service import CryptoService

    service = CryptoService(fixed_salt=b"corpus-cache-v1!")
    key = service.derive_key_from_passphrase(passphrase)
    if key is None:
        raise ValueError("corpus cache key derivation failed")
    return Fernet(key)


class CorpusEntries(list):  # type: ignore[type-arg]
    """In-memory entries with construction counters, retained by the holder."""

    def __init__(self, values: List[CorpusEntry], stats: Dict[str, Any]) -> None:
        super().__init__(values)
        self.stats = stats


def _corpus_vectors(
    texts: Sequence[str],
    route: EmbeddingRoute,
    stats: Dict[str, Any],
    *,
    sleep: Callable[[float], None] = time.sleep,
    cache_dir: Optional[Path] = None,
) -> List[array]:  # type: ignore[type-arg]
    """Probe first; use only matching immutable vector-only generations."""
    directory = cache_dir if cache_dir is not None else CORPUS_CACHE_DIR
    secret = (os.environ.get("TEXT_CONFIG_PASSPHRASE") or "").encode("utf-8")
    route_key = hashlib.sha256(
        json.dumps(
            ["encrypted-v3-float32", route.base_url, route.model, route.source]
        ).encode("utf-8")
    ).hexdigest()
    stats.update(
        build_id=uuid4().hex,
        scope="shared_build_not_per_document",
        probe_calls=0,
        probe_retries=0,
        batches_asked=0,
        batch_calls=0,
        batches_retried=0,
        batches_cached=0,
        cache_state="unprobed",
        cache_write_error=None,
    )

    def call(batch: Sequence[str], probe: bool) -> List[List[float]]:
        if not probe:
            stats["batches_asked"] += 1
        for attempt in range(4):
            stats["probe_calls" if probe else "batch_calls"] += 1
            try:
                return _post_embeddings(route, batch)
            except Exception as exc:
                if attempt < 3 and _retryable_embedding_error(exc):
                    stats["probe_retries" if probe else "batches_retried"] += 1
                    sleep((2, 5, 15)[attempt])
                    continue
                error = EmbeddingBatchRefused(
                    f"{'probe' if probe else 'corpus batch'} refused "
                    f"(longest input {max((len(text) for text in batch), default=0)} chars): "
                    f"{type(exc).__name__}: {exc}"
                )
                error.stats = stats  # type: ignore[attr-defined]
                raise error from exc
        raise AssertionError("unreachable")

    def identity_error(message: str) -> EmbeddingBatchRefused:
        error = EmbeddingBatchRefused(message)
        error.stats = stats  # type: ignore[attr-defined]
        return error

    probe_response = call([CORPUS_IDENTITY_PROBE], True)
    probe = probe_response[0]
    model = getattr(probe_response, "model", "")
    stats["answered_model"] = model
    if not probe or not all(math.isfinite(x) for x in probe) or not any(probe):
        raise identity_error("embedding identity probe is invalid")
    dimension = len(probe)
    cached: Dict[str, array] = {}  # type: ignore[type-arg]
    stats["cache_state"] = (
        "no_answered_model"
        if not model
        else "no_cache_key" if not secret else "new_generation"
    )
    try:
        cipher = (
            _corpus_cache_cipher(secret.decode("utf-8")) if model and secret else None
        )
    except Exception as exc:
        raise identity_error(
            f"corpus cache key derivation failed: {type(exc).__name__}"
        ) from exc
    stats["cache_read_stop"] = "end"
    stats["segments_read"] = 0
    if cipher is not None and directory.exists():
        # Merge concurrent segments, but stop at an older identity generation.
        for path in sorted(directory.glob(route_key + "-*.cache"), reverse=True):
            try:
                header, raw_vectors = cipher.decrypt(path.read_bytes()).split(b"\n", 1)
                data = json.loads(header)
                if (
                    data["byteorder"] != sys.byteorder
                    or data["itemsize"] != array("f").itemsize
                    or data["itemsize"] != 4
                ):
                    raise ValueError("incompatible float32 representation")
                old_probe = data["probe"]
                if (
                    data["model"] != model
                    or len(old_probe) != dimension
                    or not all(math.isfinite(x) for x in old_probe)
                    or _cosine(probe, old_probe) < 0.9999
                ):
                    stats["cache_read_stop"] = "identity_boundary"
                    break
                keys_in_segment = data["keys"]
                width = dimension * data["itemsize"]
                if (
                    not isinstance(keys_in_segment, list)
                    or any(not isinstance(key, str) for key in keys_in_segment)
                    or len(raw_vectors) != len(keys_in_segment) * width
                ):
                    raise ValueError("invalid cached vector layout")
                segment_vectors = {}
                for index, key in enumerate(keys_in_segment):
                    vector = array("f")
                    vector.frombytes(raw_vectors[index * width : (index + 1) * width])
                    if not all(math.isfinite(x) for x in vector):
                        raise ValueError("invalid cached vector")
                    segment_vectors[key] = vector
                for key, vector in segment_vectors.items():
                    cached.setdefault(key, vector)
                stats["cache_state"] = "reused"
                stats["segments_read"] += 1
            except (OSError, InvalidToken, ValueError, TypeError, KeyError):
                stats["cache_read_stop"] = "unreadable_segment"
                break  # An unreadable segment might hide an identity boundary.
    keys = [
        hmac.new(secret, text.encode("utf-8"), hashlib.sha256).hexdigest()
        for text in texts
    ]
    result: List[array] = []  # type: ignore[type-arg]
    added: Dict[str, array] = {}  # type: ignore[type-arg]
    for start in range(0, len(texts), EMBED_BATCH_SIZE):
        batch_texts = texts[start : start + EMBED_BATCH_SIZE]
        batch_keys = keys[start : start + EMBED_BATCH_SIZE]
        missing = [
            (key, text)
            for key, text in zip(batch_keys, batch_texts)
            if key not in cached and key not in added
        ]
        if not missing:
            stats["batches_cached"] += 1
        else:
            response = call([text for _, text in missing], False)
            answered = getattr(response, "model", "")
            if model and answered != model:
                raise identity_error(
                    "embedding model changed or disappeared during corpus build"
                )
            if any(
                len(v) != dimension or not all(math.isfinite(x) for x in v)
                for v in response
            ):
                raise identity_error(
                    "embedding dimension or values changed during corpus build"
                )
            try:
                delta = {
                    key: array("f", vector)
                    for (key, _), vector in zip(missing, response)
                }
            except OverflowError as exc:
                raise identity_error("embedding values exceed float32 range") from exc
            if any(not all(math.isfinite(x) for x in v) for v in delta.values()):
                raise identity_error("embedding values exceed float32 range")
            added.update(delta)
            if cipher is not None and stats["cache_write_error"] is None:
                destination = (
                    directory / f"{route_key}-{time.time_ns()}-{uuid4().hex}.cache"
                )
                temporary = destination.with_suffix(".pending")
                created = False
                try:
                    directory.mkdir(parents=True, exist_ok=True)
                    header = json.dumps(
                        {
                            "model": model,
                            "probe": probe,
                            "keys": list(delta),
                            "byteorder": sys.byteorder,
                            "itemsize": array("f").itemsize,
                        }
                    ).encode("utf-8")
                    if array("f").itemsize != 4:
                        raise OSError("float32 representation unavailable")
                    payload = (
                        header + b"\n" + b"".join(v.tobytes() for v in delta.values())
                    )
                    encrypted = cipher.encrypt(payload)
                    with temporary.open("xb") as handle:
                        created = True
                        handle.write(encrypted)
                    os.rename(temporary, destination)
                except OSError as exc:
                    stats["cache_write_error"] = type(exc).__name__
                    if created:
                        try:
                            temporary.unlink(missing_ok=True)
                        except OSError:
                            logger.warning(
                                "Could not remove incomplete corpus cache segment"
                            )
        result.extend((cached if key in cached else added)[key] for key in batch_keys)
    return result


def build_corpus_kb(
    definitions: Sequence[Dict[str, Any]],
    route: EmbeddingRoute,
    exclude_doc_id: str = "",
) -> Tuple[List[CorpusEntry], str]:
    """Build the corpus KB: chunk and embed every OTHER document (#3548 ask 3).

    ``definitions`` is ``load_extract_definitions``'s in-memory output — a
    list of ``{"id": …, "source_name": …, "full_text": …}`` items. The
    analysed document is excluded by its own id: a query must never be
    answered by the document it came from. Returns ``(entries, reason)``;
    ``reason`` is ``""`` when at least one chunk entered the KB and
    otherwise names the absence.
    """
    pending: List[Tuple[str, int, int, str]] = []
    for item in definitions or []:
        if not isinstance(item, dict):
            continue
        doc_id = str(item.get("id") or "").strip()
        text = corpus_text_of(item)
        if not doc_id or not text or doc_id == exclude_doc_id:
            continue
        for chunk in chunk_spans(text):
            pending.append((doc_id, chunk.start, chunk.end, chunk.text))
    if not pending:
        return [], "no corpus document yielded a chunk"
    stats: Dict[str, Any] = {}
    vectors = _corpus_vectors([text for _, _, _, text in pending], route, stats)
    entries = [
        CorpusEntry(doc_id=doc_id, start=start, end=end, vector=vector)
        for (doc_id, start, end, _), vector in zip(pending, vectors)
    ]
    return CorpusEntries(entries, stats), ""


def query_corpus_for_claim(
    claim: str,
    kb: Sequence[CorpusEntry],
    route: EmbeddingRoute,
    threshold: float = CORPUS_MATCH_THRESHOLD,
    top_k: int = DEFAULT_TOP_K,
    expected_model: str = "",
) -> Dict[str, Any]:
    """Rank the corpus KB against the claim — cosine, v1's own solver (ask 5).

    The answer lists the other documents' chunks above ``threshold`` as
    ``{doc, start, end, score}`` (ask 4): offsets into texts the caller
    already holds, never the texts themselves. The threshold rides in the
    answer — a run reports the bar it applied. What it lists is CANDIDATES
    for the precision stage (#3900), not verified matches: the stage reads
    each passage and records its verdict next to these offsets.
    """
    if not kb:
        return {
            "matches": [],
            "threshold": threshold,
            "chunks": 0,
            "ranked": 0,
            "reason": "the corpus KB is empty",
        }
    response = embed_texts([claim], route)
    if expected_model and getattr(response, "model", "") != expected_model:
        raise ValueError("embedding model changed or disappeared before corpus query")
    query_vector = response[0]
    if any(len(entry.vector) != len(query_vector) for entry in kb):
        raise ValueError("embedding dimension changed before corpus query")
    scored = sorted(
        (
            (_cosine(entry.vector, query_vector), index)
            for index, entry in enumerate(kb)
        ),
        key=lambda pair: (-pair[0], pair[1]),
    )
    top = scored[: max(0, top_k)]
    matches = [
        {
            "doc": kb[index].doc_id,
            "start": kb[index].start,
            "end": kb[index].end,
            "score": round(score, 4),
        }
        for score, index in top
        if score >= threshold
    ]
    return {
        "matches": matches,
        "threshold": threshold,
        "chunks": len(kb),
        "ranked": len(scored),
        "reason": "",
    }


def _thesis_part(state: Any) -> str:
    """The FIRST READING's ``thesis`` move — its verified citation and its
    reading, joined; ``""`` when the reading named none. The one place the
    thesis is derived, so the query's fallback and the precision stage can
    never read it two different ways. #4037 — among the SPEAKER's moves: an
    entry offered as the thesis whose quote lies in a bracketed note is the
    editor's, and names no thesis here."""
    from argumentation_analysis.agents.core.reading import speaker_moves as _moves

    for move in _moves(state):
        if str(move.get("kind") or "") != "thesis":
            continue
        quote = str(move.get("quote") or "").strip()
        reading = str(move.get("reading") or "").strip()
        part = " — ".join(p for p in (quote, reading) if p)
        if part:
            return part
    return ""


def corpus_claim_from_state(state: Any) -> Tuple[str, str]:
    """The claim the corpus is queried for (#3548 ask 2).

    One the strategist's ``players`` attribute to a side (``interests`` —
    what this player wants, in the strategist's own words); the FIRST
    READING's thesis when no player recorded one. The historian's
    ``context_note`` is NEVER a source — model knowledge about the world is
    not a claim the corpus makes. Returns ``(claim, reason)``; ``reason`` is
    ``""`` when a claim exists. In the spectacular panel workflow, indexing
    precedes the strategist, so a fresh run normally queries the thesis;
    pre-populated states or other workflows can supply players instead.

    #3900 ask 5 — this is the QUERY's input, unchanged (form (b) of item
    128b): an objective is a legitimate thing to rank passages against. What
    the precision stage compares a passage to is the THESIS alone
    (:func:`corpus_thesis_from_state`); an objective cannot be checked as
    « the same thesis » (family #1019: a field read as what it is not).
    """
    if state is None:
        return "", "no state object — no claim to look up"
    read = getattr(state, "strategic_read", None)
    players = read.get("players") if isinstance(read, dict) else None
    for player in players or []:
        if not isinstance(player, dict):
            continue
        claim = str(player.get("interests") or "").strip()
        if claim:
            return claim, ""
    thesis = _thesis_part(state)
    if thesis:
        return thesis, ""
    return "", "no strategist claim and no thesis — nothing to look up"


def corpus_thesis_from_state(state: Any) -> Tuple[str, str]:
    """The thesis a corpus passage must match (#3900 ask 5, item 128b).

    The FIRST READING's ``thesis`` move only — its verified citation and its
    reading. ``strategic_read.players[].interests`` is deliberately NOT a
    fallback: it states an OBJECTIVE (« Faire reconnaître que X, afin de
    Y »), and an objective checked as a thesis either verifies nothing or
    verifies too much. Returns ``(thesis, reason)``; ``reason`` names the
    absence when there is no thesis, so the caller records it instead of
    presenting an objective as one.
    """
    if state is None:
        return "", "no state object — no thesis to compare"
    thesis = _thesis_part(state)
    if thesis:
        return thesis, ""
    return "", (
        "the first reading named no thesis — the strategist's objective is "
        "not a thesis and is not checked as one"
    )


def retrieve_priority_spans(
    document_text: str,
    query: str,
    route: EmbeddingRoute,
    top_k: int = DEFAULT_TOP_K,
) -> Dict[str, Any]:
    """Rank the document's chunks against the run's question.

    Returns the ``(start, end)`` spans of the best chunks, their scores, and
    the population they were chosen from — what the caller needs to record
    honestly, and nothing that carries the document's text.
    """
    chunks = chunk_spans(document_text)
    if not chunks:
        return {
            "spans": [],
            "scores": [],
            "chunks": 0,
            "ranked": 0,
            "reason": "the document yielded no chunk",
        }
    vectors = embed_texts([c.text for c in chunks] + [query], route)
    query_vector = vectors[-1]
    scored = sorted(
        (
            (_cosine(vector, query_vector), index)
            for index, vector in enumerate(vectors[:-1])
        ),
        key=lambda pair: (-pair[0], pair[1]),
    )
    top = scored[: max(0, top_k)]
    return {
        "spans": [[chunks[i].start, chunks[i].end] for _, i in top],
        "scores": [round(score, 4) for score, _ in top],
        "chunks": len(chunks),
        "ranked": len(scored),
        "reason": "",
    }
