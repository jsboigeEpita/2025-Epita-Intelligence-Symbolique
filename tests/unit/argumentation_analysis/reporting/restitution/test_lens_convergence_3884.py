# -*- coding: utf-8 -*-
"""The named convergence of the discriminating lenses (#3884).

The witnesses here are born-red on the pre-#3884 code. The consumer's
witnesses read the Act II PROMPT, and they red on their own assertion there
(the prompt carried no such block, and the ledger was never read), so the
redness is the act's change and not only a new file's existence.

Two contracts are held:

* a passage three lenses discriminate on reaches the Act II prompt, with each
  lens named — the grid credits a convergence only when three methods are
  named on one point;
* a passage two lenses see carries nothing — the control, so the block never
  inflates a coincidence of instruments into a convergence.

The ledger is read through the loader the plugin calls, so the witnesses do
not depend on a tracked file: they hand the plugin their own table.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

import pytest

from argumentation_analysis.reporting.restitution import act2_narrative_plugin as act2
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_evidence,
    build_act2_prompt,
)

LEDGER = {
    "about": "synthetic ledger for the witnesses",
    "tags": {
        "cXX": {
            "lX": {
                "documents": 3,
                "items_by_act": {"act2": 1},
                "items_by_code": {"S3": 1},
                "lenses": {
                    "bipolar": {
                        "present": 3,
                        "discriminates": 2,
                        "credited_passes": 0,
                        "consistent_only": 0,
                        "unread": 0,
                    },
                    "jtms": {
                        "present": 3,
                        "discriminates": 1,
                        "credited_passes": 0,
                        "consistent_only": 0,
                        "unread": 0,
                    },
                    "aspic": {
                        "present": 3,
                        "discriminates": 1,
                        "credited_passes": 0,
                        "consistent_only": 0,
                        "unread": 0,
                    },
                    "dung": {
                        "present": 3,
                        "discriminates": 2,
                        "credited_passes": 4,
                        "consistent_only": 0,
                        "unread": 0,
                    },
                    "fallacy": {
                        "present": 3,
                        "discriminates": 3,
                        "credited_passes": 6,
                        "consistent_only": 0,
                        "unread": 0,
                    },
                    "modal": {
                        "present": 3,
                        "discriminates": 0,
                        "credited_passes": 3,
                        "consistent_only": 3,
                        "unread": 0,
                    },
                },
                "passes": 4,
                "surplus_items": 9,
                "unnamed_by_code": {"S3": 1},
            }
        }
    },
}


@pytest.fixture()
def lc() -> Any:
    """The resolver module — imported here so the file collects on the
    pre-#3884 code and its witnesses red on their own assertion."""
    from argumentation_analysis.reporting.restitution import lens_convergence

    return lens_convergence


@pytest.fixture()
def synthetic_ledger(monkeypatch: pytest.MonkeyPatch) -> Dict[str, Any]:
    """The plugin reads the witnesses' own table, not a tracked file."""
    monkeypatch.setattr(
        act2, "load_credit_ledger", lambda *args, **kwargs: LEDGER, raising=False
    )
    return LEDGER


def _state(**extra: Any) -> Dict[str, Any]:
    """A minimal state: two units, and no lens but the ones a case adds."""
    state: Dict[str, Any] = {
        "identified_arguments": {"arg_1": "une affirmation", "arg_2": "une autre"},
        "identified_fallacies": {},
    }
    state.update(extra)
    return state


def _bipolar(node: str = "arg_1", dependent: str = "arg_2") -> Dict[str, Any]:
    return {
        "bipolar_results": [
            {
                "id": "b1",
                "arguments": ["arg_1", "arg_2"],
                "supports": [],
                "support_cycles": [],
                "articulation_points": [{"node": node, "dependents": [dependent]}],
            }
        ]
    }


def _jtms(premise: str = "arg_1", falls: str = "arg_2") -> Dict[str, Any]:
    return {
        "jtms_counterfactual_withdrawals": [
            {
                "premise": "une prémisse",
                "premise_unit_id": premise,
                "text": "une phrase",
                "falls": [{"name": "une conclusion", "unit_id": falls, "text": "x"}],
                "rest_stands": True,
            }
        ]
    }


def _aspic(target: str = "arg_1") -> Dict[str, Any]:
    return {
        "aspic_results": [
            {
                "id": "a1",
                "extensions": {},
                "attacks": [],
                "aspic_undercut_decisions": [
                    {
                        "counter_id": "c1",
                        "counter_atom": "une objection",
                        "target_unit": target,
                        "target_rule": "une regle",
                    }
                ],
            }
        ]
    }


def _fallacy(target: str = "arg_1", author: str = "speaker") -> Dict[str, Any]:
    return {
        "identified_fallacies": {
            "fallacy_1": {
                "type": "Ad hominem",
                "justification": "une justification",
                "family": "Attaque",
                "detection_paths": ["path"],
                "move_author": author,
                "target_argument_id": target,
            }
        }
    }


