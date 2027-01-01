# -*- coding: utf-8 -*-
"""The DeLP lens joins the named convergence (#3906).

Measured on c24, free: DeLP is latent on 9 of 10 documents under l6 — present,
deciding at least one query, credited by no pass — and it was the one formal
lens the convergence resolver (#3884) did not read, on the premise that « its
answers name no unit ». Since #3855 the derivation joins each program line to
the units it came from, so the premise no longer holds.

The witnesses run on recorded-shape states, with no JVM and no model:

* a decided query whose head-unified line joins a passage two other lenses
  name makes ONE convergence that names DeLP — on the pre-#3906 code the same
  state makes none (two lenses);
* the roles follow the answer: the warranted literal's lines carry
  (``porteur``), its complement's lines are overturned (``fragile``), ``NO``
  swaps them, ``UNDECIDED`` leaves both ``fragile``, ``UNKNOWN`` says nothing;
* an ambiguous join names no passage;
* the program line is looked up by its RAW index, blank lines included;
* the assembled act receives the sentence after the writer, and the writer's
  prompt is the same bytes with or without the DeLP lens;
* the phases the lens reads are declared upstream of the act.

The content of every passage here is invented: no corpus text.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any, Dict, List

import pytest

from argumentation_analysis.reporting.restitution import act2_narrative_plugin as act2
from argumentation_analysis.reporting.restitution import lens_convergence as lc
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_evidence,
    build_act2_narrative,
    build_act2_prompt,
)
from argumentation_analysis.reporting.restitution.readability_gate import (
    ReadabilityGate,
)
from argumentation_analysis.reporting.restitution.reader_vocabulary_check import (
    check_reader_vocabulary,
)


def _row(discriminates: int, credited: int = 0) -> Dict[str, int]:
    return {
        "present": 3,
        "discriminates": discriminates,
        "credited_passes": credited,
        "consistent_only": 0,
        "unread": 0,
    }


#: A synthetic ledger: every lens discriminates, none is coverage. DeLP is
#: latent (discriminates, never credited), as c24 measured it.
LEDGER: Dict[str, Any] = {
    "about": "synthetic ledger for the #3906 witnesses",
    "tags": {
        "cXX": {
            "lX": {
                "documents": 3,
                "lenses": {
                    "bipolar": _row(2),
                    "jtms": _row(1),
                    "aspic": _row(1),
                    "delp": _row(2),
                    "dung": _row(2, credited=4),
                    "fallacy": _row(3, credited=6),
                },
            }
        }
    },
}

# Invented document: a herd crosses a clearing, a keeper counts, the
# villagers dispute the count.
DOC = (
    "La harde traverse la clairière au petit matin, et le garde note chaque "
    "empreinte sur le registre communal avant que la cloche ne sonne. "
    "Les villageois contestent le compte du garde.\n\n"
    "Un second paragraphe parle de la fontaine et de son eau tiède."
)
PASSAGE = (
    "La harde traverse la clairière au petit matin, et le garde note chaque "
    "empreinte sur le registre communal avant que la cloche ne sonne. "
    "Les villageois contestent le compte du garde."
)
QUOTE_1 = "le garde note chaque empreinte sur le registre communal"
QUOTE_2 = "les villageois contestent le compte"

#: The translator's program, one line per entry; the sources are aligned on
#: the RAW lines (#3845).
PROGRAM = [
    "compte_juste(registre) -< note(garde).",
    "note(garde).",
    "~compte_juste(registre) -< conteste(villageois).",
    "conteste(villageois).",
]
SOURCES: List[List[str]] = [["arg1"], ["arg1"], ["arg2"], ["arg2"]]


def _routes() -> Dict[str, Any]:
    return lc.credit_routes(LEDGER)


def _delp_record(
    answer: str = "YES",
    query: str = "compte_juste(registre)",
    program: List[str] = PROGRAM,
    sources: List[List[str]] = SOURCES,
    quote_2: str = QUOTE_2,
) -> Dict[str, Any]:
    """The formal synthesis's phase results, as a recorded state carries them."""
    return {
        "formal_synthesis_reports": [
            {
                "phase_results": {
                    "extract": {
                        "arguments": [
                            {"text": "le registre est tenu", "source_quote": QUOTE_1},
                            {"text": "le compte est contesté", "source_quote": quote_2},
                        ]
                    },
                    "delp_reasoning": {
                        "program": "\n".join(program),
                        "program_sources": sources,
                        "query_results": [{"query": query, "answer": answer}],
                    },
                }
            }
        ]
    }


