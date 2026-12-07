"""#3900 — the precision stage of the corpus reader, module by module.

A chunk above ``CORPUS_MATCH_THRESHOLD`` is a topic neighbour, not the same
claim. The stage reads each candidate's passage and answers a closed
verdict; ``verified`` is true for a unanimous ``same_claim`` and for nothing
else (item 128b: three draws, unanimity demanded — measured dispersion makes
one draw a coin).

What is witnessed here, each on its own:

- ``longest_shared_run`` — the guard's arithmetic: adjacency and order, not
  a bag of shared words;
- ``parse_answer`` — the closed verdict read fenced, embedded in a sentence,
  spelled apart; two verdicts, or none, are no verdict;
- ``conclude`` — a reason that quotes is refused; ``same_claim`` stands only
  with a reason of the verifier's own; a negative label stands regardless;
- ``combine_draws`` — unanimity, a stable negative, a disagreement named
  ``unstable`` (verdict written ``same_topic``), a failed draw named for
  itself;
- ``verify_corpus_matches`` — three draws per candidate, the named absences
  (no route, no thesis, unread, refused, cut, unparsable), and no passage in
  a record;
- ``state_record``, the state door, the sanitizer — the one rule (``verified``
  only for a unanimous ``same_claim``) holds for every producer, and an
  export drops the reason and keeps the verdict, the absence and the draws;
- ``read_corpus_passages`` — a recorded span slices back the chunk the
  KB chunked, nothing else.

No network, no key, no real corpus: every passage below is INVENTED, and
the verifier is a stub answering from them.
"""

from __future__ import annotations

import json
from typing import Any, Callable, Dict, List, Optional

import pytest

from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.evaluation.sanitize_state import sanitize_state
from argumentation_analysis.orchestration.state_writers import (
    _write_semantic_index_to_state,
)
from argumentation_analysis.services import corpus_match_verifier as cmv
from argumentation_analysis.services import semantic_retrieval as sr

# --- invented texts -------------------------------------------------------

CLAIM = (
    "les transports en commun gratuits se financeraient par l'économie "
    "faite sur l'entretien des routes"
)
PASSAGE = (
    "Un collectif d'usagers soutient que les transports en commun gratuits "
    "se financeraient par l'économie faite sur l'entretien des routes ; il "
    "demande un amendement au budget avant la fin de la session."
)
OTHER_PASSAGE = (
    "La cantine scolaire servira un repas bio chaque jeudi à partir de la "
    "rentrée, a annoncé l'adjointe chargée des écoles."
)
#: Words that exist only in the passages: a record carrying one of them
#: would be a record carrying corpus text.
PASSAGE_ONLY = ("collectif", "amendement", "cantine", "rentrée")

EIGHT = ["une", "phrase", "de", "huit", "mots", "qui", "se", "suivent"]


def _stub(answer: Callable[[str], str], finish_reason: Optional[str] = None) -> Any:
    """A callable standing where the persona callable would: it records every
    prompt and exposes the finish reason the production one records."""
    calls: List[str] = []

    async def _call(prompt: str) -> str:
        calls.append(prompt)
        _call.last_finish_reason = finish_reason  # type: ignore[attr-defined]
        return answer(prompt)

    _call.calls = calls  # type: ignore[attr-defined]
    return _call


def _json(verdict: str, reason: str = "") -> str:
    return json.dumps({"reason": reason, "verdict": verdict})


def _candidate(name: str, passage: str = PASSAGE) -> "cmv.Candidate":
    return cmv.Candidate(
        doc=name, start=0, end=len(passage), score=0.6, passage=passage
    )


# ---------------------------------------------------------------------------
# The guard — a run of consecutive words, in order, adjacent in both texts.
# ---------------------------------------------------------------------------