def _dung(target: str = "arg_1", attacker: str = "arg_2") -> Dict[str, Any]:
    """A native Dung frame whose grounded extension rejects ``target``."""
    return {
        "dung_frameworks": {
            "dung_1": {
                "name": "verification_grounded",
                "arguments": [target, attacker],
                "attacks": [[attacker, target]],
                "extensions": {"all_members": [attacker]},
            }
        }
    }


# --- the routes the ledger gives -------------------------------------------


def test_a_never_credited_lens_travels_in_the_convergence(lc: Any) -> None:
    routes = lc.credit_routes(LEDGER)
    assert routes["bipolar"].route == lc.ROUTE_CONVERGENCE
    assert routes["jtms"].route == lc.ROUTE_CONVERGENCE
    assert routes["aspic"].route == lc.ROUTE_CONVERGENCE


def test_a_credited_lens_keeps_its_own_form(lc: Any) -> None:
    routes = lc.credit_routes(LEDGER)
    assert routes["dung"].route == lc.ROUTE_OWN_FORM
    assert routes["fallacy"].route == lc.ROUTE_OWN_FORM


def test_a_lens_that_never_discriminates_is_coverage(lc: Any) -> None:
    routes = lc.credit_routes(LEDGER)
    assert routes["modal"].route == lc.ROUTE_COVERAGE


def test_a_lens_the_panel_never_read_is_coverage(lc: Any) -> None:
    ledger = json.loads(json.dumps(LEDGER))
    ledger["tags"]["cXX"]["lX"]["lenses"]["bipolar"]["unread"] = 3
    routes = lc.credit_routes(ledger)
    assert routes["bipolar"].route == lc.ROUTE_COVERAGE


def test_the_last_cycle_and_family_are_read(lc: Any) -> None:
    ledger = json.loads(json.dumps(LEDGER))
    ledger["tags"]["cYY"] = ledger["tags"]["cXX"]
    routes = lc.credit_routes(ledger)
    assert set(routes) >= {"bipolar", "jtms", "aspic", "dung", "fallacy", "modal"}


# --- the resolver ------------------------------------------------------------


def test_three_lenses_on_one_passage_are_a_convergence(lc: Any) -> None:
    routes = lc.credit_routes(LEDGER)
    state = _state(**_bipolar(), **_jtms(), **_aspic())
    found = lc.resolve_convergences(state, routes)
    assert [item.unit_id for item in found] == ["arg_1"]
    assert set(found[0].lenses) == {"bipolar", "jtms", "aspic"}


def test_two_lenses_carry_no_convergence(lc: Any) -> None:
    """The control: two instruments agreeing is not a convergence."""
    routes = lc.credit_routes(LEDGER)
    state = _state(**_bipolar(), **_jtms())
    assert lc.resolve_convergences(state, routes) == []


def test_a_coverage_lens_never_counts(lc: Any) -> None:
    routes = lc.credit_routes(LEDGER)
    state = _state(**_bipolar(), **_jtms(), **_aspic())
    routes = dict(routes)
    routes["aspic"] = lc.LensRoute(
        lens="aspic",
        route=lc.ROUTE_COVERAGE,
        discriminates=0,
        credited_passes=0,
    )
    assert lc.resolve_convergences(state, routes) == []


def test_a_signal_on_an_unknown_unit_is_not_told(lc: Any) -> None:
    routes = lc.credit_routes(LEDGER)
    state = _state(**_bipolar(node="arg_99"), **_jtms(premise="arg_99"), **_aspic())
    assert lc.resolve_convergences(state, routes) == []


def test_a_reported_sophisme_is_not_the_speaker_s_crack(lc: Any) -> None:
    """A figure the text reports is not a crack in the text's own reasoning."""
    routes = lc.credit_routes(LEDGER)
    state = _state(
        **_bipolar(),
        **_jtms(),
        **_fallacy(author="reported"),
    )
    assert lc.resolve_convergences(state, routes) == []


def test_the_figure_says_what_the_passage_is(lc: Any) -> None:
    routes = lc.credit_routes(LEDGER)
    state = _state(**_bipolar(), **_jtms(), **_aspic())
    found = lc.resolve_convergences(state, routes)
    assert found[0].load_bearing is True
    assert found[0].fragile is True
    assert found[0].figure == lc.FIGURE_KEYSTONE


def test_a_passage_nothing_leans_on_is_not_a_keystone(lc: Any) -> None:
    """Three fragile lenses, no support: a cracked point, not a keystone."""
    routes = lc.credit_routes(LEDGER)
    state = _state(**_aspic(), **_fallacy(), **_dung())
    found = lc.resolve_convergences(state, routes)
    assert [item.unit_id for item in found] == ["arg_1"]
    assert found[0].load_bearing is False
    assert found[0].fragile is True
    assert found[0].figure == lc.FIGURE_CRACKED


