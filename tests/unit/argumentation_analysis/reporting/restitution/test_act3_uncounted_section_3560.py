"""The section of Act III that carries an uncounted formal finding (#3560).

The contract of ask 3 (#3843) states, in one deterministic line, how many
formal findings the prompt handed the writer when the prose counts none. The
line is a tally, not a finding: measured free on the c23a replay (the census
of PR #3856), the reader received 40 tallied findings and no statement of any
of them. The same recorded states measured the naive repair: a section
carrying every statement verbatim moves the §4 gate from PASS to FAIL on 6
acts of 9 — raw internal ids in the ABA and SETAF projections, formal
machinery in the belief revision one.

So the section is bounded by the reader's own gate:

* a statement enters the act when the gate, reading it alone, finds nothing,
  AND when its bullet adds no hit to any detector of the act;
* a statement the gate refuses is counted in the motif and printed in the
  annex — never dropped silently;
* the section says what it is, never what the prose did with the findings.

Since #4115 the section is what it carries: no lead announcing it, no note
counting what stayed out, no count line above it. And a finding may give the
reader a form of its own — a support relation as one sentence quoting the
document — or none at all: a pair of arguments backing one another teaches the
reader nothing, the annex holds it.

The new symbols are imported INSIDE the tests that read them, so that this
file collects on the parent and its witnesses redden on their assertions.

All synthetic: no corpus text, no document identifier, no source name.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any, List, Tuple

import pytest

from argumentation_analysis.reporting.restitution import readability_gate
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    Act3Result,
    build_act3_conclusion,
    build_act3_evidence,
)
from argumentation_analysis.reporting.restitution.act3_render_contract import (
    apply_act3_render_contract,
)

from .test_act3_conclusion_plugin import (
    _WOVEN_CONCLUSION,
    _bipolar_state,
    _stub_llm,
)

#: The section as the reader meets it — pinned as a literal, never imported:
#: the wording is the contract.
_HEADING = "### Ce que les cadres formels établissent"

#: What the acts recorded before #4115 carry under that heading.
_FORMER_LEAD = (
    "Les constats formels établis pour ce document, tels que l'analyse "
    "formelle les formule :"
)

#: The reader-facing names of the two lenses the fixtures carry.
_BIPOLAR_NAME = "les relations de soutien entre arguments"
_ASPIC_NAME = "l'argumentation défaisable"

#: A passage two arguments rest on, in a document written here — and the one
#: sentence the act prints of it.
_PASSAGE = "Le port nourrit la ville depuis trois siècles"
_DOCUMENT = f"{_PASSAGE}. Le reste du propos en découle, dit la voix."
_SUPPORT_READ = (
    f"Le texte appuie au moins un autre argument sur le passage qui dit « {_PASSAGE} »."
)
_SUPPORT_WITH_IDS = "« arg_7 » appuie « arg_8 »"

_TWO_LENS_COUNT_LINE = (
    "(Compte du récit : 2 constats formels remis au rédacteur — "
    f"{_ASPIC_NAME} : 1 ; {_BIPOLAR_NAME} : 1.)"
)

_ASPIC_RESULTS = [
    {
        "extensions": [["socle", "derivation_1"], ["socle", "derivation_2"]],
        "statistics": {},
    }
]


def _supported_state() -> SimpleNamespace:
    """One passage of the document, and the two arguments that rest on it."""
    state = _bipolar_state(
        [["le_port", "la_route"], ["le_port", "le_quai"]], raw_text=_DOCUMENT
    )
    state.bipolar_results[0]["argument_labels"] = {
        "le_port": _PASSAGE + ".",
        "la_route": "La route suit le port.",
        "le_quai": "Le quai doit être refait.",
    }
    return state


def _two_lens_state() -> SimpleNamespace:
    """Two lenses, both stated in words a reader can resolve."""
    state = _supported_state()
    state.aspic_results = _ASPIC_RESULTS
    return state


def _mixed_state() -> SimpleNamespace:
    """Bipolar holds one pair (annex only); ASPIC+ is clean (carried)."""
    state = _bipolar_state([["arg_7", "arg_8"]])
    state.aspic_results = _ASPIC_RESULTS
    return state


def _run(state: SimpleNamespace, text: str = _WOVEN_CONCLUSION) -> Act3Result:
    """Build the act with a fixed writer — no LLM, no network."""
    return asyncio.run(
        build_act3_conclusion(state, llm_callable=_stub_llm(text))  # type: ignore[arg-type]
    )


def _section(narrative: str) -> str:
    """The text from the section's heading to the end of the act."""
    return narrative[narrative.index(_HEADING) :]


def _hits(body: str) -> Tuple[Any, ...]:
    """What every detector of the reader's gate counts in ``body``."""
    return (
        [line for line in body.splitlines() if readability_gate._line_is_bare(line)],
        readability_gate._count_dump_headings(body),
        readability_gate._find_taxonomy_codes(body),
        readability_gate._count_machinery_dumps(body),
        readability_gate._find_internal_ids(body),
        readability_gate._find_snake_case_keys(body),
        readability_gate._find_greek_labels(body),
        readability_gate._distinct_extracted_arg_values(body),
    )