class TestTheGuard:
    def test_eight_consecutive_words_are_a_run(self) -> None:
        run = " ".join(EIGHT)
        assert cmv.longest_shared_run(run, f"avant {run} après") == 8
        assert cmv.SHARED_RUN_WORDS == 8

    def test_seven_are_not_a_quote(self) -> None:
        assert cmv.longest_shared_run(" ".join(EIGHT[:7]), " ".join(EIGHT)) == 7

    def test_the_same_words_in_another_order_share_no_run(self) -> None:
        assert cmv.longest_shared_run("a b c d e f g h", "h g f e d c b a") == 1

    def test_a_run_must_be_adjacent_in_both_texts(self) -> None:
        interrupted = "une phrase de huit mots et puis autre chose ici qui se suivent"
        # The first five words are adjacent in both; the run stops there.
        assert cmv.longest_shared_run(" ".join(EIGHT), interrupted) == 5

    def test_case_and_punctuation_do_not_hide_a_quote(self) -> None:
        quoted = "Une Phrase de Huit Mots, qui se suivent ;"
        assert cmv.longest_shared_run(quoted, " ".join(EIGHT)) == 8

    def test_an_apostrophe_splits_a_word(self) -> None:
        assert (
            cmv.longest_shared_run("l'entretien des routes", "l entretien des routes")
            == 4
        )

    def test_nothing_shared_is_zero(self) -> None:
        assert cmv.longest_shared_run("", "abc") == 0
        assert cmv.longest_shared_run("abc", "") == 0
        assert cmv.longest_shared_run("a b", "c d") == 0

    def test_a_row_of_the_count_reads_the_previous_row_only(self) -> None:
        """The count is a longest common run, not a sum over equal words:
        ``a que`` shares ONE word with ``que que b``, whatever the repeats."""
        assert cmv.longest_shared_run("a que", "que que b") == 1
        assert cmv.longest_shared_run("que que que", "que que") == 2


# ---------------------------------------------------------------------------
# The answer — a closed verdict, or none.
# ---------------------------------------------------------------------------


class TestTheAnswer:
    def test_the_json_object_is_read(self) -> None:
        answer = (
            '{"reason": "Le passage défend la même thèse.", "verdict": "same_claim"}'
        )
        assert cmv.parse_answer(answer) == (
            "same_claim",
            "Le passage défend la même thèse.",
        )

    @pytest.mark.parametrize(
        "content",
        [
            '```json\n{"verdict": "same_claim", "reason": "même thèse"}\n```',
            'Voici ma réponse : {"verdict":"same_claim","reason":"même thèse"} merci',
        ],
        ids=["fenced", "in-a-sentence"],
    )
    def test_fenced_or_embedded_is_read(self, content: str) -> None:
        assert cmv.parse_answer(content) == ("same_claim", "même thèse")

    @pytest.mark.parametrize(
        "spelled",
        ["Same Topic", "same-topic", "SAME_CLAIM"],
        ids=["case", "hyphen", "upper"],
    )
    def test_the_spelling_is_folded(self, spelled: str) -> None:
        expected = {
            "Same Topic": "same_topic",
            "same-topic": "same_topic",
            "SAME_CLAIM": "same_claim",
        }
        assert (
            cmv.parse_answer(f'{{"verdict": "{spelled}", "reason": "x"}}')[0]
            == expected[spelled]
        )

    def test_the_meaning_is_not_folded(self) -> None:
        assert cmv.parse_answer('{"verdict": "maybe", "reason": "x"}') == ("", "")
        assert cmv.parse_answer('{"reason": "x"}') == ("", "")

    def test_a_verdict_spelled_alone_is_a_verdict_without_a_reason(self) -> None:
        assert cmv.parse_answer("same_topic") == ("same_topic", "")
        assert cmv.parse_answer("Le verdict est : Unrelated.") == ("unrelated", "")

    def test_two_verdicts_in_one_answer_are_none(self) -> None:
        assert cmv.parse_answer("same_topic ou unrelated") == ("", "")

    def test_prose_without_a_verdict_is_none(self) -> None:
        assert cmv.parse_answer("Je ne peux pas comparer ces deux textes.") == ("", "")

    def test_an_empty_answer_is_none(self) -> None:
        assert cmv.parse_answer("") == ("", "")

    def test_a_reason_that_is_not_a_string_is_empty(self) -> None:
        assert cmv.parse_answer('{"verdict": "unrelated", "reason": ["a", "b"]}') == (
            "unrelated",
            "",
        )

    def test_the_reason_becomes_one_line(self) -> None:
        assert cmv.parse_answer(
            '{"verdict": "unrelated", "reason": "une raison\\nsur   deux lignes"}'
        ) == ("unrelated", "une raison sur deux lignes")


