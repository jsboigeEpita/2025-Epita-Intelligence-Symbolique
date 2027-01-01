# -*- coding: utf-8 -*-
"""#4284 — the run knew where it was reading, and did not say.

Four losses measured on the ten states of c30, one place each:

* the taxonomy descent is opened on a passage, and its confirmation forgot it;
* the one-shot read over the whole document was never asked for the words;
* between two records of one fallacy, the merge kept the surer one even when
  only the other said which argument it stands on;
* the per-argument walk records our own sentence as the words it quotes.

Invented text throughout: no corpus sentence, opaque ids only. No JVM, no
network; the model is a stub.
"""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, create_autospec, patch

import pytest
from semantic_kernel import Kernel
from semantic_kernel.contents import FunctionCallContent

from argumentation_analysis.core.detection_placement import (
    PASSAGE_ORIGIN_EXAMINED,
    PASSAGE_ORIGIN_JUSTIFICATION,
    UNATTACHED_REASON_OUTSIDE,
    UNATTACHED_REASON_SPREAD,
    argument_owners,
    passage_in_document,
    quotation_of_document,
)
from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration.invoke_callables import _merge_fallacy_results
from argumentation_analysis.orchestration.state_writers import (
    _write_hierarchical_fallacy_to_state,
    resolve_fallacy_placement,
)
from argumentation_analysis.plugins.fallacy_workflow_plugin import (
    ONE_SHOT_QUOTE_ASK,
    FallacyWorkflowPlugin,
)
from argumentation_analysis.plugins.identification_models import IdentifiedFallacy
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_evidence,
    build_act2_prompt,
)
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    build_act3_evidence,
    build_act3_prompt,
)
from argumentation_analysis.reporting.restitution.virtuous_identification import (
    detect_virtuous_mode,
    unattached_speaker_fallacies,
)

_BRIDGE = "Le pont de la ville basse a tenu trente hivers sans une fissure."
_MILLER = "Le meunier l'a dit, donc la farine sera blanche cette année encore."
_LAMP = "La lampe du phare s'allume à la nuit tombée."
_TWICE = "On le répète au marché comme au port."
_DOCUMENT = f"{_BRIDGE} {_TWICE}\n{_MILLER} {_LAMP} {_TWICE}"
_SILENT = "Une raison écrite sans reprendre le texte."


def _state():
    """One argument, on the bridge; its wording is ours, not the text's."""
    state = UnifiedAnalysisState(initial_text=_DOCUMENT)
    arg = state.add_argument(
        "L'ouvrage de la ville basse est solide.",
        producer="agent_extract",
        source_quote=_BRIDGE,
        offset=_DOCUMENT.index(_BRIDGE),
    )
    return state, arg


def _written(state, **fallacy):
    row = {"type": "Argument d'autorité", "explanation": _SILENT, **fallacy}
    _write_hierarchical_fallacy_to_state({"fallacies": [row]}, state, {})
    return list(state.identified_fallacies.values())[-1]


# --- the descent ------------------------------------------------------------


def _taxonomy():
    rows = [
        (1, "4", "4", "Erreur de raisonnement"),
        (2, "4.1", "41", "Causalité douteuse"),
        (3, "4.1.1", "411", "Pétition de principe"),
        (4, "4.1.1.1", "4111", "Argument circulaire"),
        (5, "4.1.1.1.1", "41111", "Cercle parfait"),
    ]
    return [
        {
            "PK": pk,
            "path": path,
            "depth": str(depth),
            "text_fr": name,
            "text_en": name,
            "desc_fr": f"desc {pk}",
            "desc_en": f"desc {pk}",
            "Famille": "test",
            "Sous-Famille": name,
            "nom_vulgarisé": name,
            "example_fr": "",
            "example_en": "",
        }
        for depth, path, pk, name in rows
    ]


def _plugin():
    return FallacyWorkflowPlugin(
        master_kernel=create_autospec(Kernel, instance=True),
        llm_service=MagicMock(),
        taxonomy_data=_taxonomy(),
    )


