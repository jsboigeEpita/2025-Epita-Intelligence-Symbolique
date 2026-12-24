from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_evidence,
    build_act2_prompt,
)
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    _collect_weak_points,
    build_act3_evidence,
    build_act3_prompt,
)
from argumentation_analysis.reporting.restitution.native_dung import (
    decode_native_dung,
    sourced_rejection_attacks,
)
from argumentation_analysis.reporting.restitution.specialist_roles import (
    classify_specialist_roles,
)


def _state(quoted=True):
    first = "The gate should stay open."
    second = "The gate must be closed."
    state = UnifiedAnalysisState(first + " " + second)
    target = state.add_argument(first, producer="llm_extract", source_quote=first)
    attacker = state.add_argument(
        second, producer="llm_extract", source_quote=second if quoted else None
    )
    state.dung_frameworks = {
        "fw": {
            "name": "verification_grounded",
            "arguments": [target, attacker],
            "attacks": [[attacker, target]],
            "extensions": {"all_members": [attacker]},
        }
    }
    return state, target, second


def test_attacker_quote_reaches_both_writer_evidence_paths():
    state, target, quote = _state()
    assert sourced_rejection_attacks(state)[target][1] == quote
    prompt = build_act2_prompt(build_act2_evidence(state))
    assert f"« {quote} »" in prompt
    assert "l'analyse met ces deux passages en opposition" in prompt
    assert "The gate should stay open." in prompt
    points = _collect_weak_points(
        {}, decode_native_dung(state).rejected_by_arg, 0, 0, state=state
    )
    assert len(points) == 1 and quote in points[0].detail
    assert points[0].label == "l'analyse met ces deux passages en opposition"
    assert "The gate should stay open." in points[0].detail
    assert f"« {quote} »" in build_act3_prompt(build_act3_evidence(state))
    roles = [
        role for role in classify_specialist_roles(state) if quote in role.statement
    ]
    assert roles and "The gate should stay open." in roles[0].statement
    assert target not in roles[0].statement


def test_unquoted_attacker_never_reaches_writers_as_a_rejection():
    state, target, _ = _state(quoted=False)
    assert target in decode_native_dung(state).rejected_by_arg
    assert sourced_rejection_attacks(state) == {}
    assert not any(
        "Dung" in role.statement for role in classify_specialist_roles(state)
    )
    prompt = build_act2_prompt(build_act2_evidence(state))
    assert "Tenue formelle : le graphe de Dung" not in prompt
    assert "Graphe de Dung : le texte oppose" not in prompt
    assert not _collect_weak_points(
        {}, decode_native_dung(state).rejected_by_arg, 0, 0, state=state
    )


def test_unquoted_target_never_reaches_writers_as_a_rejection():
    state, target, _ = _state()
    state.argument_provenance[target].pop("source_quote")
    assert target in decode_native_dung(state).rejected_by_arg
    assert sourced_rejection_attacks(state) == {}
    assert not any(
        "Dung" in role.statement for role in classify_specialist_roles(state)
    )
    assert not _collect_weak_points(
        {}, decode_native_dung(state).rejected_by_arg, 0, 0, state=state
    )