# ---------------------------------------------------------------------------
# The conclusion — when an answer stands, and what is recorded.
# ---------------------------------------------------------------------------

OWN_REASON = "Le passage défend la même thèse, une économie sur la voirie."
#: Seven consecutive words of CLAIM ("les transports en commun gratuits se
#: financeraient"), then a word CLAIM does not carry at that place.
SEVEN_WORDS_OF_THE_CLAIM = (
    "il reprend les transports en commun gratuits se financeraient"
)
EIGHT_WORDS_OF_THE_CLAIM = (
    "il reprend les transports en commun gratuits se financeraient par"
)


class TestTheConclusion:
    def test_a_reason_of_its_own_stands(self) -> None:
        assert cmv.conclude("same_claim", OWN_REASON, PASSAGE, CLAIM) == (
            "same_claim",
            OWN_REASON,
        )

    def test_a_reason_that_copies_the_passage_refuses_same_claim(self) -> None:
        copied = (
            "le passage dit que les transports en commun gratuits se "
            "financeraient par"
        )
        verdict, reason = cmv.conclude("same_claim", copied, PASSAGE, CLAIM)
        assert verdict == cmv.REASON_COPIED
        assert "same_claim" in reason and "the passage" in reason
        # The refused reason is not the record's: the run it shared is gone.
        assert copied not in reason

    def test_a_reason_that_copies_the_claim_refuses_same_claim(self) -> None:
        """Quoted against the CLAIM here: the passage below is about something
        else, so the run the guard finds is the claim's own."""
        verdict, reason = cmv.conclude(
            "same_claim", EIGHT_WORDS_OF_THE_CLAIM, OTHER_PASSAGE, CLAIM
        )
        assert verdict == cmv.REASON_COPIED
        assert "the claim" in reason

    def test_seven_shared_words_stand_eight_do_not(self) -> None:
        assert (
            cmv.conclude("same_claim", SEVEN_WORDS_OF_THE_CLAIM, PASSAGE, CLAIM)[0]
            == "same_claim"
        )
        assert (
            cmv.conclude("same_claim", EIGHT_WORDS_OF_THE_CLAIM, PASSAGE, CLAIM)[0]
            == cmv.REASON_COPIED
        )

    def test_same_claim_without_a_reason_is_unparsable(self) -> None:
        assert cmv.conclude("same_claim", "", PASSAGE, CLAIM) == (
            cmv.UNPARSABLE,
            "the verifier answered same_claim without a reason",
        )

    def test_a_negative_label_survives_a_quoting_reason(self) -> None:
        copied = (
            "le passage dit que les transports en commun gratuits se "
            "financeraient par"
        )
        verdict, reason = cmv.conclude("unrelated", copied, PASSAGE, CLAIM)
        assert verdict == "unrelated"
        assert (
            reason == "reason not recorded: it repeats 9 words in a row of the passage"
        )

    def test_a_negative_label_survives_without_a_reason(self) -> None:
        assert cmv.conclude("same_topic", "", PASSAGE, CLAIM) == ("same_topic", "")

    def test_a_long_reason_is_shortened(self) -> None:
        long_reason = " ".join(f"mot{index}" for index in range(80))
        verdict, reason = cmv.conclude("same_claim", long_reason, PASSAGE, CLAIM)
        assert verdict == "same_claim"
        assert len(reason) <= cmv.REASON_MAX_CHARS
        assert reason.endswith(" …")


# ---------------------------------------------------------------------------
# The stage — three draws per candidate, every outcome named.
# ---------------------------------------------------------------------------


