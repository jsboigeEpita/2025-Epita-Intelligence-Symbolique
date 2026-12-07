"""#3900 — the corpus reader's precision stage, end to end through the REAL phase.

The unit witnesses of ``corpus_match_verifier`` live next door. What is driven
here is the phase itself: ``_invoke_semantic_index`` on a fake embedder, a
fake loader and a stub model route, then the state writer and Act I. The
planted corpus is invented (no key, no network, no real corpus) and its two
candidates are the measured ones: doc R at 0.6996, doc Q's second sentence at
0.5812 — exactly what the free measure on ai-01 counted (2 candidates).

What each witness pins:

- a ``same_topic`` answer for every candidate → Act I renders NO echo, and the
  candidates keep their offsets in the state;
- a ``same_claim`` for the passage naming « collectif d'usagers » and nothing
  else → exactly that ref renders, once;
- a verifier that raises → ``refused`` with the exception's CLASS, and the
  phase still says ``ran``;
- a reason that copies twelve consecutive words of the passage → refused
  (``reason_copied``) and that text never enters the state;
- no model route → every candidate ``no_route``, and the corpus is decrypted
  ONCE (the KB build) — the stage reads no passage it will not use;
- the prompt carries the exact slice the reader ranked;
- one KB serves the cycle while the stage re-reads the corpus per document
  that has a candidate;
- the call's own finish reason ``length`` → ``cut`` even when the JSON looks
  complete;
- a corpus that cannot be re-read → ``unread`` with a named reason;
- no candidate above the bar → the route is never resolved at all;
- item 128b — a state carrying both an objective and a thesis ⇒ the VERIFIER
  receives the thesis and the QUERY keeps its form; an objective alone ⇒
  ``skipped: no_thesis``, no decrypt, no call; a dissenting draw ⇒ verdict
  ``same_topic``, absence ``unstable``, every draw in the state, Act I silent.
"""

from __future__ import annotations

import json
import re
import zlib
from typing import Any, Dict, List, Optional

import pytest

import argumentation_analysis.orchestration.invoke_callables as ic
from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.evaluation.opaque_id import opaque_id
from argumentation_analysis.orchestration.state_writers import (
    _write_semantic_index_to_state,
)
from argumentation_analysis.reporting.restitution.act1_framing_plugin import (
    _format_corpus_echo_block,
    build_act1_evidence,
    build_act1_prompt,
)
from argumentation_analysis.services import semantic_retrieval as sr

_DIM = 96

_RECORDED_METADATA = {
    "discourse_type": "political",
    "era": "unknown",
    "regime_type": "unknown",
    "year_bucket": "unknown",
}

#: Act I's echo sentence and section, as the template writes them.
_SENTENCE = "La même thèse figure déjà dans un autre document du corpus"
_SECTION = "ÉCHO DU CORPUS"

# --- invented texts (the measured pair of candidates) ---------------------

CLAIM = (
    "les transports en commun gratuits se financeraient par l'économie "
    "faite sur l'entretien des routes"
)
DOC_Q_TEXT = (
    "Faut-il des transports en commun gratuits ? L'opposition répond non : la "
    "gratuité coûterait des dizaines de millions par an, et l'entretien des "
    "routes n'en serait pas payé pour autant. Elle a demandé une étude chiffrée "
    "avant tout arbitrage budgétaire, et le maire a promis un débat en séance "
    "publique."
)
DOC_R_TEXT = (
    "Un collectif d'usagers soutient que les transports en commun gratuits se "
    "financeraient par l'économie faite sur l'entretien des routes ; il demande "
    "un amendement au budget et le vote d'une délibération avant la fin de la "
    "session, afin que l'expérimentation démarre dès l'exercice suivant."
)
DOC_S_TEXT = (
    "La cantine scolaire servira un repas bio chaque jeudi à partir de la "
    "rentrée. Les élus ont aussi voté la rénovation du gymnase et l'achat de "
    "nouveaux manuels pour l'école du centre, deux dépenses inscrites au budget "
    "complémentaire."
)

#: Words that live only in the candidate passages — a state carrying one of
#: them would carry corpus text.
R_ONLY = ("collectif", "amendement", "délibération", "expérimentation")
Q_ONLY = ("chiffrée", "opposition")

