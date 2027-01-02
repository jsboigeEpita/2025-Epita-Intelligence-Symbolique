"""#4284 — a detection that names no argument reaches the reader as a number.

Three pieces, ONE rule (``core.detection_placement``):

* the PASSAGE a justification quotes — located in the document, twenty
  characters or more, found exactly once (the rule of #2968);
* the TARGET — set only when EVERY located passage falls in the same
  argument (#1019: two candidates mean no target);
* the NAMED finding — the writer is told what was found and where, never a
  count; what no passage shows stays in the record (#4322).

Invented text throughout: no corpus sentence, opaque ids only.
"""

from unittest.mock import AsyncMock, patch

from argumentation_analysis.core.detection_placement import (
    PASSAGE_ORIGIN_JUSTIFICATION,
    UNATTACHED_REASON_NO_PASSAGE,
    UNATTACHED_REASON_OUTSIDE,
    UNATTACHED_REASON_SPREAD,
    place_from_justification,
)
from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration.state_writers import (
    _write_hierarchical_fallacy_to_state,
    resolve_fallacy_placement,
)
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    _assemble_act2_prompt,
    build_act2_evidence,
)

#: Three synthetic passages. The first two are covered by an argument's
#: recorded span; the third is covered by none.
_CITE = "La citeyntheticienne fermait ses murs sur la vallee entiere."
_MEMORY = "La memoire du peuple syntheticien portait les chants du matin."
_WIND = "Le vent de la plaine passait sans rien demander."
#: A fragment the document carries TWICE — never an identification.
_TWICE = "Le meme fragment de texte synthetique"
_DOCUMENT = f"{_CITE} {_MEMORY} {_WIND}"
_DOCUMENT_TWICE = f"{_CITE} {_TWICE} {_MEMORY} {_TWICE}"


def _state(document: str = _DOCUMENT):
    """A state with two arguments, each with a recorded span (offset +
    quotation). The descriptions differ from the quotations on purpose:
    the text-match fallback must NOT resolve, or the passage would never
    be looked for."""
    state = UnifiedAnalysisState(initial_text=document)
    arg1 = state.add_argument(
        "L'argument qui ferme la cite",
        producer="agent_extract",
        source_quote=_CITE,
        offset=document.index(_CITE),
    )
    arg2 = state.add_argument(
        "L'argument sur la memoire du peuple",
        producer="agent_extract",
        source_quote=_MEMORY,
        offset=document.index(_MEMORY),
    )
    return state, arg1, arg2


class TestPassageLocated:
    def test_a_justification_quoting_the_document_locates_its_passage(self):
        """The passage is the DOCUMENT's own words, read at its offset."""
        state, _, arg2 = _state()
        justification = (
            "Le locuteur affirme que « La memoire du peuple syntheticien "
            "portait les chants du matin. » : le passage est la source."
        )
        placement = place_from_justification(state, justification)
        assert [p.text for p in placement.passages] == [_MEMORY]
        assert placement.passages[0].owners == (arg2,)
        assert placement.target_arg_id == arg2
        assert placement.reason == ""

    def test_the_target_is_set_only_when_every_passage_falls_in_one_argument(self):
        """Two passages, two arguments: the passage is kept, the target
        stays empty — two candidates mean no target (#1019)."""
        state, arg1, arg2 = _state()
        justification = (
            "Le locuteur oppose « La citeyntheticienne fermait ses murs sur la "
            "vallee entiere. » et « La memoire du peuple syntheticien portait "
            "les chants du matin. » sans les relier."
        )
        placement = place_from_justification(state, justification)
        assert len(placement.passages) == 2
        assert placement.target_arg_id is None
        assert placement.reason == UNATTACHED_REASON_SPREAD

    def test_a_fragment_the_document_carries_twice_stays_unplaced(self):
        """Found twice is not found: the rule of #2968."""
        state = UnifiedAnalysisState(initial_text=_DOCUMENT_TWICE)
        justification = (
            "Le locuteur cite « Le meme fragment de texte synthetique » "
            "sans dire pourquoi."
        )
        placement = place_from_justification(state, justification)
        assert placement.passages == []
        assert placement.target_arg_id is None
        assert placement.reason == UNATTACHED_REASON_NO_PASSAGE

    def test_a_justification_without_any_fragment_stays_unplaced(self):
        state, _, _ = _state()
        placement = place_from_justification(
            state, "Une justification sans aucun mot du document."
        )
        assert placement.passages == []
        assert placement.reason == UNATTACHED_REASON_NO_PASSAGE

    def test_a_passage_no_argument_covers_is_reported_as_outside(self):
        """The passage is located; no argument's span holds it."""
        state, _, _ = _state()
        justification = (
            "Le locuteur invoque « Le vent de la plaine passait sans rien "
            "demander. » pour decrire un climat."
        )
        placement = place_from_justification(state, justification)
        assert [p.text for p in placement.passages] == [_WIND]
        assert placement.passages[0].owners == ()
        assert placement.target_arg_id is None
        assert placement.reason == UNATTACHED_REASON_OUTSIDE

    def test_a_state_without_a_document_places_nothing(self):
        """No text, no passage, no guess."""
        state = UnifiedAnalysisState(initial_text="")
        placement = place_from_justification(state, "Un mot du document.")
        assert placement.passages == []
        assert placement.reason == UNATTACHED_REASON_NO_PASSAGE


