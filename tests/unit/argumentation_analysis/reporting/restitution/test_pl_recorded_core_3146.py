"""#3146/#4207 — recorded cores are translation limits, not act findings."""

from types import SimpleNamespace

import pytest

from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_evidence,
    build_act2_prompt,
)
from argumentation_analysis.reporting.restitution.reading_record import (
    build_reading_record,
    format_reader_bounds_passage,
)
from argumentation_analysis.reporting.restitution.specialist_roles import (
    ROLE_DECISIF,
    classify_specialist_roles,
)


@pytest.mark.parametrize(
    "record",
    [
        {
            "satisfiable": False,
            "formulas": ["!q_decoy", "q_decoy", "! p_core", "p_core"],
            "consistency_cause": {
                "mus": True,
                "core": {"indices": [2, 3]},
                "pairs": [{"sources": [["arg_53", "arg_65"], []]}],
            },
        },
        {"satisfiable": False, "formulas": ["! p_unit", "p_unit"]},
        {
            "satisfiable": False,
            "formulas": ["first_standing_claim", "! spaced_atom", "spaced_atom"],
        },
        {
            "satisfiable": False,
            "formulas": [
                "alliance_holds & trade_open",
                "!alliance_holds || !trade_open",
            ],
        },
        {
            "satisfiable": False,
            "formulas": [
                "alliance_holds & trade_open",
                "!alliance_holds || !trade_open",
            ],
            "consistency_cause": {
                "mus": False,
                "core": {"indices": [0, 1]},
                "pairs": [{"sources": [["arg_7"], []]}],
            },
        },
    ],
)
def test_recorded_or_unlocalised_conflict_stays_in_reading_bounds(record):
    state = SimpleNamespace(
        propositional_analysis_results=[record],
        fol_analysis_results=[],
        modal_analysis_results=[],
        identified_arguments={},
        identified_fallacies={},
        argument_quality_scores={},
    )
    evidence = build_act2_evidence(state)
    assert not [f for f in evidence.formal_findings if f.kind == "pl"]
    assert not [a for a in classify_specialist_roles(state) if a.role == ROLE_DECISIF]
    prompt = build_act2_prompt(evidence)
    assert "p core" not in prompt and "q decoy" not in prompt
    assert "arg_53" not in prompt and "arg_65" not in prompt and "arg_7" not in prompt
    bounds = format_reader_bounds_passage(build_reading_record(state))
    assert bounds.count("Nos traductions en logique contiennent") == 1
    assert "C'est une limite de notre traduction" in bounds