#: A claim about something the planted corpus never mentions.
OFF_TOPIC_CLAIM = "quatuor à cordes, répétition, partition et solfège"


def _vector(text: str) -> List[float]:
    vec = [0.0] * _DIM
    for word in re.findall(r"[0-9a-zà-ÿ]+", text.lower()):
        vec[zlib.crc32(word.encode("utf-8")) % _DIM] += 1.0
    return vec


def _json(verdict: str, reason: str = "") -> str:
    return json.dumps({"reason": reason, "verdict": verdict})


def _definitions() -> List[Dict[str, Any]]:
    return [
        {"source_name": "planted_q", "full_text": DOC_Q_TEXT},
        {"source_name": "planted_r", "full_text": DOC_R_TEXT},
        {"source_name": "planted_s", "full_text": DOC_S_TEXT},
    ]


def _state_for(text: str, claim: str = CLAIM) -> UnifiedAnalysisState:
    state = UnifiedAnalysisState(initial_text=text)
    state.set_source_metadata(dict(_RECORDED_METADATA))
    state.defining_moves = {
        "moves": [{"kind": "thesis", "quote": claim, "reading": "", "offset": 0}]
    }
    return state


def _phase_context(state: UnifiedAnalysisState, source: str) -> Dict[str, Any]:
    return {
        "_state_object": state,
        "analysed_document_id": opaque_id(source),
    }


class Stage:
    """The fixture's control surface: what the stub route answers, and what
    the phase did with it."""

    def __init__(self) -> None:
        self.answer: Optional[Any] = None
        self.finish_reason: Optional[str] = None
        self.prompts: List[str] = []
        self.resolutions = 0
        self.sites: List[str] = []
        self.embed_calls: List[List[str]] = []
        self.loader_calls: List[str] = []
        #: ``{call_number: exception}`` — the loader raises on that call.
        self.loader_errors: Dict[int, Exception] = {}


@pytest.fixture(autouse=True)
def _fresh_module_holders():
    for name in ("_CORPUS_KB_HOLDER", "_CORPUS_KB_FAILED"):
        getattr(ic, name).clear()
    yield
    for name in ("_CORPUS_KB_HOLDER", "_CORPUS_KB_FAILED"):
        getattr(ic, name).clear()


@pytest.fixture
def stage_phase(monkeypatch):
    """The phase on a fake embedder, a fake loader and a stub model route.

    ``_build_persona_callable`` is the ONE seam the stage takes its route
    from: with no ``stage.answer`` set it resolves no route, exactly as a seat
    without a chat key does, and no seat key is ever reached.
    """
    monkeypatch.setenv(sr.EMBEDDING_KEY_ENV, "k")
    monkeypatch.setenv(sr.EMBEDDING_URL_ENV, "http://test/v1")
    monkeypatch.setenv(sr.EMBEDDING_MODEL_ENV, "fake-embed")
    monkeypatch.setenv("TEXT_CONFIG_PASSPHRASE", "test-passphrase")
    monkeypatch.setenv("OPAQUE_ID_SALT", "test-salt")
    stage = Stage()

    def _post(route: Any, texts: Any) -> List[List[float]]:
        stage.embed_calls.append([str(text) for text in texts])
        return [_vector(str(text)) for text in texts]

    monkeypatch.setattr(sr, "_post_embeddings", _post)

    def _load(config_file: Any, b64_derived_key: Any, **kwargs: Any) -> Any:
        stage.loader_calls.append(str(config_file))
        error = stage.loader_errors.get(len(stage.loader_calls))
        if error is not None:
            raise error
        return _definitions()

    monkeypatch.setattr(
        "argumentation_analysis.core.io_manager.load_extract_definitions", _load
    )

    def _build(site: str, max_completion_tokens: Any = None) -> Any:
        stage.resolutions += 1
        stage.sites.append(site)
        if stage.answer is None:
            return None, "no LLM route resolved"

        async def _call(prompt: str) -> str:
            stage.prompts.append(prompt)
            _call.last_finish_reason = stage.finish_reason  # type: ignore[attr-defined]
            if callable(stage.answer):
                return stage.answer(prompt)
            return stage.answer

        return _call, "declared"

    monkeypatch.setattr(ic, "_build_persona_callable", _build)
    yield stage