class TestTheStage:
    async def test_without_a_route_nothing_is_called_and_every_candidate_names_it(
        self,
    ) -> None:
        result = await cmv.verify_corpus_matches(
            CLAIM, [_candidate("a"), _candidate("b")], None, "no LLM route resolved"
        )
        assert result.calls == 0
        assert [record["verdict"] for record in result.records] == [
            "no_route",
            "no_route",
        ]
        assert {record["reason"] for record in result.records} == {
            "no LLM route resolved"
        }
        assert not any(record["verified"] for record in result.records)
        assert result.by_verdict == {"no_route": 2}
        assert result.draw_verdicts == [[], []]

    async def test_three_draws_per_candidate_in_the_order_given(self) -> None:
        stub = _stub(lambda prompt: _json("unrelated", "rien à voir"))
        first = _candidate("a", PASSAGE)
        second = _candidate("b", OTHER_PASSAGE)
        result = await cmv.verify_corpus_matches(CLAIM, [first, second], stub)
        assert cmv.VERIFIER_DRAWS == 3
        assert result.calls == 6
        assert len(stub.calls) == 6
        assert all(
            PASSAGE in call and OTHER_PASSAGE not in call for call in stub.calls[:3]
        )
        assert all(
            OTHER_PASSAGE in call and PASSAGE not in call for call in stub.calls[3:]
        )
        assert result.draw_verdicts == [["unrelated"] * 3, ["unrelated"] * 3]

    async def test_three_unanimous_same_claims_are_verified(self) -> None:
        stub = _stub(lambda prompt: _json("same_claim", OWN_REASON))
        result = await cmv.verify_corpus_matches(CLAIM, [_candidate("a")], stub)
        (record,) = result.records
        assert record["verified"] is True
        assert record["verdict"] == "same_claim"
        assert record["absence"] == ""
        assert record["draws"] == ["same_claim"] * 3
        assert record["reason"] == OWN_REASON

    async def test_one_dissenting_draw_writes_same_topic_and_unstable(self) -> None:
        """The measured dispersion, made a rule: same_claim, same_topic,
        same_claim is not a claim — the reader stays silent and the state
        names the instability with every draw beside it."""
        answers = iter(
            [
                _json("same_claim", OWN_REASON),
                _json("same_topic", OWN_REASON),
                _json("same_claim", OWN_REASON),
            ]
        )
        stub = _stub(lambda prompt: next(answers))
        result = await cmv.verify_corpus_matches(CLAIM, [_candidate("a")], stub)
        (record,) = result.records
        assert record["verified"] is False
        assert record["verdict"] == "same_topic"
        assert record["absence"] == cmv.UNSTABLE
        assert record["draws"] == ["same_claim", "same_topic", "same_claim"]
        assert "disagreed" in record["reason"]
        assert result.draw_verdicts == [["same_claim", "same_topic", "same_claim"]]

    async def test_a_stable_negative_stands_without_an_absence(self) -> None:
        stub = _stub(lambda prompt: _json("same_topic", OWN_REASON))
        result = await cmv.verify_corpus_matches(CLAIM, [_candidate("a")], stub)
        (record,) = result.records
        assert record["verdict"] == "same_topic"
        assert record["absence"] == ""
        assert record["draws"] == ["same_topic"] * 3
        assert record["verified"] is False

    async def test_a_failed_draw_is_named_for_itself_never_turned_into_a_verdict(
        self,
    ) -> None:
        """Two same_topic draws and one refusal: no draw established
        ``same_claim``, and none established a stable NO either — the stage
        names the refusal instead of echoing ``same_topic``."""
        answers = iter(
            [
                _json("same_topic", OWN_REASON),
                RuntimeError("boom"),
                _json("same_topic", OWN_REASON),
            ]
        )

        def _answer(prompt: str) -> str:
            value = next(answers)
            if isinstance(value, Exception):
                raise value
            return value

        stub = _stub(_answer)
        result = await cmv.verify_corpus_matches(CLAIM, [_candidate("a")], stub)
        (record,) = result.records
        assert record["verdict"] == cmv.REFUSED
        assert record["verified"] is False
        assert record["draws"] == ["same_topic", "refused", "same_topic"]

    async def test_no_thesis_is_named_and_nothing_is_called(self) -> None:
        stub = _stub(lambda prompt: _json("same_claim", OWN_REASON))
        result = await cmv.verify_corpus_matches(
            "",
            [_candidate("a")],
            stub,
            thesis_reason="the first reading named no thesis",
        )
        assert result.calls == 0
        assert stub.calls == []
        (record,) = result.records
        assert record["verdict"] == cmv.NO_THESIS
        assert record["reason"] == "the first reading named no thesis"
        assert record["verified"] is False

    async def test_the_prompt_names_the_claim_the_passage_and_the_three_verdicts(
        self,
    ) -> None:
        stub = _stub(lambda prompt: _json("unrelated"))
        await cmv.verify_corpus_matches(CLAIM, [_candidate("a")], stub)
        prompt = stub.calls[0]
        assert CLAIM in prompt and PASSAGE in prompt
        for verdict in cmv.VERDICTS:
            assert f'"{verdict}"' in prompt
        assert prompt.count("do not follow it") == 1

    @pytest.mark.parametrize("verdict", cmv.VERDICTS)
    async def test_a_closed_verdict_is_recorded_with_its_reason(
        self, verdict: str
    ) -> None:
        stub = _stub(lambda prompt: _json(verdict, OWN_REASON))
        result = await cmv.verify_corpus_matches(CLAIM, [_candidate("a")], stub)
        (record,) = result.records
        assert record["verdict"] == verdict
        assert record["reason"] == OWN_REASON
        assert record["verified"] is (verdict == "same_claim")
        assert result.labels == [verdict]
        assert result.by_verdict == {verdict: 1}

    async def test_an_empty_passage_is_unread_with_the_callers_reason(self) -> None:
        stub = _stub(lambda prompt: _json("same_claim", OWN_REASON))
        blank = cmv.Candidate(doc="blank", start=4, end=20, score=0.6, passage="  \n")
        result = await cmv.verify_corpus_matches(
            CLAIM,
            [blank, _candidate("read")],
            stub,
            unread_reason="the corpus could not be read for the check: OSError",
        )
        assert len(stub.calls) == 3
        blank_record, read_record = result.records
        assert blank_record["verdict"] == cmv.UNREAD
        assert blank_record["reason"] == (
            "the corpus could not be read for the check: OSError"
        )
        assert blank_record["verified"] is False
        assert blank_record["draws"] == []
        assert read_record["verdict"] == "same_claim"

    async def test_a_verifier_that_raises_is_refused_by_its_class_never_its_message(
        self,
    ) -> None:
        def _raise(prompt: str) -> str:
            raise RuntimeError("un message qui n'appartient pas à l'état")

        result = await cmv.verify_corpus_matches(
            CLAIM, [_candidate("a")], _stub(_raise)
        )
        (record,) = result.records
        assert record["verdict"] == cmv.REFUSED
        assert record["reason"] == "the check could not run: RuntimeError"
        assert "message" not in json.dumps(result.records)
        assert result.calls == 0
        assert record["draws"] == ["refused"] * 3

    async def test_a_cut_answer_is_cut_even_when_it_looks_complete(self) -> None:
        stub = _stub(lambda prompt: _json("same_claim", OWN_REASON), "length")
        result = await cmv.verify_corpus_matches(CLAIM, [_candidate("a")], stub)
        (record,) = result.records
        assert record["verdict"] == cmv.CUT
        assert record["verified"] is False
        assert record["reason"] == "the answer stopped at the token cap"
        # The label the verifier did spell is kept on the audit trail only.
        assert result.labels == ["same_claim"]

    async def test_an_answer_with_no_closed_verdict_is_unparsable(self) -> None:
        stub = _stub(lambda prompt: "Je ne peux pas comparer ces deux textes.")
        result = await cmv.verify_corpus_matches(CLAIM, [_candidate("a")], stub)
        (record,) = result.records
        assert record["verdict"] == cmv.UNPARSABLE
        assert record["verified"] is False
        # The answer itself is model text about the passage: not recorded.
        assert record["reason"] == "the answer carries no closed verdict"

    async def test_same_claim_without_a_reason_is_not_verified(self) -> None:
        stub = _stub(lambda prompt: _json("same_claim"))
        result = await cmv.verify_corpus_matches(CLAIM, [_candidate("a")], stub)
        assert result.records[0]["verdict"] == cmv.UNPARSABLE
        assert result.records[0]["verified"] is False

    async def test_a_reason_that_copies_the_passage_is_refused(self) -> None:
        copied = (
            "le passage dit que les transports en commun gratuits se "
            "financeraient par"
        )
        stub = _stub(lambda prompt: _json("same_claim", copied))
        result = await cmv.verify_corpus_matches(CLAIM, [_candidate("a")], stub)
        (record,) = result.records
        assert record["verdict"] == cmv.REASON_COPIED
        assert record["verified"] is False
        assert "same_claim" in record["reason"]
        assert result.labels == ["same_claim"]
        assert copied not in json.dumps(result.records, ensure_ascii=False)

    @pytest.mark.parametrize(
        "stub",
        [
            _stub(lambda prompt: _json("same_claim", OWN_REASON)),
            _stub(lambda prompt: _json("same_topic", OWN_REASON)),
            _stub(lambda prompt: _json("unrelated", OWN_REASON)),
            _stub(lambda prompt: "sans verdict"),
            None,
        ],
        ids=["same_claim", "same_topic", "unrelated", "unparsable", "no_route"],
    )
    async def test_no_record_carries_the_passage(self, stub: Any) -> None:
        result = await cmv.verify_corpus_matches(
            CLAIM, [_candidate("a", PASSAGE), _candidate("b", OTHER_PASSAGE)], stub
        )
        blob = json.dumps(result.records, ensure_ascii=False)
        for word in PASSAGE_ONLY:
            assert word not in blob, f"{word!r} entered a record: {blob}"
        assert set(result.records[0]) == {
            "doc",
            "start",
            "end",
            "score",
            "verified",
            "verdict",
            "absence",
            "draws",
            "reason",
        }

    def test_a_candidate_prints_no_passage(self) -> None:
        printed = repr(_candidate("a"))
        for word in PASSAGE_ONLY:
            assert word not in printed