async def _descent(start_pk, confirmed_pk, quote):
    class _Tools:
        def __contains__(self, name):
            return True

        def __getitem__(self, name):
            return MagicMock()

    plugin = _plugin()
    call = FunctionCallContent(
        name="confirm_fallacy",
        arguments=json.dumps(
            {
                "node_pk": confirmed_pk,
                "justification": _SILENT,
                "confidence": "high",
                "matches": True,
            }
        ),
    )
    plugin.llm_service.get_chat_message_contents = AsyncMock(
        return_value=[SimpleNamespace(items=[call])]
    )
    kernel = create_autospec(Kernel, instance=True)
    kernel.plugins = {"Exploration": _Tools()}
    return await plugin._explore_single_branch(
        argument_text=_DOCUMENT,
        start_pk=start_pk,
        slave_kernel=kernel,
        slave_settings=MagicMock(),
        quote=quote,
    )


class TestTheDescentSaysWhereItWasReading:
    @pytest.mark.parametrize(
        "start_pk, confirmed_pk", [("41111", "41111"), ("4", "4111")]
    )
    async def test_both_confirmations_keep_the_passage(self, start_pk, confirmed_pk):
        """The leaf and the inner node are two sites of the code."""
        found = await _descent(start_pk, confirmed_pk, _MILLER)
        assert found is not None and found.taxonomy_pk == confirmed_pk
        assert found.examined_passage == _MILLER
        assert found.problematic_quote == ""

    @pytest.mark.parametrize("quote", ["", "Des mots que le texte ne porte nulle part"])
    @pytest.mark.parametrize(
        "start_pk, confirmed_pk", [("41111", "41111"), ("4", "4111")]
    )
    async def test_a_passage_that_was_not_found_is_not_named(
        self, start_pk, confirmed_pk, quote
    ):
        """Without it the window is the document's opening: no place to tell."""
        found = await _descent(start_pk, confirmed_pk, quote)
        assert found is not None and found.examined_passage == ""

    def test_a_detection_without_it_serialises_as_before(self):
        row = {"fallacy_type": "x", "taxonomy_pk": "1", "explanation": "y"}
        assert "examined_passage" not in IdentifiedFallacy(**row).model_dump()
        kept = IdentifiedFallacy(**row, examined_passage=_LAMP).model_dump()
        assert kept["examined_passage"] == _LAMP


class TestTheStateKeepsIt:
    def test_it_is_recorded_with_its_own_origin_and_no_target(self):
        """Even inside an argument: it says where the detector was looking."""
        state, _ = _state()
        entry = _written(state, examined_passage=_BRIDGE)
        assert entry["problematic_quote"] == _BRIDGE
        assert entry["passage_origin"] == PASSAGE_ORIGIN_EXAMINED
        assert not entry.get("target_argument_id")

    def test_the_words_of_the_justification_come_first(self):
        state, _ = _state()
        entry = _written(
            state, explanation=f"Le texte dit « {_LAMP} ».", examined_passage=_MILLER
        )
        assert entry["problematic_quote"] == _LAMP
        assert entry["passage_origin"] == PASSAGE_ORIGIN_JUSTIFICATION

    def test_the_words_of_the_detector_come_first(self):
        state, _ = _state()
        entry = _written(state, problematic_quote=_LAMP, examined_passage=_MILLER)
        assert entry["problematic_quote"] == _LAMP
        assert "passage_origin" not in entry

    def test_words_it_gives_twice_in_the_text_still_come_first(self):
        """They name no place, and they are the document's: nothing replaces them."""
        state, _ = _state()
        fallacy = {
            "explanation": _SILENT,
            "problematic_quote": _TWICE,
            "examined_passage": _MILLER,
        }
        assert not resolve_fallacy_placement(state, fallacy).passages
        assert _written(state, **fallacy)["problematic_quote"] == _TWICE

    def test_words_the_text_does_not_carry_leave_the_passage_examined(self):
        """They are not recorded: the passage is what is left to show."""
        state, _ = _state()
        entry = _written(
            state,
            problematic_quote="Des mots absents du texte du document",
            examined_passage=_MILLER,
        )
        assert entry["problematic_quote"] == _MILLER
        assert entry["passage_origin"] == PASSAGE_ORIGIN_EXAMINED

    @pytest.mark.parametrize("words", [_TWICE, "Le pont", "Des mots absents du texte"])
    def test_twice_short_or_absent_is_no_place(self, words):
        state, _ = _state()
        assert passage_in_document(state, words) is None
        entry = _written(state, examined_passage=words)
        assert "problematic_quote" not in entry and "passage_origin" not in entry

    def test_the_text_kept_is_the_document_s(self):
        """A model gives the words and forgets the line break."""
        state, _ = _state()
        words = f"{_TWICE} {_MILLER}"
        assert words not in _DOCUMENT
        found = passage_in_document(state, words)
        assert found is not None
        assert found.text == f"{_TWICE}\n{_MILLER}"
        assert _DOCUMENT[found.start : found.end] == found.text

    async def test_the_conversational_lane_records_the_same(self):
        from argumentation_analysis.orchestration import conversational_orchestrator

        state, _ = _state()
        rows = [
            {
                "fallacy_type": "Argument d'autorité",
                "justification": _SILENT,
                "examined_passage": _MILLER,
            },
            {
                "fallacy_type": "Généralisation hâtive",
                "justification": _SILENT,
                "problematic_quote": "L'ouvrage de la ville basse est solide.",
            },
        ]
        with patch(
            "argumentation_analysis.orchestration.invoke_callables."
            "_invoke_hierarchical_fallacy_per_argument",
            new_callable=AsyncMock,
            return_value={
                "fallacies": rows,
                "exploration_method": "per_argument_parallel",
            },
        ):
            await conversational_orchestrator._run_parent_harness_fallback(
                _DOCUMENT, state
            )
        first, second = state.identified_fallacies.values()
        assert first["problematic_quote"] == _MILLER
        assert first["passage_origin"] == PASSAGE_ORIGIN_EXAMINED
        assert "problematic_quote" not in second