def _state(*, delp: bool = True, **delp_kwargs: Any) -> Dict[str, Any]:
    """Two units with their provenance quotes; bipolar and a sophisme on arg_1."""
    state: Dict[str, Any] = {
        "raw_text": DOC,
        "identified_arguments": {
            "arg_1": PASSAGE,
            "arg_2": "Les villageois contestent le compte du garde.",
            "arg_3": "Le registre se remplit chaque matin.",
        },
        "argument_provenance": {
            "arg_1": {"producer": "llm_extract", "source_quote": QUOTE_1},
            "arg_2": {"producer": "llm_extract", "source_quote": QUOTE_2},
        },
        "bipolar_results": [
            {
                "id": "b1",
                "arguments": ["arg_1", "arg_2", "arg_3"],
                "supports": [["arg_1", "arg_2"], ["arg_1", "arg_3"]],
                "support_cycles": [],
                "articulation_points": [],
            }
        ],
        "identified_fallacies": {
            "fallacy_1": {
                "type": "Ad hominem",
                "justification": "une justification",
                "family": "Attaque",
                "detection_paths": ["path"],
                "move_author": "speaker",
                "target_argument_id": "arg_1",
            }
        },
    }
    if delp:
        state.update(_delp_record(**delp_kwargs))
    return state


def test_delp_dung_and_fallacy_produce_three_independent_records() -> None:
    state = _state()
    state["bipolar_results"] = []
    state["dung_frameworks"] = {
        "f": {
            "name": "verification_grounded",
            "arguments": ["arg_1", "arg_2"],
            "attacks": [["arg_2", "arg_1"]],
            "extensions": {"all_members": ["arg_2"]},
        }
    }
    signals = lc.lens_signals(state)
    found = lc.resolve_convergences(state, _routes(), signals=signals)
    assert len(found) == 1
    assert set(found[0].lenses) == {lc.LENS_DELP, lc.LENS_DUNG, lc.LENS_FALLACY}
    table, _ = lc.lens_record_table({"arg_1": list(found[0].signals)})
    assert len(table) == 3


def test_delp_verdict_record_keeps_query_without_polarity() -> None:
    positive = lc._delp_signals(_state(), {"arg_1", "arg_2", "arg_3"})
    negative = lc._delp_signals(
        _state(query="~compte_juste(registre)"), {"arg_1", "arg_2", "arg_3"}
    )
    expected = (("delp:compte_juste(registre)", "unit:arg_1", "verdict"),)
    assert positive["arg_1"][0].records == expected
    assert negative["arg_1"][0].records == expected
    both_camps = lc._delp_signals(
        _state(sources=[["arg1"]] * 4),
        {"arg_1", "arg_2", "arg_3"},
    )
    assert both_camps["arg_1"][0].records == expected


def _delp(state: Any) -> Dict[str, Any]:
    """The DeLP signals of a state, by unit."""
    return {
        unit: signal
        for unit, signals in lc.lens_signals(state).items()
        for signal in signals
        if signal.lens == lc.LENS_DELP
    }


# --- the convergence ---------------------------------------------------------


def test_a_decided_query_lands_delp_in_a_convergence() -> None:
    found = lc.resolve_convergences(_state(), _routes())
    assert [item.unit_id for item in found] == ["arg_1"]
    assert found[0].lenses == (lc.LENS_BIPOLAR, lc.LENS_DELP, lc.LENS_FALLACY)


def test_without_the_derivation_the_same_passage_has_two_lenses() -> None:
    """The control: the convergence above is DeLP's, not the fixture's."""
    assert lc.resolve_convergences(_state(delp=False), _routes()) == []


def test_the_warranted_literal_s_lines_carry_and_its_complement_s_fall() -> None:
    signals = _delp(_state())
    assert signals["arg_1"].roles == (lc.ROLE_PORTEUR,)
    assert signals["arg_1"].kind == lc.DELP_WARRANTED
    assert signals["arg_2"].roles == (lc.ROLE_FRAGILE,)
    assert signals["arg_2"].kind == lc.DELP_DEFEATED


def test_no_swaps_the_camps() -> None:
    signals = _delp(_state(answer="NO"))
    assert signals["arg_1"].roles == (lc.ROLE_FRAGILE,)
    assert signals["arg_1"].kind == lc.DELP_DEFEATED
    assert signals["arg_2"].roles == (lc.ROLE_PORTEUR,)
    assert signals["arg_2"].kind == lc.DELP_WARRANTED


def test_undecided_leaves_both_camps_fragile() -> None:
    signals = _delp(_state(answer="UNDECIDED"))
    assert signals["arg_1"].roles == (lc.ROLE_FRAGILE,)
    assert signals["arg_2"].roles == (lc.ROLE_FRAGILE,)
    assert {signal.kind for signal in signals.values()} == {lc.DELP_UNDECIDED}