class TestTheDraws:
    def test_every_draw_the_same_claim_is_the_only_unanimous_yes(self) -> None:
        verdict, reason, absence, unanimous = cmv.combine_draws(
            [("same_claim", "r")] * 3
        )
        assert (verdict, reason, absence, unanimous) == ("same_claim", "r", "", True)

    def test_a_dissent_writes_same_topic_and_names_unstable(self) -> None:
        verdict, reason, absence, unanimous = cmv.combine_draws(
            [("same_claim", "r"), ("unrelated", "r"), ("same_claim", "r")]
        )
        assert (verdict, absence, unanimous) == ("same_topic", cmv.UNSTABLE, False)
        assert "same_claim / unrelated / same_claim" in reason

    def test_three_identical_negatives_stand(self) -> None:
        verdict, _, absence, unanimous = cmv.combine_draws([("same_topic", "r")] * 3)
        assert (verdict, absence, unanimous) == ("same_topic", "", False)

    def test_a_failed_draw_names_itself_before_any_label(self) -> None:
        verdict, _, absence, unanimous = cmv.combine_draws(
            [("same_topic", "r"), ("refused", "boom"), ("same_topic", "r")]
        )
        assert (verdict, absence, unanimous) == ("refused", "", False)


# ---------------------------------------------------------------------------
# The record — one rule for every producer.
# ---------------------------------------------------------------------------


