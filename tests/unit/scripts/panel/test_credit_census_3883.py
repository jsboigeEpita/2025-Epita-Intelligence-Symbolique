"""#3883 — every line an act writer receives is followed by a ledger lens.

The credit ledger credits a kept S item to the lens its quote names. A
collector the ledger does not follow is a method whose credits read as
unnamed and whose unused outputs it never counts. This census reads the three
act plugins as source: every ``_collect_*`` function, and every state field
they read, is a row below, with the lenses it feeds or why it feeds none.

The plugins are read, never imported. The state and the phrases are written
here, with synthetic atoms: no key, no network, no JVM, no corpus.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path
from typing import Any, Dict, Set, Tuple, Union

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from argumentation_analysis.reporting.restitution.cited_units import (  # noqa: E402
    governance_origin,
    qualitative_support_band,
)
from argumentation_analysis.reporting.restitution.reading_record import (  # noqa: E402
    _COVERAGE_LABELS_FR,
)
from scripts.panel import credit_items as ci  # noqa: E402

RESTITUTION = REPO_ROOT / "argumentation_analysis" / "reporting" / "restitution"
PLUGINS = {
    "act1": RESTITUTION / "act1_framing_plugin.py",
    "act2": RESTITUTION / "act2_narrative_plugin.py",
    "act3": RESTITUTION / "act3_conclusion_plugin.py",
    # #4431 — the reader Acts II and III share for the debate.
    "debate_lines": RESTITUTION / "debate_lines.py",
}

# A tuple names the lenses; a string says why there is none.
Followed = Union[Tuple[str, ...], str]

COLLECTORS: Dict[Tuple[str, str], Followed] = {
    ("act2", "_collect_dung_trace"): ("dung",),
    ("act2", "_collect_governance"): ("governance",),
    ("act2", "_collect_debate"): ("debate",),
    ("act2", "_collect_formal_findings"): ("propositional", "fol", "modal"),
    # #4207: a contradictory PL/FOL translation set gives no weak point — the
    # collector follows the fallacy and Dung lenses only.
    ("act3", "_collect_weak_points"): ("fallacy", "dung"),
    ("act3", "_collect_quality_strengths"): ("quality",),
    ("act3", "_collect_governance"): ("governance",),
    ("act3", "_collect_debate"): ("debate",),
    ("act3", "_collect_structured_arg_findings"): (
        "one line per StructuredArgFinding: test_credit_items_4008 reads each"
    ),
    ("act3", "_collect_absent_dimensions"): "declares the axes that did not decide",
    ("act3", "_collect_undecided_formal_axes"): "declares the axes left undecided",
    ("act3", "_collect_local_llm_dimension"): "a tier of model, not a method",
}

STATE_FIELDS: Dict[str, Followed] = {
    "propositional_analysis_results": ("propositional",),
    "fol_analysis_results": ("fol", "delp_fol_coverage"),
    "modal_analysis_results": ("modal",),
    "dung_frameworks": ("dung", "delp", "aba", "setaf", "weighted", "eaf", "adf"),
    "formal_synthesis_reports": ("delp_fol_coverage",),
    "aspic_results": ("aspic",),
    "bipolar_results": ("bipolar",),
    "belief_revision_results": ("belief_revision",),
    "identified_fallacies": ("fallacy",),
    "argument_quality_scores": ("quality",),
    "governance_decisions": ("governance",),
    "debate_transcripts": ("debate",),
    "counter_arguments": ("counter_arguments",),
    "structured_arg_status": "which structured axes ran, to declare the others",
    "local_llm_results": "a tier of model, not a method",
    "identified_arguments": "the units every lens reads",
    "argument_provenance": "who speaks each unit",
    "analysis_coverage": "how many units each phase examined",
    "scene_cues": "the reactions of the room the transcript records, no formal output",
    "raw_text": "the document",
    "source_metadata": "context of the document",
    "stakes_and_stakeholders": "context of the document",
    "historical_context": "context of the document",
    "deanonymized": "context of the document",
    "strategic_read": "a persona's reading of the document, no formal output",
    "semantic_index_refs": "context of the document",
    "interpretive_question": "the question the reading asks",
    "announced_checks": "what the framing announced it would check",
}


def _collectors(tree: ast.Module) -> Set[str]:
    return {
        node.name
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name.startswith("_collect_")
    }


def _state_fields(tree: ast.Module) -> Set[str]:
    """The fields read by ``getattr(state, "…")`` or ``state.…``."""
    out: Set[str] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and getattr(node.func, "id", None) == "getattr"
            and len(node.args) >= 2
            and getattr(node.args[0], "id", None) == "state"
            and isinstance(node.args[1], ast.Constant)
        ):
            out.add(str(node.args[1].value))
        elif isinstance(node, ast.Attribute) and getattr(node.value, "id", None) == (
            "state"
        ):
            out.add(node.attr)
    return out


def _trees() -> Dict[str, ast.Module]:
    return {
        act: ast.parse(path.read_text(encoding="utf-8"))
        for act, path in PLUGINS.items()
    }


def test_every_collector_of_an_act_writer_has_a_row():
    found = {
        (act, name) for act, tree in _trees().items() for name in _collectors(tree)
    }
    assert found == set(COLLECTORS), "a collector without a row, or a row without one"


def test_every_state_field_an_act_writer_reads_has_a_row():
    found: Set[str] = set()
    for tree in _trees().values():
        found |= _state_fields(tree)
    assert found == set(STATE_FIELDS), "a field without a row, or a row without one"


def test_every_row_names_lenses_the_ledger_has():
    for followed in (*COLLECTORS.values(), *STATE_FIELDS.values()):
        if isinstance(followed, tuple):
            assert set(followed) <= set(ci.LENS_NAMES), followed
        else:
            assert followed


def test_the_census_sees_a_new_collector_and_a_new_field():
    tree = ast.parse(
        "def _collect_new_method(state):\n"
        "    return getattr(state, 'new_results', []), state.other_results\n"
    )
    assert _collectors(tree) == {"_collect_new_method"}
    assert _state_fields(tree) == {"new_results", "other_results"}


def _frame(holder: str, leaf: str, value: Any) -> Dict[str, Any]:
    return {"dung_frameworks": {"f": {"name": "f", holder: {leaf: value}}}}


OUTPUTS = {
    "aba": _frame("formalism_specific", "contraries", {"u1": "u2"}),
    "setaf": _frame(
        "formalism_specific",
        "set_attacks",
        [{"attackers": ["u1", "u2"], "target": "u3"}],
    ),
    "weighted": _frame(
        "formalism_specific",
        "attack_weights",
        [{"source": "u1", "target": "u2", "weight": 0.5}],
    ),
    "eaf": _frame("formalism_specific", "epistemic_beliefs", {"x": ["u1"], "y": []}),
    "adf": _frame("extensions", "adf_models", ["{u1=U}"]),
    "delp_fol_coverage": {
        "formal_synthesis_reports": [
            {"phase_results": {"delp_reasoning": {"program": "p <- q."}}}
        ]
    },
    "governance": {"governance_decisions": [{"winner": "u1"}]},
    "debate": {"debate_transcripts": [{"point": "u1"}]},
    "counter_arguments": {"counter_arguments": [{"target_arg_id": "u1"}]},
}


@pytest.mark.parametrize("name", sorted(OUTPUTS))
def test_a_lens_is_present_only_with_its_output(name):
    lens = next(entry for entry in ci.LENSES if entry.name == name)
    assert lens.verdict(OUTPUTS[name]) == ci.UNREAD
    assert lens.verdict({}) == ci.ABSENT


def test_a_delp_program_of_facts_has_no_coverage_line():
    state = {
        "formal_synthesis_reports": [
            {"phase_results": {"delp_reasoning": {"program": "q <- true."}}}
        ]
    }
    facts = {
        "formal_synthesis_reports": [
            {"phase_results": {"delp_reasoning": {"program": "q."}}}
        ]
    }
    lens = next(e for e in ci.LENSES if e.name == "delp_fol_coverage")
    assert lens.verdict(state) == ci.UNREAD
    assert lens.verdict(facts) == ci.ABSENT


def test_the_vote_and_debate_phrases_of_their_producers_are_named():
    origin, _kind = governance_origin("vote_aggregate")
    assert origin is not None and "governance" in ci.lenses_named(origin)
    band = qualitative_support_band(9, 10)
    assert band is not None and "governance" in ci.lenses_named(band)
    assert "debate" in ci.lenses_named(_COVERAGE_LABELS_FR["debate"])
    # A government's own affairs are not the vote.
    assert ci.lenses_named("la gouvernance du pays") == []