def test_unknown_decides_nothing() -> None:
    assert _delp(_state(answer="UNKNOWN")) == {}


def test_a_query_no_head_unifies_with_names_nothing() -> None:
    assert _delp(_state(query="autre_chose(registre)")) == {}


def test_a_variable_argument_unifies() -> None:
    signals = _delp(_state(query="compte_juste(X)"))
    assert signals["arg_1"].kind == lc.DELP_WARRANTED


def test_an_ambiguous_join_names_no_passage() -> None:
    """Both units carry the same provenance quote: the line's source rejoins
    two units, the stricter join calls it ``partial_join``, and no passage is
    named — the text join would have attached it to both."""
    state = _state()
    state["argument_provenance"]["arg_2"]["source_quote"] = QUOTE_1
    signals = _delp(state)
    assert "arg_1" not in signals
    assert "arg_2" not in signals


def test_the_line_is_looked_up_by_its_raw_index() -> None:
    """A blank line sits before the rule: the sources are aligned on the RAW
    lines, so a reader that indexed a stripped list would miss the rule."""
    program = ["note(garde).", ""] + PROGRAM[:1] + PROGRAM[2:]
    sources: List[List[str]] = [["arg2"], [], ["arg1"], [], ["arg2"]]
    signals = _delp(_state(program=program, sources=sources))
    assert signals["arg_1"].kind == lc.DELP_WARRANTED
    assert "arg_2" not in signals


def test_a_query_nothing_opposes_names_no_passage() -> None:
    """#4377: one side only, so the verdict could not have been otherwise —
    the rule against is missing, or its condition is never met."""
    assert _delp(_state(program=PROGRAM[:2], sources=SOURCES[:2])) == {}
    assert _delp(_state(program=PROGRAM[:3], sources=SOURCES[:3])) == {}


def test_a_passage_in_both_camps_is_mixed() -> None:
    program = PROGRAM + ["~compte_juste(registre) -< note(garde)."]
    sources = SOURCES + [["arg1"]]
    signal = _delp(_state(program=program, sources=sources))["arg_1"]
    assert signal.roles == (lc.ROLE_PORTEUR, lc.ROLE_FRAGILE)
    assert signal.kind == lc.DELP_MIXED


@pytest.mark.parametrize(
    "line",
    [
        "compte_juste(registre).",
        "compte_juste(registre) <- note(garde).",
        "~compte_juste(registre).",
    ],
    ids=["fact", "strict_rule", "complement_fact"],
)
def test_a_query_strict_knowledge_decides_names_no_passage(line: str) -> None:
    """The query's literal, or its complement, heads a strict line: it is
    warranted by construction and no defeasible argument forms against it, so
    the dialectic weighed nothing, in either camp. On c24 a strict fact, drawn
    by the translator from the very passage that denies it, made a convergence
    both judge families credited."""
    program = PROGRAM + [line]
    sources = SOURCES + [["arg1"]]
    assert _delp(_state(program=program, sources=sources)) == {}


def test_a_strict_line_on_another_literal_blocks_nothing() -> None:
    """The fixture's own fact (``note(garde).``) heads another predicate: the
    query stays the dialectic's, and both camps still speak."""
    assert "note(garde)." in PROGRAM
    assert set(_delp(_state())) == {"arg_1", "arg_2"}


def test_the_state_object_reads_the_same() -> None:
    """The orchestrator hands the act a state OBJECT, not a mapping."""
    state = SimpleNamespace(**_state())
    assert _delp(state)["arg_1"].kind == lc.DELP_WARRANTED
    found = lc.resolve_convergences(state, _routes())
    assert found and lc.LENS_DELP in found[0].lenses


# --- the sentence ------------------------------------------------------------


def test_the_sentence_names_delp_and_passes_the_reading_guards() -> None:
    convergence = lc.resolve_convergences(_state(), _routes())[0]
    sentence = lc.render_convergence_sentence(convergence, PASSAGE[:60])
    assert "la logique défaisable (DeLP) y trouve une règle" in sentence
    assert not ReadabilityGate().check_body(sentence).reasons
    assert not check_reader_vocabulary(sentence).reasons