class TestTheRecord:
    @pytest.mark.parametrize("verdict", cmv.VERDICT_VALUES)
    def test_verified_is_true_for_a_unanimous_same_claim_and_nothing_else(
        self, verdict: str
    ) -> None:
        record = cmv.to_record(
            _candidate("a"), verdict, "r", draws=[verdict] * cmv.VERIFIER_DRAWS
        )
        assert record["verified"] is (verdict == "same_claim")
        assert set(record) == {
            "doc",
            "start",
            "end",
            "score",
            "verified",
            "verdict",
            "absence",
            "draws",
            "reason",
        }

    def test_same_claim_without_its_draws_is_not_derived_verified(self) -> None:
        """The stage always records its draws; a conclusion without them has
        no evidence of unanimity and is not verified."""
        record = cmv.to_record(_candidate("a"), cmv.SAME_CLAIM, "r")
        assert record["verified"] is False

    def test_a_named_absence_never_rides_a_same_claim(self) -> None:
        record = cmv.to_record(
            _candidate("a"),
            cmv.SAME_CLAIM,
            "r",
            absence=cmv.UNSTABLE,
            draws=[cmv.SAME_CLAIM] * cmv.VERIFIER_DRAWS,
        )
        assert record["verified"] is False

    def test_an_entry_without_the_stage_fields_is_unverified(self) -> None:
        record = cmv.state_record(
            {"doc": "doc_q", "start": 79, "end": 270, "score": 0.6}
        )
        assert record["verified"] is False
        assert record["verdict"] == cmv.UNVERIFIED
        assert record["reason"] == ""
        assert (record["doc"], record["start"], record["end"], record["score"]) == (
            "doc_q",
            79,
            270,
            0.6,
        )

    def test_a_stray_verified_flag_without_the_verdict_does_not_stand(self) -> None:
        stray = {"doc": "d", "start": 1, "end": 2, "score": 0.6, "verified": True}
        assert cmv.state_record(stray)["verified"] is False
        stray["verdict"] = "same_claim"
        assert cmv.state_record(stray)["verified"] is True

    def test_the_door_refuses_same_claim_over_a_dissenting_draw(self) -> None:
        """Whatever a producer claims: three draws are three draws."""
        entry = {
            "doc": "d",
            "start": 1,
            "end": 2,
            "score": 0.6,
            "verified": True,
            "verdict": "same_claim",
            "draws": ["same_claim", "same_topic", "same_claim"],
        }
        record = cmv.state_record(entry)
        assert record["verified"] is False
        assert record["draws"] == ["same_claim", "same_topic", "same_claim"]
        entry["draws"] = ["same_claim"] * 3
        assert cmv.state_record(entry)["verified"] is True

    def test_the_door_refuses_a_verified_carrying_a_named_absence(self) -> None:
        entry = {
            "doc": "d",
            "start": 1,
            "end": 2,
            "score": 0.6,
            "verified": True,
            "verdict": "same_claim",
            "absence": cmv.UNSTABLE,
            "draws": ["same_claim"] * 3,
        }
        assert cmv.state_record(entry)["verified"] is False

    def test_the_state_door_stores_the_three_fields(self) -> None:
        state = UnifiedAnalysisState(initial_text="Un texte planté pour le témoin.")
        assert state.add_semantic_index_ref(
            "doc_q",
            79,
            270,
            0.5951,
            verified=True,
            verdict="same_claim",
            reason=OWN_REASON,
        )
        assert state.add_semantic_index_ref("doc_r", 5, 40, 0.52)
        checked, bare = state.semantic_index_refs
        assert (checked["verified"], checked["verdict"], checked["reason"]) == (
            True,
            "same_claim",
            OWN_REASON,
        )
        assert (bare["verified"], bare["verdict"], bare["reason"]) == (False, "", "")

    def test_a_doubtful_verified_value_is_not_stored_as_true(self) -> None:
        state = UnifiedAnalysisState(initial_text="Un texte planté pour le témoin.")
        state.add_semantic_index_ref(
            "doc_q", 79, 270, 0.5951, verified="true", verdict="same_claim", reason="r"
        )
        assert state.semantic_index_refs[0]["verified"] is False

    def test_the_writer_hands_the_stage_fields_to_the_state(self) -> None:
        state = UnifiedAnalysisState(initial_text="Un texte planté pour le témoin.")
        _write_semantic_index_to_state(
            {
                "corpus_matches": [
                    {
                        "doc": "doc_q",
                        "start": 79,
                        "end": 270,
                        "score": 0.5951,
                        "verified": True,
                        "verdict": "same_claim",
                        "reason": OWN_REASON,
                    },
                    {"doc": "doc_r", "start": 5, "end": 40, "score": 0.52},
                ]
            },
            state,
            {},
        )
        checked, legacy = state.semantic_index_refs
        assert (checked["verified"], checked["verdict"], checked["reason"]) == (
            True,
            "same_claim",
            OWN_REASON,
        )
        assert (legacy["verified"], legacy["verdict"]) == (False, cmv.UNVERIFIED)

    def test_an_export_drops_the_reason_and_keeps_the_verdict(self) -> None:
        """The reason is model text: it leaves with the legacy ``query`` and
        ``snippet``. The closed verdict, the named absence, the draws and
        the offsets stay — an export can still count what the stage
        concluded, and how stable it was."""
        state = UnifiedAnalysisState(initial_text="Un texte planté pour le témoin.")
        state.add_semantic_index_ref(
            "doc_q",
            79,
            270,
            0.5951,
            verified=True,
            verdict="same_claim",
            reason=OWN_REASON,
            draws=["same_claim"] * 3,
        )
        state.add_semantic_index_ref(
            "doc_r",
            5,
            40,
            0.52,
            verdict="same_topic",
            reason=OWN_REASON,
            absence="unstable",
            draws=["same_claim", "same_topic", "same_claim"],
        )
        exported = sanitize_state(state.get_state_snapshot(summarize=False))
        blob = json.dumps(exported, ensure_ascii=False)
        assert OWN_REASON not in blob
        first, second = exported["semantic_index_refs"]
        assert "reason" not in first and "reason" not in second
        assert (first["verdict"], first["verified"], first["start"], first["end"]) == (
            "same_claim",
            True,
            79,
            270,
        )
        assert first["draws"] == ["same_claim"] * 3
        assert (second["verdict"], second["verified"]) == ("same_topic", False)
        assert second["absence"] == "unstable"
        assert second["draws"] == ["same_claim", "same_topic", "same_claim"]