class TestAnUncountedFindingReachesTheAct:
    def test_each_admitted_finding_is_a_bullet_of_the_section(self) -> None:
        result = _run(_two_lens_state())
        section = _section(result.narrative)
        assert section.startswith(_HEADING + "\n\n- **")
        assert f"- **{_BIPOLAR_NAME}** — {_SUPPORT_READ}" in section
        aspic = next(
            line
            for line in section.splitlines()
            if line.startswith(f"- **{_ASPIC_NAME}**")
        )
        assert "s'excluent mutuellement" in aspic

    def test_the_section_holds_its_bullets_and_nothing_else(self) -> None:
        """#4115 — no lead, no note: what is not a finding is not printed."""
        for state in (_two_lens_state(), _mixed_state()):
            lines = _section(_run(state).narrative).splitlines()
            rest = [ln for ln in lines[1:] if ln.strip()]
            assert rest and all(ln.startswith("- **") for ln in rest)

    def test_the_woven_prose_is_not_rewritten(self) -> None:
        result = _run(_two_lens_state())
        head = result.narrative[: result.narrative.index(_HEADING)]
        assert _WOVEN_CONCLUSION in head
        assert "Compte du récit" not in result.narrative


class TestTheGateBoundsTheSection:
    def test_a_pair_is_counted_not_copied(self) -> None:
        result = _run(_mixed_state())
        assert _SUPPORT_WITH_IDS not in result.narrative
        assert "arg_7" not in result.narrative
        assert "recopié" not in result.narrative
        motif = result.degraded["act3_render_contract"]
        assert "1 constat formel porté dans l'acte" in motif
        assert "1 constat formel compté, non porté (relevé du cadre : 1)" in motif

    def test_when_nothing_can_be_carried_the_act_is_the_prose(self) -> None:
        result = _run(_bipolar_state([["arg_7", "arg_8"]]))
        assert _HEADING not in result.narrative
        assert "Compte du récit" not in result.narrative
        motif = result.degraded["act3_render_contract"]
        assert "porté dans l'acte" not in motif
        assert "1 constat formel compté, non porté (relevé du cadre : 1)" in motif

    def test_the_section_adds_no_hit_to_the_act(self) -> None:
        result = _run(_two_lens_state())
        before = result.narrative[: result.narrative.index(_HEADING)]
        assert _hits(result.narrative) == _hits(before)

    def test_the_act_still_passes_the_gate(self) -> None:
        result = _run(_two_lens_state())
        assert "act3_conclusion_gate" not in result.degraded


class TestAStatementTheActItselfRefuses:
    """Alone the statement is clean; beside the act it names a second
    population under one syntagme (#2037) — the act's gate moves, so the
    statement is counted, not carried."""

    _STATEMENT = (
        "l'appui repose sur 3 arguments extraits de la première partie du discours"
    )

    def _reading(self, narrative: str) -> Tuple[List[Tuple[str, str]], Any]:
        from argumentation_analysis.reporting.restitution.act3_render_contract import (
            read_act3_render_contract,
            uncounted_section_reading,
        )

        evidence = SimpleNamespace(
            structured_findings=[
                SimpleNamespace(
                    capability="bipolar_argumentation",
                    label=_BIPOLAR_NAME,
                    statement=self._STATEMENT,
                )
            ]
        )
        return uncounted_section_reading(
            read_act3_render_contract(narrative, evidence), evidence, narrative
        )

    def test_two_populations_under_one_syntagme_never_meet(self) -> None:
        carried, refused = self._reading("Le récit compte 9 arguments extraits ici.")
        assert carried == []
        assert refused == {"garde de l'acte": 1}

    def test_the_same_statement_enters_an_act_with_no_other_population(self) -> None:
        carried, refused = self._reading("Le récit pèse chaque argument un à un.")
        assert carried == [(_BIPOLAR_NAME, self._STATEMENT)]
        assert refused == {}


class TestARefusedStatementIsCountedUnderItsClass:
    """The motif names why the gate refused a statement. The gate words a
    single raw id and several differently — « identifiant interne brut »,
    « 3 identifiants internes bruts » — and the c23a replay read the second
    form under the wrong class: both are one class."""

    def _refused(self, statement: str) -> Any:
        from argumentation_analysis.reporting.restitution.act3_render_contract import (
            read_act3_render_contract,
            uncounted_section_reading,
        )

        evidence = SimpleNamespace(
            structured_findings=[
                SimpleNamespace(
                    capability="bipolar_argumentation",
                    label=_BIPOLAR_NAME,
                    statement=statement,
                )
            ]
        )
        _carried, refused = uncounted_section_reading(
            read_act3_render_contract(_WOVEN_CONCLUSION, evidence),
            evidence,
            _WOVEN_CONCLUSION,
        )
        return refused

    @pytest.mark.parametrize(
        "statement",
        [
            "« arg_7 » appuie « un_appui ».",
            "« arg_7 » appuie « arg_8 ».",
            "« arg_7 », « arg_8 » et « arg_9 » forment un cycle.",
        ],
    )
    def test_one_raw_id_or_several_is_one_class(self, statement: str) -> None:
        assert self._refused(statement) == {"identifiants internes": 1}

    def test_a_machinery_signature_is_counted_as_notation(self) -> None:
        statement = (
            "La révision la plus longue va de la thèse initiale → hypothèse révisée."
        )
        assert self._refused(statement) == {"notations techniques": 1}

    def test_any_other_reason_is_counted_as_technical(self) -> None:
        statement = "La thèse centrale est enregistrée sous premises_list."
        assert self._refused(statement) == {"éléments techniques": 1}

    def test_a_statement_the_gate_admits_is_refused_by_no_class(self) -> None:
        assert self._refused("« un appui » appuie « une riposte »") == {}