@pytest.mark.parametrize("kind", sorted(lc._DELP_READINGS))
def test_every_delp_reading_passes_the_reading_guards(kind: str) -> None:
    signal = lc.LensSignal(
        lens=lc.LENS_DELP, roles=(lc.ROLE_FRAGILE,), detail="", kind=kind
    )
    convergence = lc.NamedConvergence(
        unit_id="arg_1",
        signals=(signal,),
        load_bearing=False,
        fragile=True,
        figure=lc.FIGURE_CRACKED,
    )
    sentence = lc.render_convergence_sentence(convergence, PASSAGE[:60])
    assert lc._DELP_READINGS[kind] in sentence
    assert not ReadabilityGate().check_body(sentence).reasons
    assert not check_reader_vocabulary(sentence).reasons


def test_the_delp_name_is_never_credited_to_aspic() -> None:
    """« argumentation défaisable » is ASPIC+'s stem in the credit tracer
    (#3885): a DeLP sentence named that way would be credited to ASPIC+."""
    from scripts.panel import _common as panel_common
    from scripts.panel.credit_items import _PATTERNS

    for name in (lc.LENS_NAMES_FR[lc.LENS_DELP], lc.LENS_WITH_ARTICLE_FR[lc.LENS_DELP]):
        normalised = panel_common.normalized(name)[0]
        assert any(p.search(normalised) for p in _PATTERNS[lc.LENS_DELP]), name
        assert not any(p.search(normalised) for p in _PATTERNS[lc.LENS_ASPIC]), name


def test_six_lenses_are_counted_in_words() -> None:
    assert lc._COUNT_WORDS[len(lc.LENS_ORDER)] == "Six"


# --- the assembled act -------------------------------------------------------

WRITER = (
    "## Le mouvement soutiens\n\n"
    "Un battement qui ne désigne rien de ce passage.\n\n"
    "(Compte du récit : 1 mouvement traité sur 1.)\n"
)


class _Bag:
    """Attribute bag — every restitution reader goes through ``getattr``."""


def _bag(state: Dict[str, Any]) -> _Bag:
    bag = _Bag()
    for key, value in state.items():
        setattr(bag, key, value)
    for key, value in (
        ("argument_quality_scores", {}),
        ("counter_arguments", []),
        ("dung_frameworks", None),
        ("deanonymized", True),
        ("workflow_results", None),
        ("identified_fallacies_families", None),
    ):
        if not hasattr(bag, key):
            setattr(bag, key, value)
    return bag


@pytest.fixture()
def synthetic_ledger(monkeypatch: pytest.MonkeyPatch) -> Dict[str, Any]:
    """The plugin reads the witnesses' own table, not a tracked file."""
    monkeypatch.setattr(
        act2, "load_credit_ledger", lambda *args, **kwargs: LEDGER, raising=False
    )
    return LEDGER


def _run_act(state: Dict[str, Any]) -> Any:
    prompts: List[str] = []

    async def llm(prompt: str) -> str:
        prompts.append(prompt)
        return WRITER

    result = asyncio.run(build_act2_narrative(_bag(state), llm_callable=llm))
    return result, prompts


def test_the_act_receives_the_delp_convergence_after_the_writer(
    synthetic_ledger: Dict[str, Any],
) -> None:
    result, prompts = _run_act(_state())
    assert "la logique défaisable (DeLP) y trouve une règle" in result.narrative
    assert prompts and all("DeLP) y trouve" not in p for p in prompts)


def test_the_writer_s_prompt_is_the_same_bytes_with_or_without_the_lens(
    synthetic_ledger: Dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The graft is the code's, after the writer (#3893): reading DeLP in the
    convergence changes nothing the writer is asked."""
    with_lens = build_act2_prompt(build_act2_evidence(_state()))
    monkeypatch.setattr(lc, "_delp_signals", lambda state, units: {})
    without_lens = build_act2_prompt(build_act2_evidence(_state()))
    assert with_lens == without_lens


# --- the declared reads ------------------------------------------------------


def test_the_phases_the_lens_reads_are_declared_upstream_of_the_act() -> None:
    """The derivation is read from the formal synthesis's phase results. Before
    #3906, DeLP was there, and the synthesis was before Act II, by level order
    only (the #2969 class)."""
    from argumentation_analysis.orchestration.workflows import (
        build_spectacular_workflow,
    )

    workflow = build_spectacular_workflow()
    assert "delp_reasoning" in workflow.get_phase("formal_synthesis").depends_on
    assert "formal_synthesis" in workflow.get_phase("act2_narrative").depends_on


def test_the_tracked_ledger_routes_delp_into_the_convergence() -> None:
    """On the tracked ledger DeLP discriminates, so it is never coverage."""
    routes = lc.credit_routes(lc.load_credit_ledger())
    assert lc.LENS_DELP in routes
    assert routes[lc.LENS_DELP].route != lc.ROUTE_COVERAGE
    assert routes[lc.LENS_DELP].discriminates