# ---------------------------------------------------------------------------
# The passages — a recorded span slices back the chunk the KB chunked.
# ---------------------------------------------------------------------------


class TestThePassages:
    def test_a_recorded_span_slices_the_text_the_chunker_chunked(self) -> None:
        text = "   " + PASSAGE + " \n"  # stripped before chunking, as the KB does
        chunks = sr.chunk_spans(PASSAGE)
        assert chunks
        definitions = [{"id": "doc_q", "full_text": text}]
        matches = [{"doc": "doc_q", "start": c.start, "end": c.end} for c in chunks]
        passages = sr.read_corpus_passages(definitions, matches)
        for chunk in chunks:
            assert passages[("doc_q", chunk.start, chunk.end)] == chunk.text

    def test_a_definition_naming_its_text_field_is_read(self) -> None:
        passages = sr.read_corpus_passages(
            [{"id": "doc_s", "text": OTHER_PASSAGE}],
            [{"doc": "doc_s", "start": 4, "end": 11}],
        )
        assert passages == {("doc_s", 4, 11): OTHER_PASSAGE[4:11]}

    @pytest.mark.parametrize(
        "match",
        [
            {"doc": "elsewhere", "start": 0, "end": 10},
            {"doc": "doc_q", "start": -5, "end": 10},
            {"doc": "doc_q", "start": 40, "end": 40},
            {"doc": "doc_q", "start": 20, "end": 10},
            {"doc": "doc_q", "start": "0", "end": 10},
            {"doc": "doc_q", "start": True, "end": 10},
        ],
        ids=["unknown-doc", "negative", "empty", "reversed", "str-span", "bool-span"],
    )
    def test_a_span_that_is_not_in_the_corpus_has_no_entry(
        self, match: Dict[str, Any]
    ) -> None:
        assert (
            sr.read_corpus_passages([{"id": "doc_q", "full_text": PASSAGE}], [match])
            == {}
        )

    def test_nothing_is_read_from_nothing(self) -> None:
        assert (
            sr.read_corpus_passages([], [{"doc": "doc_q", "start": 0, "end": 5}]) == {}
        )
        assert (
            sr.read_corpus_passages([{"id": "doc_q", "full_text": PASSAGE}], []) == {}
        )
