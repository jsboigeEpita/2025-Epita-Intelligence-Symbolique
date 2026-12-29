"""#3199/#4207 — translations do not earn roles, sourced Dung quotes do."""

from types import SimpleNamespace

import pytest

from argumentation_analysis.reporting.restitution.reading_record import (
    build_reading_record,
    format_reader_bounds_passage,
)
from argumentation_analysis.reporting.restitution.specialist_roles import (
    ROLE_DECISIF,
    _STATEMENT_CAP,
    classify_specialist_roles,
)


def _state(pl=(), fol=(), modal=()):
    return SimpleNamespace(
        identified_arguments={},
        identified_fallacies={},
        argument_quality_scores={},
        dung_frameworks={},
        propositional_analysis_results=list(pl),
        fol_analysis_results=list(fol),
        modal_analysis_results=list(modal),
    )


@pytest.mark.parametrize(
    "cause",
    [
        None,
        "unattributed_side",
        "batch_attribution",
        "undetermined",
        "between_sources",
        "between_voices",
        "self_contradiction",
    ],
)
@pytest.mark.parametrize("axis", ["pl", "fol"])
def test_contradictory_translation_has_no_role_or_cause(axis, cause):
    record = {"formulas": ["p", "!p"], "consistency_cause": {"cause": cause}}
    record["satisfiable" if axis == "pl" else "consistent"] = False
    state = _state(**{axis: [record]})
    roles = classify_specialist_roles(state)
    assert not [r for r in roles if r.role == ROLE_DECISIF]
    assert not any(
        "établit que ce contenu testé ne tient pas" in r.statement for r in roles
    )
    assert not any(str(cause) in r.statement for r in roles)
    bounds = format_reader_bounds_passage(build_reading_record(state))
    assert bounds.count("Nos traductions en logique contiennent") == 1
    assert "C'est une limite de notre traduction" in bounds


@pytest.mark.parametrize(
    "formulas",
    [
        ["p", "! p"],
        ["a" * 70, "! " + "a" * 70],
        [
            "proposition_sans_unite_source_du_lot_de_traduction_aa",
            "! proposition_sans_unite_source_du_lot_de_traduction_aa",
        ],
    ],
)
def test_modal_contradiction_has_no_role_but_is_counted(formulas):
    # #4301 — a modal result is only a modal result when its base holds a
    # modal operator; the contradiction is then read in the modal register.
    state = _state(modal=[{"valid": False, "formulas": ["<>(p)", *formulas]}])
    assert not [r for r in classify_specialist_roles(state) if r.role == ROLE_DECISIF]
    bounds = format_reader_bounds_passage(build_reading_record(state))
    assert bounds.count("Nos traductions en logique contiennent") == 1
    assert "C'est une limite de notre traduction" in bounds


def test_short_sourced_dung_opposition_keeps_both_quotes():
    state = _state()
    state.identified_arguments = {"arg_1": "these A", "arg_2": "these B"}
    state.raw_text = "these A these B"
    state.argument_provenance = {
        "arg_1": {"source_quote": "these A"},
        "arg_2": {"source_quote": "these B"},
    }
    state.dung_frameworks = {
        "fw": {
            "name": "verification_grounded",
            "arguments": ["arg_1", "arg_2"],
            "attacks": [["arg_2", "arg_1"]],
            "extensions": {"all_members": ["arg_2"]},
        }
    }
    statement = next(
        r.statement for r in classify_specialist_roles(state) if r.role == ROLE_DECISIF
    )
    assert "« these A »" in statement and "« these B »" in statement
    assert len(statement) <= _STATEMENT_CAP


def test_sourced_dung_opposition_keeps_long_quotes_balanced():
    first = "A" * 52
    second = "B" * 52
    state = _state()
    state.identified_arguments = {"arg_1": first, "arg_2": second}
    state.raw_text = first + " " + second
    state.argument_provenance = {
        "arg_1": {"source_quote": first},
        "arg_2": {"source_quote": second},
    }
    state.dung_frameworks = {
        "fw": {
            "name": "verification_grounded",
            "arguments": ["arg_1", "arg_2"],
            "attacks": [["arg_2", "arg_1"]],
            "extensions": {"all_members": ["arg_2"]},
        }
    }
    statement = next(
        r.statement for r in classify_specialist_roles(state) if r.role == ROLE_DECISIF
    )
    assert f"« {first} »" in statement and f"« {second} »" in statement
    assert statement.count("«") == statement.count("»") == 2
    assert "…." not in statement
    assert len(statement) <= _STATEMENT_CAP