class TestTheSectionNeverJudgesTheProse:
    """A deterministic sentence must not mask a distortion of the writer: the
    prose stays as written, the measured statement stands beside it."""

    _DISTORTING = (
        _WOVEN_CONCLUSION
        + "\n\nLa cohérence interne du propos est solide : chaque thèse trouve "
        "plusieurs appuis distincts."
    )

    def test_a_distorting_prose_stays_beside_the_measured_statement(self) -> None:
        result = _run(_supported_state(), self._DISTORTING)
        head, _, section = result.narrative.partition(_HEADING)
        assert self._DISTORTING in head
        assert _SUPPORT_READ in section

    def test_nothing_in_the_section_tells_what_the_prose_did(self) -> None:
        result = _run(_mixed_state())
        section = _section(result.narrative)
        for word in (
            "non repris",
            "non traité",
            "laissé",
            "laissés",
            "ignor",
            "oubli",
            "néglig",
            "rédacteur",
        ):
            assert word not in section, word

    def test_the_motif_carries_counts_never_a_statement(self) -> None:
        result = _run(_mixed_state())
        motif = result.degraded["act3_render_contract"]
        assert motif.startswith("Acte III : ")
        assert motif.endswith("(#3560)")
        assert "arg_7" not in motif
        assert "derivation" not in motif


class TestTheContractOf3843StillHolds:
    def test_a_writer_that_counted_gets_no_section(self) -> None:
        result = _run(
            _two_lens_state(),
            _WOVEN_CONCLUSION
            + "\n\n1 constat des relations de soutien entre arguments non repris "
            "sur 1 et 1 constat de l'argumentation défaisable non repris sur 1.",
        )
        assert _HEADING not in result.narrative
        assert "act3_render_contract" not in result.degraded

    def test_only_the_silent_lens_is_carried(self) -> None:
        result = _run(
            _two_lens_state(),
            _WOVEN_CONCLUSION
            + "\n\n1 constat des relations de soutien entre arguments non repris sur 1.",
        )
        section = _section(result.narrative)
        assert f"- **{_ASPIC_NAME}** — " in section
        assert f"- **{_BIPOLAR_NAME}**" not in section


class TestApplyingTheContractTwice:
    def test_the_act_is_returned_unchanged(self) -> None:
        evidence = build_act3_evidence(_two_lens_state())
        once, motif = apply_act3_render_contract(_WOVEN_CONCLUSION, evidence)
        twice, motif_again = apply_act3_render_contract(once, evidence)
        assert once.count(_HEADING) == 1
        assert twice == once
        assert motif_again == motif


class TestAnActRecordedBefore4115:
    """The recorded acts carry the count line, the lead and the note. Read
    again, the contract recognises all three as its own."""

    def _former(self) -> str:
        return (
            f"{_WOVEN_CONCLUSION}\n{_TWO_LENS_COUNT_LINE}\n\n{_HEADING}\n\n"
            f"{_FORMER_LEAD}\n\n- **{_ASPIC_NAME}** — un énoncé d'alors.\n\n"
            "(1 constat sur 2 n'est pas recopié : tel qu'il est formulé, "
            "il ne se lit pas en prose ; il vit en annexe.)"
        )

    def test_it_reads_as_the_live_act(self) -> None:
        evidence = build_act3_evidence(_two_lens_state())
        live, motif = apply_act3_render_contract(_WOVEN_CONCLUSION, evidence)
        again, motif_again = apply_act3_render_contract(self._former(), evidence)
        assert again == live
        assert motif_again == motif

    def test_a_heading_of_the_writer_s_own_is_never_cut(self) -> None:
        from argumentation_analysis.reporting.restitution.act3_render_contract import (
            act3_prose_of,
        )

        evidence = build_act3_evidence(_two_lens_state())
        own = f"{_WOVEN_CONCLUSION}\n\n{_HEADING}\n\nLe rédacteur parle ici."
        assert act3_prose_of(own, evidence) == own


class TestTheProducersOwnWords:
    def test_the_heading_is_gate_clean(self) -> None:
        gate = readability_gate.ReadabilityGate()
        assert gate.check_body(_HEADING).reasons == []

    def test_no_carried_statement_means_no_section(self) -> None:
        from argumentation_analysis.reporting.restitution.act3_render_contract import (
            render_act3_uncounted_section,
        )

        assert render_act3_uncounted_section([]) == ""