# --- the consumer -----------------------------------------------------------


def test_the_prompt_carries_the_named_convergence(
    synthetic_ledger: Dict[str, Any],
) -> None:
    state = _state(**_bipolar(), **_jtms(), **_aspic())
    evidence = build_act2_evidence(state)
    prompt = build_act2_prompt(evidence)
    assert "CONVERGENCE NOMMÉE" in prompt
    assert "argumentation bipolaire" in prompt
    assert "maintenance des croyances (JTMS)" in prompt
    assert "argumentation défaisable (ASPIC+)" in prompt
    assert "clef de voûte fissurée" in prompt


def test_the_prompt_carries_no_convergence_on_two_lenses(
    synthetic_ledger: Dict[str, Any],
) -> None:
    state = _state(**_bipolar(), **_jtms())
    evidence = build_act2_evidence(state)
    prompt = build_act2_prompt(evidence)
    assert "CONVERGENCE NOMMÉE" not in prompt
    assert evidence.lens_convergences == []


def test_the_block_names_the_lens_the_judge_credits(
    synthetic_ledger: Dict[str, Any],
) -> None:
    """A lens the judge never credited says so: its finding must be told here."""
    state = _state(**_bipolar(), **_jtms(), **_fallacy())
    evidence = build_act2_evidence(state)
    block = evidence.lens_convergence_block
    # bipolar and jtms are credited by no pass: their finding has no other
    # carrier. The fallacy lens is credited: it keeps its own form.
    assert block.count("cette lecture n'a pas d'autre forme dans le rapport") == 2
    assert "détection de sophismes" in block


def test_the_convergence_never_claims_the_analysis_established_something(
    synthetic_ledger: Dict[str, Any],
) -> None:
    state = _state(**_bipolar(), **_jtms(), **_aspic())
    evidence = build_act2_evidence(state)
    block = evidence.lens_convergence_block
    assert "l'analyse établit" not in block
    assert "établit" not in block


def test_the_coverage_of_a_discriminating_nothing_lens_is_not_a_finding(
    synthetic_ledger: Dict[str, Any],
) -> None:
    state = _state(
        modal_analysis_results=[{"valid": True, "message": "ok"}],
    )
    evidence = build_act2_evidence(state)
    kinds = [finding.kind for finding in evidence.formal_findings]
    assert "modal" not in kinds
    assert [finding.kind for finding in evidence.lens_coverage] == ["modal"]
    prompt = build_act2_prompt(evidence)
    assert "COUVERTURE DES AXES" in prompt


def test_the_coverage_line_says_what_the_axis_examined(
    synthetic_ledger: Dict[str, Any],
) -> None:
    """A coverage is not a bare verdict: it carries the derivation, or its
    honest absence — the reader must know WHAT was examined."""
    state = _state(
        modal_analysis_results=[{"valid": True, "message": "ok"}],
    )
    evidence = build_act2_evidence(state)
    prompt = build_act2_prompt(evidence)
    coverage = prompt.split("COUVERTURE DES AXES")[1]
    assert "logique modale" in coverage
    assert "testé" in coverage
    assert "consistante" in coverage


def test_a_discriminating_finding_stays_a_finding(
    synthetic_ledger: Dict[str, Any],
) -> None:
    state = _state(
        propositional_analysis_results=[
            {"satisfiable": False, "consistency_cause": {"cause": "une cause"}}
        ],
    )
    evidence = build_act2_evidence(state)
    kinds = [finding.kind for finding in evidence.formal_findings]
    assert "pl" in kinds
    assert evidence.lens_coverage == []


# --- the tracked ledger -----------------------------------------------------


def test_the_tracked_ledger_is_readable_and_reads_its_five_lenses(lc: Any) -> None:
    """The tracked ledger (Track A, #3885) is what the resolver reads."""
    ledger = lc.load_credit_ledger()
    routes = lc.credit_routes(ledger)
    for lens in (
        lc.LENS_BIPOLAR,
        lc.LENS_JTMS,
        lc.LENS_ASPIC,
        lc.LENS_DUNG,
        lc.LENS_FALLACY,
    ):
        assert lens in routes, lens
        assert routes[lens].route != lc.ROUTE_COVERAGE, lens


def test_every_lens_name_carries_a_stem_the_credit_tracer_reads(lc: Any) -> None:
    """The names the block prints are the names the judge credits (#3885)."""
    from scripts.panel import _common as panel_common
    from scripts.panel.credit_items import LENSES, _PATTERNS

    for lens in lc.LENS_ORDER:
        normalised = panel_common.normalized(lc.LENS_NAMES_FR[lens])[0]
        assert any(pattern.search(normalised) for pattern in _PATTERNS[lens]), lens
    assert {lens.name for lens in LENSES} >= set(lc.LENS_ORDER)