async def _run(stage: Stage, text: str, source: str, claim: str = CLAIM) -> Any:
    """One document through the real phase, its output written to the state."""
    state = _state_for(text, claim)
    result = await ic._invoke_semantic_index(text, _phase_context(state, source))
    _write_semantic_index_to_state(result, state, {})
    return result, state


def _passage_block(prompt: str) -> str:
    return prompt.split("<<<PASSAGE\n", 1)[1].split("\nPASSAGE>>>", 1)[0]


SAME_TOPIC_REASON = "Le passage parle de la gratuité mais conclut autrement."
SAME_CLAIM_REASON = "Le collectif d'usagers défend la même thèse."


def _by_phrase(prompt: str) -> str:
    """The stub verifier: doc R's passage makes the claim, doc Q's does not."""
    if "collectif d'usagers" in prompt:
        return _json("same_claim", SAME_CLAIM_REASON)
    return _json("same_topic", SAME_TOPIC_REASON)


# ---------------------------------------------------------------------------
# The measured candidates — the precondition the others rest on.
# ---------------------------------------------------------------------------


async def test_the_planted_corpus_yields_the_two_measured_candidates(
    stage_phase: Stage,
) -> None:
    stage_phase.answer = _json("same_topic", SAME_TOPIC_REASON)
    result, _ = await _run(stage_phase, DOC_S_TEXT, "planted_s")
    measured = [
        (m["doc"], m["start"], m["end"], round(float(m["score"]), 4))
        for m in result["corpus_matches"]
    ]
    assert measured == [
        (opaque_id("planted_r"), 0, len(DOC_R_TEXT), 0.6996),
        (opaque_id("planted_q"), 44, 184, 0.5812),
    ], measured
    assert stage_phase.sites == ["corpus_match_verifier"]


# ---------------------------------------------------------------------------
# What reaches Act I.
# ---------------------------------------------------------------------------


async def test_a_topic_neighbour_never_reaches_act_one(stage_phase: Stage) -> None:
    stage_phase.answer = _json("same_topic", SAME_TOPIC_REASON)
    result, state = await _run(stage_phase, DOC_S_TEXT, "planted_s")
    assert result["corpus_status"] == "ran", result
    matches = result["corpus_matches"]
    assert len(matches) == 2
    assert [m["verdict"] for m in matches] == ["same_topic", "same_topic"]
    assert not any(m["verified"] for m in matches)
    refs = state.semantic_index_refs
    assert len(refs) == 2, "the candidates must keep their offsets"
    assert not any(ref["verified"] for ref in refs)
    assert _format_corpus_echo_block(refs) == ""
    prompt = build_act1_prompt(build_act1_evidence(state))
    assert _SECTION not in prompt
    assert _SENTENCE not in prompt


async def test_the_one_same_claim_renders_exactly_that_ref(
    stage_phase: Stage,
) -> None:
    stage_phase.answer = _by_phrase
    result, state = await _run(stage_phase, DOC_S_TEXT, "planted_s")
    verdicts = {m["doc"]: m["verdict"] for m in result["corpus_matches"]}
    assert verdicts == {
        opaque_id("planted_r"): "same_claim",
        opaque_id("planted_q"): "same_topic",
    }
    verified = [ref for ref in state.semantic_index_refs if ref["verified"]]
    assert len(verified) == 1, verified
    assert verified[0]["document_id"] == opaque_id("planted_r")
    assert (verified[0]["start"], verified[0]["end"]) == (0, len(DOC_R_TEXT))
    block = _format_corpus_echo_block(state.semantic_index_refs)
    assert block.count(_SENTENCE) == 1
    assert opaque_id("planted_r") in block
    assert opaque_id("planted_q") not in block
    prompt = build_act1_prompt(build_act1_evidence(state))
    assert _SECTION in prompt and _SENTENCE in prompt


# ---------------------------------------------------------------------------
# Item 128b — the verifier receives the THESIS, and unanimity is required.
# ---------------------------------------------------------------------------

