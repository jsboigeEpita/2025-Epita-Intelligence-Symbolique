"""The Act III render contract — a formal finding is carried or counted (#3560).

Ask 3 of #3560, written by po-2025 on the coordinator's decision (State of
04/12): the Act III prompt hands the writer the findings of the
structured-argumentation axes, and NOTHING said what the act must carry of
them. The 64c reading measured the gap on the panel: 22 document-lens pairs,
all present in the prompt, none in the act (DeLP 0/5, JTMS 0/4, bipolar 0/8,
ASPIC+ 0/5) — a silent loss, with no count beside it.

The contract, modelled on #3580's Act II contract and bounded by what #3580
learned:

* the prompt carries ONE clause per lens, teaching the counted form;
* the producer appends ONE line stating the population handed over, per lens —
  structure ONLY, never a « treated » count: no lexical measure of « rendered »
  is proven on this channel (64b's probes read 0 of 10 and were classed an
  unproven instrument — which is why 64c was read by eye), and a treatment
  number over an unproven measure is what #3580 refused;
* the motif records the counts alone, filed under ``act3_render_contract``.

All synthetic: no corpus text, no document identifier, no source name.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    Act3Result,
    build_act3_conclusion,
    build_act3_evidence,
    build_act3_prompt,
)

from .test_act3_conclusion_plugin import (
    _WOVEN_CONCLUSION,
    _bipolar_state,
    _rich_state,
    _stub_llm,
)

#: The reader-facing names of the two lenses the fixture carries (the
#: repository's own labels — #1605's map, shared with the absence ledger).
_BIPOLAR_NAME = "les relations de soutien entre arguments"
_ASPIC_NAME = "l'argumentation défaisable"

#: The clause marker the prompt carries, once per lens.
_CLAUSE_MARK = "CONSTATS FORMELS"


def _two_lens_state() -> SimpleNamespace:
    """A state carrying findings of TWO lenses (bipolar + ASPIC+).

    Both axes produce a singular statement here: the support relation on one
    side, the contested derivations on the other (#1649's channels).
    """
    state = _bipolar_state([["un_appui", "une_riposte"]])
    state.aspic_results = [
        {
            "extensions": [["socle", "derivation_1"], ["socle", "derivation_2"]],
            "statistics": {},
        },
    ]
    return state


def _run(state: SimpleNamespace, text: str = _WOVEN_CONCLUSION) -> Act3Result:
    """Build the act with a fixed writer — no LLM, no network."""
    return asyncio.run(
        build_act3_conclusion(state, llm_callable=_stub_llm(text))  # type: ignore[arg-type]
    )


def _counted_sentence(*clauses: str) -> str:
    """The writer's own counted sentence(s), appended to the woven text."""
    return _WOVEN_CONCLUSION + "\n\n" + " ".join(clauses)


class TestThePromptContract:
    """The prompt carries one clause per lens (the decision, point 1)."""

    def test_one_clause_per_lens(self) -> None:
        prompt = build_act3_prompt(build_act3_evidence(_two_lens_state()))
        assert prompt.count(_CLAUSE_MARK) == 2
        assert _BIPOLAR_NAME in prompt
        assert _ASPIC_NAME in prompt

    def test_the_clause_teaches_the_counted_form(self) -> None:
        prompt = build_act3_prompt(build_act3_evidence(_two_lens_state()))
        # The form is taught WHOLE — never split across a line break, or the
        # writer copies the break.
        assert "non repris sur 1" in prompt
        assert "non\n  repris" not in prompt

    def test_a_state_without_formal_findings_carries_no_clause(self) -> None:
        prompt = build_act3_prompt(build_act3_evidence(_rich_state()))
        assert _CLAUSE_MARK not in prompt


class TestTheProducersLine:
    """The producer states the population handed over — structure only."""

    def test_an_uncounted_act_gets_the_line_and_the_motif(self) -> None:
        result = _run(_two_lens_state())
        assert "(Compte du récit : " in result.narrative
        assert "2 constats formels remis au rédacteur" in result.narrative
        assert f"{_BIPOLAR_NAME} : 1" in result.narrative
        assert f"{_ASPIC_NAME} : 1" in result.narrative
        assert "act3_render_contract" in result.degraded

    def test_the_motif_is_the_audit_trace_and_nothing_else(self) -> None:
        result = _run(_two_lens_state())
        motif = result.degraded["act3_render_contract"]
        assert motif.startswith("Acte III : ")
        assert motif.endswith("(#3560)")
        # Counts only, never a quote of the prose (#3249).
        assert "un_appui" not in motif
        assert "derivation_1" not in motif

    def test_the_line_never_states_a_treated_count(self) -> None:
        """The decision's point 2: structure only, never a « treated » count."""
        result = _run(_two_lens_state())
        line = next(
            ln
            for ln in result.narrative.splitlines()
            if ln.startswith("(Compte du récit")
        )
        assert "traité" not in line
        assert "repris" not in line
        assert "traités" not in line

    def test_a_writer_that_counted_gets_neither_line_nor_motif(self) -> None:
        result = _run(
            _two_lens_state(),
            _counted_sentence(
                "1 constat des relations de soutien entre arguments non repris sur 1",
                "et 1 constat de l'argumentation défaisable non repris sur 1.",
            ),
        )
        assert "(Compte du récit : " not in result.narrative
        assert "act3_render_contract" not in result.degraded

    def test_only_the_silent_lens_is_stated_again(self) -> None:
        """The line adds what is missing, never a second opinion (Act II's rule)."""
        result = _run(
            _two_lens_state(),
            _counted_sentence(
                "1 constat des relations de soutien entre arguments non repris sur 1."
            ),
        )
        assert "1 constat formel remis au rédacteur" in result.narrative
        assert f"{_ASPIC_NAME} : 1" in result.narrative
        assert f"{_BIPOLAR_NAME} : 1" not in result.narrative
        assert "act3_render_contract" in result.degraded

    def test_a_total_that_disagrees_with_the_population_is_corrected(self) -> None:
        result = _run(
            _two_lens_state(),
            _counted_sentence(
                "1 constat des relations de soutien entre arguments non repris sur 3."
            ),
        )
        assert "(Compte du récit : " in result.narrative
        # The lens is named with the population the prompt handed over.
        assert f"{_BIPOLAR_NAME} : 1" in result.narrative
        assert "total du rédacteur : 3" in result.degraded["act3_render_contract"]

    def test_a_count_above_the_population_is_not_a_count(self) -> None:
        """The writer claims more drops than the prompt handed over — impossible."""
        result = _run(
            _two_lens_state(),
            _counted_sentence(
                "2 constats des relations de soutien entre arguments non repris sur 1."
            ),
        )
        assert "constats formels remis au rédacteur" in result.narrative
        assert "compte du rédacteur : 2" in result.degraded["act3_render_contract"]

    def test_a_state_without_formal_findings_gets_no_line(self) -> None:
        result = _run(_rich_state())
        assert "(Compte du récit : " not in result.narrative
        assert "act3_render_contract" not in result.degraded


class TestTheContractModule:
    """The contract's own readings, on the module (not only through the act)."""

    def test_the_reading_separates_the_counted_lens_from_the_silent_one(self) -> None:
        from argumentation_analysis.reporting.restitution.act3_render_contract import (
            read_act3_render_contract,
        )

        evidence = build_act3_evidence(_two_lens_state())
        counted = read_act3_render_contract(
            "1 constat des relations de soutien entre arguments non repris sur 1",
            evidence,
        )
        assert {lens.capability: lens.population for lens in counted.lenses} == {
            "aspic_plus_reasoning": 1,
            "bipolar_argumentation": 1,
        }
        assert counted.stated_drops["bipolar_argumentation"] == 1
        assert counted.stated_totals["bipolar_argumentation"] == 1
        assert counted.stated_drops["aspic_plus_reasoning"] is None
        assert [lens.capability for lens in counted.silent] == ["aspic_plus_reasoning"]

    def test_the_line_and_the_motif_are_the_counted_forms(self) -> None:
        from argumentation_analysis.reporting.restitution.act3_render_contract import (
            read_act3_render_contract,
            render_act3_contract_motif,
            render_act3_count_line,
        )

        evidence = build_act3_evidence(_two_lens_state())
        reading = read_act3_render_contract("Le récit ne dit rien de plus.", evidence)
        line = render_act3_count_line(reading)
        assert line.startswith("(Compte du récit : ")
        assert line.endswith(".)")
        assert "2 constats formels remis au rédacteur" in line
        motif = render_act3_contract_motif(reading)
        assert motif.startswith("Acte III : ")
        assert motif.endswith("(#3560)")


class TestTheMotifIsArchived:
    """The motif is an audit trace, never a repair note to the reader (#2046)."""

    def test_both_twins_carry_the_key(self) -> None:
        from argumentation_analysis.reporting.restitution import (
            appendix,
            pipeline_adapter,
        )

        assert "act3_render_contract" in appendix._FABRICATION_NOTE_KEYS
        assert "act3_render_contract" in pipeline_adapter._FABRICATION_NOTE_KEYS
        assert (
            appendix._FABRICATION_NOTE_KEYS == pipeline_adapter._FABRICATION_NOTE_KEYS
        )


@pytest.mark.parametrize(
    "sentence",
    [
        # The taught form, with its grammatical connector.
        "1 constat des relations de soutien entre arguments non repris sur 1",
        # A typographic apostrophe and the other verb of the counted form.
        "1 constat de l’argumentation défaisable non traité sur 1",
        # The optional adjective, and the plural.
        "2 constats formels de l'argumentation défaisable non repris sur 2",
    ],
)
def test_the_counted_form_is_read(sentence: str) -> None:
    """The writer's counted sentence is read for the frame it names.

    The tolerance is on the FORM (apostrophe, verb, adjective, number): the
    frame's name is the one the prompt printed, read whole.
    """
    from argumentation_analysis.reporting.restitution.act3_render_contract import (
        read_act3_render_contract,
    )

    evidence = build_act3_evidence(_two_lens_state())
    reading = read_act3_render_contract(sentence, evidence)
    stated = [value for value in reading.stated_drops.values() if value is not None]
    assert stated, f"the counted form was not read: {sentence}"