# --- the words the detector gives -------------------------------------------


class TestTheWordsGivenNameTheirArgument:
    def test_the_argument_that_holds_them_is_the_target(self):
        """Our wording of the argument shares nothing with the document's."""
        state, arg = _state()
        given = "a tenu trente hivers sans une fissure"
        placement = resolve_fallacy_placement(
            state, {"explanation": _SILENT, "problematic_quote": given}
        )
        assert placement.target_arg_id == arg

    def test_held_by_no_argument_they_set_no_target(self):
        """Nor does the justification, which speaks of another passage."""
        state, _ = _state()
        placement = resolve_fallacy_placement(
            state,
            {
                "explanation": f"Le texte dit aussi « {_BRIDGE} ».",
                "problematic_quote": _MILLER,
            },
        )
        assert placement.target_arg_id is None
        assert placement.reason == UNATTACHED_REASON_OUTSIDE

    def test_our_own_wording_still_names_its_argument(self):
        """Words the document does not carry, and that are an argument's."""
        state, arg = _state()
        ours = state.identified_arguments[arg]
        for key in ("problematic_quote", "explanation"):
            placement = resolve_fallacy_placement(state, {key: ours})
            assert placement.target_arg_id == arg

    def test_held_by_two_arguments_they_choose_neither(self):
        state, _ = _state()
        state.add_argument(
            "Trente hivers ont passé.",
            producer="agent_extract",
            source_quote=_BRIDGE,
            offset=_DOCUMENT.index(_BRIDGE),
        )
        placement = resolve_fallacy_placement(
            state, {"explanation": _SILENT, "problematic_quote": _BRIDGE}
        )
        assert placement.target_arg_id is None
        assert placement.reason == UNATTACHED_REASON_SPREAD