#: The strategist's objective: a legitimate query input, never a thesis.
OBJECTIVE = "faire reconnaître que la gratuité est un droit, afin de gagner l'élection"

#: An invented mechanism move — enough for the phase's own query, not a thesis.
MECHANISM = "la gratuité financerait l'entretien des routes par l'économie de carburant"


def _state_with_objective(text: str, thesis: Optional[str]) -> UnifiedAnalysisState:
    """A state carrying BOTH an objective and — optionally — a thesis.

    Without a thesis the reading still names a MECHANISM: the phase's own
    query needs one (``_semantic_query_from_state``), and a mechanism-only
    state is exactly the reachable case for ``skipped: no_thesis``.
    """
    state = UnifiedAnalysisState(initial_text=text)
    state.set_source_metadata(dict(_RECORDED_METADATA))
    state.strategic_read = {"players": [{"name": "le maire", "interests": OBJECTIVE}]}
    if thesis is not None:
        move = {"kind": "thesis", "quote": thesis, "reading": "", "offset": 0}
    else:
        move = {"kind": "mechanism", "quote": MECHANISM, "reading": "", "offset": 0}
    state.defining_moves = {"moves": [move]}
    return state


async def test_the_verifier_receives_the_thesis_never_the_objective(
    stage_phase: Stage,
) -> None:
    """Form (b): the QUERY keeps its form (it ranks against the objective)
    and the VERIFIER receives the first reading's thesis — the objective
    never reaches a « same thesis » check (#1019)."""
    stage_phase.answer = _json("same_topic", SAME_TOPIC_REASON)
    state = _state_with_objective(DOC_S_TEXT, CLAIM)
    result = await ic._invoke_semantic_index(
        DOC_S_TEXT, _phase_context(state, "planted_s")
    )
    assert result["corpus_status"] == "ran", result
    assert stage_phase.prompts, "the verifier was never asked"
    for prompt in stage_phase.prompts:
        assert CLAIM in prompt
        assert OBJECTIVE not in prompt
    queried = [text for texts in stage_phase.embed_calls for text in texts]
    assert any(
        OBJECTIVE in text for text in queried
    ), "form (b) keeps the query's input unchanged"


async def test_no_thesis_is_named_and_decrypts_nothing(stage_phase: Stage) -> None:
    """A mechanism-only state with an objective: the phase has its own query,
    the corpus reader has no thesis to check against — it says so, ranks
    nothing it could never verify, and pays no decrypt."""
    stage_phase.answer = _json("same_claim", SAME_CLAIM_REASON)
    state = _state_with_objective(DOC_S_TEXT, None)
    result = await ic._invoke_semantic_index(
        DOC_S_TEXT, _phase_context(state, "planted_s")
    )
    assert result["corpus_status"] == "skipped: no_thesis", result
    assert "objective" in result["corpus_reason"]
    assert "corpus_matches" not in result
    assert stage_phase.loader_calls == []
    assert stage_phase.resolutions == 0
    assert stage_phase.prompts == []
    assert state.semantic_index_refs == []


async def test_a_dissenting_draw_keeps_the_reader_silent_and_names_unstable(
    stage_phase: Stage,
) -> None:
    """same_claim, same_topic, same_claim for doc R's passage — the measured
    dispersion. The verdict written is same_topic, the absence ``unstable``,
    every draw stays in the state, and Act I says nothing."""
    counts: Dict[str, int] = {"r": 0}

    def _answer(prompt: str) -> str:
        if "collectif d'usagers" in prompt:
            counts["r"] += 1
            verdict = "same_claim" if counts["r"] in (1, 3) else "same_topic"
            return _json(
                verdict,
                SAME_CLAIM_REASON if verdict == "same_claim" else SAME_TOPIC_REASON,
            )
        return _json("same_topic", SAME_TOPIC_REASON)

    stage_phase.answer = _answer
    result, state = await _run(stage_phase, DOC_S_TEXT, "planted_s")
    by_doc = {m["doc"]: m for m in result["corpus_matches"]}
    unstable = by_doc[opaque_id("planted_r")]
    assert unstable["verdict"] == "same_topic"
    assert unstable["absence"] == "unstable"
    assert unstable["verified"] is False
    assert unstable["draws"] == ["same_claim", "same_topic", "same_claim"]
    refs = {ref["document_id"]: ref for ref in state.semantic_index_refs}
    assert refs[opaque_id("planted_r")]["absence"] == "unstable"
    assert refs[opaque_id("planted_r")]["draws"] == [
        "same_claim",
        "same_topic",
        "same_claim",
    ]
    assert _format_corpus_echo_block(state.semantic_index_refs) == ""