class TestResolver:
    def test_the_resolver_places_the_detection_it_is_given(self):
        """The shared resolver (both lanes read it) resolves the target
        from the justification's own quotations."""
        state, _, arg2 = _state()
        placement = resolve_fallacy_placement(
            state,
            {
                "explanation": "Le texte cite « La memoire du peuple syntheticien "
                "portait les chants du matin. »"
            },
        )
        assert placement.target_arg_id == arg2
        assert placement.passage == (_MEMORY)

    def test_an_explicit_target_still_outranks_the_justification(self):
        """Step 1 outranks step 4: an explicit id is not re-decided."""
        state, arg1, _ = _state()
        placement = resolve_fallacy_placement(
            state,
            {
                "target_argument_id": arg1,
                "explanation": "Le texte cite « La memoire du peuple "
                "syntheticien portait les chants du matin. »",
            },
        )
        assert placement.target_arg_id == arg1
        assert placement.passages == []


class TestWriter:
    def test_the_writer_records_the_located_passage_and_its_origin(self):
        state, _, arg2 = _state()
        output = {
            "fallacies": [
                {
                    "type": "Appel sans preuve",
                    "explanation": "Le texte cite « La memoire du peuple "
                    "syntheticien portait les chants du matin. » sans source.",
                }
            ]
        }
        _write_hierarchical_fallacy_to_state(output, state, {})
        entry = next(iter(state.identified_fallacies.values()))
        assert entry["problematic_quote"] == (_MEMORY)
        assert entry["passage_origin"] == PASSAGE_ORIGIN_JUSTIFICATION
        assert entry["target_argument_id"] == arg2

    def test_the_detectors_own_quote_keeps_its_place(self):
        """The detector's citation keeps its place — no origin — even beside a
        justification that quotes another passage."""
        state, _, _ = _state()
        output = {
            "fallacies": [
                {
                    "type": "Appel sans preuve",
                    "explanation": "Le texte cite « La memoire du peuple "
                    "syntheticien portait les chants du matin. » sans source.",
                    "problematic_quote": _WIND,
                }
            ]
        }
        _write_hierarchical_fallacy_to_state(output, state, {})
        entry = next(iter(state.identified_fallacies.values()))
        assert entry["problematic_quote"] == _WIND
        assert "passage_origin" not in entry


class TestAct2NamesTheFindings:
    def test_the_evidence_names_every_unattached_finding(self):
        state, _, _ = _state()
        state.add_fallacy(
            fallacy_type="Appel sans preuve",
            justification="Le texte invoque « Le vent de la plaine passait "
            "sans rien demander. » pour decrire un climat.",
            family="Insuffisance",
        )
        evidence = build_act2_evidence(state)
        assert evidence.unattributed_fallacies == 1
        assert len(evidence.unattached_findings) == 1
        finding = evidence.unattached_findings[0]
        assert finding.type == "Appel sans preuve"
        assert finding.family == "Insuffisance"
        assert finding.passage == _WIND
        assert finding.reason == UNATTACHED_REASON_OUTSIDE

    def test_the_writer_receives_the_finding_with_its_passage(self):
        """The writer used to receive a count; it now receives the finding, as
        long as a passage of the document shows it (#4322)."""
        state, _, _ = _state()
        state.add_fallacy(
            fallacy_type="Appel sans preuve",
            justification="Le texte invoque « Le vent de la plaine passait "
            "sans rien demander. » pour decrire un climat.",
            family="Insuffisance",
        )
        prompt = _assemble_act2_prompt(build_act2_evidence(state))
        assert "Appel sans preuve" in prompt
        assert "Insuffisance" in prompt
        assert _WIND in prompt
        assert "DÉTECTIONS NON RATTACHÉES" not in prompt
        assert UNATTACHED_REASON_OUTSIDE not in prompt

    def test_a_finding_nothing_in_the_text_shows_stays_in_the_record(self):
        """Neither argument nor passage: the writer has nothing to point at."""
        state, _, _ = _state()
        state.add_fallacy(
            fallacy_type="Appel sans preuve",
            justification="Une justification sans aucun mot du document.",
            family="Insuffisance",
        )
        evidence = build_act2_evidence(state)
        (finding,) = evidence.unattached_findings
        assert finding.reason == UNATTACHED_REASON_NO_PASSAGE
        assert "Appel sans preuve" not in _assemble_act2_prompt(evidence)


class TestConversationalLane:
    async def test_the_conversational_lane_records_the_same_placement(self):
        """One rule, both lanes (#1633 site 3): the conversational lane
        stores the same passage and the same origin."""
        from argumentation_analysis.orchestration.conversational_orchestrator import (
            _run_parent_harness_fallback,
        )

        state, _, arg2 = _state()
        detection = {
            "fallacy_type": "Appel sans preuve",
            "justification": "Le texte cite « La memoire du peuple "
            "syntheticien portait les chants du matin. » sans source.",
        }
        with patch(
            "argumentation_analysis.orchestration.invoke_callables."
            "_invoke_hierarchical_fallacy_per_argument",
            new_callable=AsyncMock,
            return_value={
                "fallacies": [detection],
                "exploration_method": "per_argument_parallel",
            },
        ):
            result = await _run_parent_harness_fallback(_DOCUMENT, state)
        assert result is not None
        entry = next(iter(state.identified_fallacies.values()))
        assert entry["problematic_quote"] == (_MEMORY)
        assert entry["passage_origin"] == PASSAGE_ORIGIN_JUSTIFICATION
        assert entry["target_argument_id"] == arg2