class TestWhereAnArgumentEnds:
    """Its own words in the document, not the length of our copy of them."""

    def _spaced(self):
        state = UnifiedAnalysisState(
            initial_text="Avant.\nLe  pont de la\n ville basse  a tenu. Après lui, rien."
        )
        offset = state.raw_text.index("Le  pont")
        quote = "Le pont de la ville basse a tenu."
        arg = state.add_argument(
            "Notre phrase sur l'ouvrage.",
            producer="agent_extract",
            source_quote=quote,
            offset=offset,
        )
        return state, arg, quote

    def test_the_document_s_extra_blanks_belong_to_it(self):
        state, arg, quote = self._spaced()
        assert quote not in state.raw_text
        found = passage_in_document(state, quote)
        assert found is not None and found.owners == (arg,)
        assert found.text == "Le  pont de la\n ville basse  a tenu."
        assert state.raw_text[found.start : found.end] == found.text
        assert argument_owners(state, found.start, found.end) == (arg,)

    def test_the_words_after_it_do_not(self):
        state, _, quote = self._spaced()
        found = passage_in_document(state, f"{quote} Après")
        assert found is not None and found.owners == ()

    def test_an_argument_cut_from_the_text_covers_its_own_words(self):
        """It records no quotation: its text is the passage."""
        state, _ = _state()
        cut = state.add_argument(
            f"{_MILLER} {_LAMP}",
            producer="kb_heuristic",
            offset=_DOCUMENT.index(_MILLER),
        )
        found = passage_in_document(state, _LAMP)
        assert found is not None and found.owners == (cut,)

    def test_a_sentence_of_ours_at_that_place_covers_nothing(self):
        state, _ = _state()
        state.add_argument(
            "Une phrase de nous, posée à la place du meunier, sans ses mots à lui.",
            producer="kb_heuristic",
            offset=_DOCUMENT.index(_MILLER),
        )
        found = passage_in_document(state, _MILLER[:40])
        assert found is not None and found.owners == ()

    def test_the_quoted_argument_answers_before_the_cut_one(self):
        """The two kinds overlap: two answers would leave no target."""
        state, arg = _state()
        state.add_argument(f"{_BRIDGE} {_TWICE}", producer="kb_heuristic", offset=0)
        found = passage_in_document(state, _BRIDGE)
        assert found is not None and found.owners == (arg,)
        placement = resolve_fallacy_placement(
            state, {"explanation": _SILENT, "problematic_quote": _BRIDGE}
        )
        assert placement.target_arg_id == arg

    def test_the_argument_the_detector_words_comes_first(self):
        state, _ = _state()
        other = state.add_argument("Le phare éclaire la côte chaque nuit.")
        placement = resolve_fallacy_placement(
            state,
            {
                "explanation": _SILENT,
                "target_argument": "Le phare éclaire la côte chaque nuit.",
                "problematic_quote": _BRIDGE,
            },
        )
        assert placement.target_arg_id == other


class TestOnlyTheDocumentIsQuoted:
    def test_our_own_sentence_is_not_recorded_as_a_quotation(self):
        state, arg = _state()
        ours = state.identified_arguments[arg]
        entry = _written(state, target_argument=arg, problematic_quote=ours)
        assert entry["target_argument_id"] == arg
        assert "problematic_quote" not in entry

    def test_the_document_s_words_are(self):
        state, arg = _state()
        entry = _written(state, target_argument=arg, problematic_quote=_BRIDGE)
        assert entry["problematic_quote"] == _BRIDGE

    def test_a_state_without_a_document_checks_nothing(self):
        state = UnifiedAnalysisState(initial_text="")
        assert quotation_of_document(state, "  des mots  ") == "des mots"
        assert quotation_of_document(state, None) == ""


# --- the one-shot -----------------------------------------------------------


async def _one_shot(quote, *, unit=False):
    plugin = _plugin()
    reply = {
        "fallacy_name": "Argument circulaire",
        "taxonomy_pk": "4111",
        "explanation": _SILENT,
        "confidence": 0.8,
        "quote": quote,
    }
    plugin.llm_service.get_chat_message_content = AsyncMock(
        return_value=json.dumps(reply, ensure_ascii=False)
    )
    answer = json.loads(
        await plugin._run_one_shot(_DOCUMENT, None, allow_no_proposition=unit)
    )
    history = plugin.llm_service.get_chat_message_content.call_args.kwargs[
        "chat_history"
    ]
    return answer["fallacies"][0], "\n".join(str(m.content) for m in history.messages)


class TestTheDocumentOneShotIsAskedForTheWords:
    async def test_the_words_it_gives_are_kept(self):
        found, prompt = await _one_shot(f" {_MILLER} ")
        assert ONE_SHOT_QUOTE_ASK in prompt and '"quote": "..."' in prompt
        assert found["problematic_quote"] == _MILLER

    @pytest.mark.parametrize("quote", ["Des mots que le texte ne porte pas", "", 3])
    async def test_what_the_text_does_not_carry_is_dropped(self, quote):
        found, _ = await _one_shot(quote)
        assert found["fallacy_type"] == "Argument circulaire"
        assert found["problematic_quote"] == ""

    async def test_the_walk_of_a_unit_is_not_asked(self):
        _, prompt = await _one_shot("", unit=True)
        assert ONE_SHOT_QUOTE_ASK not in prompt and '"quote"' not in prompt


# --- the merge --------------------------------------------------------------


def _row(confidence, **fields):
    return {"taxonomy_pk": "4111", "confidence": confidence, **fields}