# ---------------------------------------------------------------------------
# A verifier that cannot answer.
# ---------------------------------------------------------------------------


async def test_a_verifier_that_raises_is_a_named_refusal_and_the_phase_runs(
    stage_phase: Stage,
) -> None:
    def _raise(prompt: str) -> str:
        raise RuntimeError("boom, et un message qui ne doit pas entrer")

    stage_phase.answer = _raise
    result, state = await _run(stage_phase, DOC_S_TEXT, "planted_s")
    assert result["corpus_status"] == "ran", result
    matches = result["corpus_matches"]
    assert [m["verdict"] for m in matches] == ["refused", "refused"]
    assert {m["reason"] for m in matches} == {"the check could not run: RuntimeError"}
    blob = json.dumps(matches, ensure_ascii=False)
    assert "boom" not in blob and "message" not in blob
    assert not any(ref["verified"] for ref in state.semantic_index_refs)
    assert _format_corpus_echo_block(state.semantic_index_refs) == ""


async def test_a_reason_that_copies_the_passage_never_enters_the_state(
    stage_phase: Stage,
) -> None:
    """Twelve consecutive words of doc R's passage: refused, and the run's own
    text is not what the state keeps."""
    copied = "il demande un amendement au budget et le vote d'une délibération"

    def _answer(prompt: str) -> str:
        if "collectif d'usagers" in prompt:
            return _json("same_claim", copied)
        return _json("same_topic", SAME_TOPIC_REASON)

    stage_phase.answer = _answer
    result, state = await _run(stage_phase, DOC_S_TEXT, "planted_s")
    by_doc = {m["doc"]: m for m in result["corpus_matches"]}
    refused = by_doc[opaque_id("planted_r")]
    assert refused["verdict"] == "reason_copied"
    assert refused["verified"] is False
    assert "the passage" in refused["reason"]
    assert copied not in json.dumps(result["corpus_matches"], ensure_ascii=False)
    snapshot = json.dumps(state.get_state_snapshot(summarize=False), ensure_ascii=False)
    for word in R_ONLY:
        assert word not in snapshot, f"{word!r} entered the state: {snapshot}"
    for word in Q_ONLY:
        assert word not in snapshot, f"{word!r} entered the state: {snapshot}"
    assert _format_corpus_echo_block(state.semantic_index_refs) == ""


async def test_a_cut_answer_is_cut_even_when_the_json_looks_complete(
    stage_phase: Stage,
) -> None:
    stage_phase.answer = _by_phrase
    stage_phase.finish_reason = "length"
    result, state = await _run(stage_phase, DOC_S_TEXT, "planted_s")
    matches = result["corpus_matches"]
    assert [m["verdict"] for m in matches] == ["cut", "cut"]
    assert {m["reason"] for m in matches} == {"the answer stopped at the token cap"}
    assert not any(ref["verified"] for ref in state.semantic_index_refs)


# ---------------------------------------------------------------------------
# The corpus is read once for the KB, and once per asking document.
# ---------------------------------------------------------------------------


async def test_no_route_names_every_candidate_and_decrypts_nothing(
    stage_phase: Stage,
) -> None:
    """No route: the KB build is the only decrypt (loader call #1). A stage
    that would answer nothing pays no second one."""
    result, state = await _run(stage_phase, DOC_S_TEXT, "planted_s")
    matches = result["corpus_matches"]
    assert len(matches) == 2
    assert [m["verdict"] for m in matches] == ["no_route", "no_route"]
    assert {m["reason"] for m in matches} == {"no LLM route resolved"}
    assert stage_phase.resolutions == 1
    assert stage_phase.prompts == []
    assert len(stage_phase.loader_calls) == 1
    assert not any(ref["verified"] for ref in state.semantic_index_refs)


