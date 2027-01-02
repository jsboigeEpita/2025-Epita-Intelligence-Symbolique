"""#1914/#4207 — only consistent translations reach the formal anchor."""

from types import SimpleNamespace

import pytest

from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    Act2Evidence,
    FormalFinding,
    _collect_formal_findings,
    build_act2_evidence,
    build_act2_prompt,
)
from argumentation_analysis.reporting.restitution.formal_derivation import (
    read_tested_content,
)
from argumentation_analysis.reporting.restitution.reading_record import (
    build_reading_record,
    format_reader_bounds_passage,
)
from argumentation_analysis.reporting.restitution.specialist_roles import (
    ROLE_DECISIF,
    classify_specialist_roles,
)


def _verdict(record):
    value = record.get("satisfiable")
    return value if isinstance(value, bool) else None


def _state(modal):
    return SimpleNamespace(
        propositional_analysis_results=[],
        fol_analysis_results=[],
        modal_analysis_results=modal,
        identified_arguments={},
        identified_fallacies={},
        argument_quality_scores={},
    )


def test_verified_atoms_are_readable_bounded_and_counted():
    record = {
        "satisfiable": True,
        "formulas": [
            "a_first_atom",
            "b_second_atom",
            "c_third_atom",
            "d_fourth_atom",
            "e_fifth_atom",
        ],
    }
    result = read_tested_content([record], _verdict)
    assert "a first atom" in result
    assert "(+2 autres formules)" in result


def test_long_atom_is_bounded():
    result = read_tested_content(
        [{"satisfiable": True, "formulas": ["x" * 200]}], _verdict
    )
    assert result is not None and len(result) < 100


def test_placeholders_never_become_tested_content():
    result = read_tested_content(
        [
            {
                "satisfiable": True,
                "formulas": [
                    "CL(0 conditionals): no clause",
                    "DL: Knowledge base is consistent.",
                    "QBF: Title https://example.test/x",
                ],
            }
        ],
        _verdict,
    )
    assert result is None


def test_contradictory_record_never_selects_a_formula():
    records = [
        {"satisfiable": True, "formulas": ["verified_atom"]},
        {"satisfiable": False, "formulas": ["refuted_atom", "!refuted_atom"]},
    ]
    result = read_tested_content(records, _verdict)
    assert "verified atom" in result
    assert "refuted atom" not in result


@pytest.mark.parametrize(
    "formulas",
    [
        ["device_is_broken", "!device_is_broken"],
        ["first_standing_claim", "p", "!p"],
        ["alliance_holds & trade_open", "!alliance_holds || !trade_open"],
        ["DL: Knowledge base is consistent."],
    ],
)
def test_modal_contradiction_is_only_in_reading_bounds(formulas):
    # #4301 — a modal result is only a modal result when its base holds a
    # modal operator; the contradiction is then read in the modal register.
    state = _state([{"valid": False, "formulas": ["<>(device_is_broken)", *formulas]}])
    assert not [f for f in _collect_formal_findings(state) if f.kind == "modal"]
    assert not [r for r in classify_specialist_roles(state) if r.role == ROLE_DECISIF]
    bounds = format_reader_bounds_passage(build_reading_record(state))
    assert bounds.count("Nos traductions en logique contiennent") == 1
    assert "C'est une limite de notre traduction" in bounds


def test_verified_modal_finding_carries_tested_content():
    finding = next(
        f
        for f in _collect_formal_findings(
            _state(
                [
                    {
                        "valid": True,
                        "formulas": ["device_is_broken", "<>(device_is_broken)"],
                    }
                ]
            )
        )
        if f.kind == "modal"
    )
    assert "device is broken" in finding.tested


def test_verified_placeholder_finding_has_no_tested_content():
    # #4301 — a modal base must hold a modal operator to be a modal result at
    # all; the placeholder keeps its « KB » shape, which the placeholder
    # detector recognises, and still carries the operator.
    finding = next(
        f
        for f in _collect_formal_findings(
            _state([{"valid": True, "formulas": ["KB []p"]}])
        )
        if f.kind == "modal"
    )
    assert finding.tested is None


def test_a_result_that_separates_nothing_stays_out_of_the_prompt():
    """#4322 — consistent theories say nothing of one passage against another.
    The record keeps what was tested, or that it has none; the writer receives
    neither the line nor the order that governs it."""
    state = _state(
        [{"valid": True, "formulas": ["device_is_broken", "<>(device_is_broken)"]}]
    )
    state.fol_analysis_results = [
        {"formulas": ["DL: Knowledge base is consistent."], "consistent": True}
    ]
    evidence = build_act2_evidence(state)
    tested = {f.kind: f.tested for f in evidence.formal_findings}
    assert "device is broken" in tested["modal"]
    assert tested["fol"] is None
    prompt = build_act2_prompt(evidence)
    for words in ("testé", "TESTÉ", "TENUE FORMELLE", "device is broken"):
        assert words not in prompt, words


def test_a_result_that_separates_brings_the_derivation_contract():
    evidence = Act2Evidence(
        formal_findings=[
            FormalFinding("dung", "un argument rejeté", "graphe témoin", separates=True)
        ]
    )
    prompt = build_act2_prompt(evidence)
    assert "TENUE FORMELLE" in prompt
    assert "CE QUI A ÉTÉ TESTÉ" in prompt
    assert "CE QUI A ÉTÉ ÉTABLI" in prompt
    assert "CE QUE ÇA CHANGE" in prompt
    assert "INTERDIT de lui inventer" in prompt