class TestTheMergeKeepsThePlace:
    def test_the_record_that_names_its_argument_outranks_the_surer_one(self):
        """Five of the seven faults both passes found on c30 had lost it."""
        (kept,) = _merge_fallacy_results(
            [_row(0.9, explanation="document")],
            [_row(0.6, explanation="unit", source_arg_id="arg_1")],
        )
        assert kept["explanation"] == "unit"
        assert kept["source_arg_id"] == "arg_1"
        assert kept["detection_paths"] == ["fallacy_descent", "fallacy_per_argument"]

    def test_it_is_not_evicted_by_a_surer_one_without_a_place(self):
        (kept,) = _merge_fallacy_results(
            [_row(0.6, target_argument_id="arg_1")], [_row(0.9)]
        )
        assert kept["target_argument_id"] == "arg_1"

    def test_the_whole_text_is_not_an_argument(self):
        (kept,) = _merge_fallacy_results(
            [_row(0.9, source_arg_id="whole_text")],
            [_row(0.6, source_arg_id="arg_1")],
        )
        assert kept["source_arg_id"] == "arg_1"

    @pytest.mark.parametrize("place", [{}, {"source_arg_id": "arg_1"}])
    def test_the_surer_one_still_wins_between_equals(self, place):
        for first, second in ((0.9, 0.6), (0.6, 0.9)):
            (kept,) = _merge_fallacy_results(
                [_row(first, **place)], [_row(second, **place)]
            )
            assert kept["confidence"] == 0.9

    def test_within_the_document_pass_too(self):
        (kept,) = _merge_fallacy_results(
            [_row(0.9), _row(0.6, source_arg_id="arg_1")], []
        )
        assert kept["source_arg_id"] == "arg_1"


# --- what the reader is told ------------------------------------------------


class TestTheReportTellsTheTwoApart:
    def test_act_two_says_the_passage_was_examined(self):
        state, _ = _state()
        _written(state, examined_passage=_MILLER)
        (finding,) = build_act2_evidence(state).unattached_findings
        assert finding.passage == _MILLER and finding.examined
        prompt = build_act2_prompt(build_act2_evidence(state))
        assert f"passage examiné : « {_MILLER} »" in prompt
        assert "l'endroit du texte que le détecteur lisait" in prompt

    def test_act_two_says_nothing_of_it_for_the_words_themselves(self):
        state, _ = _state()
        _written(state, problematic_quote=_MILLER)
        (finding,) = build_act2_evidence(state).unattached_findings
        assert not finding.examined
        prompt = build_act2_prompt(build_act2_evidence(state))
        assert f"passage du texte : « {_MILLER} »" in prompt
        assert "passage examiné" not in prompt

    def test_act_three_says_without_passage_only_of_the_silent_ones(self):
        state, _ = _state()
        _written(state, problematic_quote=_MILLER)
        evidence = build_act3_evidence(state)
        assert evidence.unattached_fallacies_total == 1
        assert evidence.unattached_fallacies_quoting == 1
        prompt = build_act3_prompt(evidence)
        assert "sophisme du locuteur hors des arguments retenus" in prompt
        assert "sophisme du locuteur sans passage localisable" not in prompt

        _written(state)
        prompt = build_act3_prompt(build_act3_evidence(state))
        assert "sophisme du locuteur hors des arguments retenus" in prompt
        assert "sophisme du locuteur sans passage localisable" in prompt
        assert unattached_speaker_fallacies(state) == (1, 1)

    def test_the_virtue_verdict_names_both_and_is_refused_by_either(self):
        state, _ = _state()
        _written(state, problematic_quote=_MILLER)
        verdict = detect_virtuous_mode(state)
        assert not verdict.is_virtuous and verdict.unattached_fallacy_count == 1
        assert "hors des arguments retenus" in verdict.reasoning
        assert "sans passage" not in verdict.reasoning

    def test_words_the_document_does_not_carry_are_no_passage(self):
        """The states recorded before this carry our own sentences there."""
        state, _ = _state()
        state.add_fallacy(
            fallacy_type="Argument d'autorité",
            justification=_SILENT,
            problematic_quote="Des mots que le texte ne porte pas",
        )
        assert unattached_speaker_fallacies(state) == (0, 1)
        (finding,) = build_act2_evidence(state).unattached_findings
        assert finding.passage == ""

    def test_act_three_cites_the_document_only(self):
        state, arg = _state()
        for quote in (_BRIDGE, state.identified_arguments[arg]):
            state.add_fallacy(
                fallacy_type="Argument d'autorité",
                justification=_SILENT,
                target_arg_id=arg,
                problematic_quote=quote,
            )
        points = build_act3_evidence(state).weak_points
        assert sorted(p.quote for p in points if p.source == "fallacy") == [
            "",
            _BRIDGE,
        ]