async def test_one_kb_serves_the_cycle_and_the_stage_reads_per_document(
    stage_phase: Stage,
) -> None:
    """doc Q then doc R through the real phase: one KB, one build decrypt, and
    one more decrypt per document that has a candidate. The corpus's own
    chunks are embedded once (doc S is never an analysed text here)."""
    stage_phase.answer = _json("same_topic", SAME_TOPIC_REASON)
    first, _ = await _run(stage_phase, DOC_Q_TEXT, "planted_q")
    second, _ = await _run(stage_phase, DOC_R_TEXT, "planted_r")
    assert {m["doc"] for m in first["corpus_matches"]} == {opaque_id("planted_r")}
    assert {m["doc"] for m in second["corpus_matches"]} == {opaque_id("planted_q")}
    assert len(ic._CORPUS_KB_HOLDER) == 1, "the cycle built more than one KB"
    assert len(stage_phase.loader_calls) == 3, stage_phase.loader_calls
    corpus_embeds = [
        texts for texts in stage_phase.embed_calls if any("cantine" in t for t in texts)
    ]
    assert len(corpus_embeds) == 1, "doc S's chunks were embedded more than once"


# ---------------------------------------------------------------------------
# The passage the verifier reads is the span the reader ranked.
# ---------------------------------------------------------------------------


async def test_the_prompt_carries_the_exact_slice_the_reader_ranked(
    stage_phase: Stage,
) -> None:
    stage_phase.answer = _json("same_topic", SAME_TOPIC_REASON)
    await _run(stage_phase, DOC_S_TEXT, "planted_s")
    blocks = [_passage_block(prompt) for prompt in stage_phase.prompts]
    assert blocks == [
        DOC_R_TEXT.strip()[0 : len(DOC_R_TEXT)],
        DOC_R_TEXT.strip()[0 : len(DOC_R_TEXT)],
        DOC_R_TEXT.strip()[0 : len(DOC_R_TEXT)],
        DOC_Q_TEXT.strip()[44:184],
        DOC_Q_TEXT.strip()[44:184],
        DOC_Q_TEXT.strip()[44:184],
    ], "three draws per candidate, in the order ranked"
    assert CLAIM in stage_phase.prompts[0]


async def test_a_corpus_that_cannot_be_reread_is_unread(stage_phase: Stage) -> None:
    """The KB build reads the corpus once (call #1) and succeeds; the stage's
    own read raises — every candidate is ``unread`` with a named reason, and
    the exception's message stays out."""
    stage_phase.answer = _json("same_topic", SAME_TOPIC_REASON)
    stage_phase.loader_errors = {2: OSError("un chemin qui ne doit pas entrer")}
    result, state = await _run(stage_phase, DOC_S_TEXT, "planted_s")
    assert result["corpus_status"] == "ran", result
    matches = result["corpus_matches"]
    assert [m["verdict"] for m in matches] == ["unread", "unread"]
    assert {m["reason"] for m in matches} == {
        "the corpus could not be read for the check: OSError"
    }
    blob = json.dumps(matches, ensure_ascii=False)
    assert "chemin" not in blob
    assert stage_phase.prompts == []
    assert not any(ref["verified"] for ref in state.semantic_index_refs)


async def test_no_candidate_above_the_bar_never_resolves_a_route(
    stage_phase: Stage,
) -> None:
    result, state = await _run(
        stage_phase, DOC_S_TEXT, "planted_s", claim=OFF_TOPIC_CLAIM
    )
    assert result["corpus_status"] == "ran", result
    assert result["corpus_matches"] == []
    assert stage_phase.resolutions == 0
    assert stage_phase.prompts == []
    assert len(stage_phase.loader_calls) == 1
    assert state.semantic_index_refs == []


def test_the_planted_texts_are_long_enough_for_the_phase() -> None:
    """Precondition: the phase skips a document under 200 characters, so a
    shorter planted text would make every witness above pass vacuously."""
    for text in (DOC_Q_TEXT, DOC_R_TEXT, DOC_S_TEXT):
        assert len(text.strip()) >= 200, len(text.strip())
