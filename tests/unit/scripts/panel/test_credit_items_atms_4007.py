"""#4007 (Epic #3882) — the JTMS lens reads the JTMS phase's beliefs only.

``_write_atms_to_state`` (``orchestration/state_writers.py``) stores 8–12 ATMS
nodes as beliefs named ``ATMS:{node}`` "for compatibility"; for an ATMS node
``valid`` means "has at least one consistent environment", not that the belief
holds. Read together, one ATMS node without a consistent environment made a
document with no withdrawal and no killed unit read ``discriminates`` for the
JTMS lens — a discriminating JTMS output the ledger then carried as latent.

Stub seat, no key, no network, no corpus: the states and the judge rows are
hand-written here, in the recorded shape (``add_jtms_belief`` keys each belief
by a generated id and keeps the producer's name inside the entry).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.panel import credit_items as ci  # noqa: E402

DOC = "docA_ext0"


def _belief(name: str, valid: bool) -> Dict[str, Any]:
    return {"name": name, "valid": valid, "justifications": []}


def _state(beliefs: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {
        "identified_arguments": {"unit_1": {}},
        "jtms_beliefs": {f"jtms_{n}": b for n, b in enumerate(beliefs, 1)},
        "jtms_counterfactual_withdrawals": [],
        "act1_framing": "Le cadrage du texte.",
        "act2_narrative": "La narration du texte.",
        "act3_conclusion": "La conclusion du texte.",
    }


def _jtms_row(
    tmp_path: Path, state: Dict[str, Any]
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """The JTMS lens row and ledger counts for a one-document cycle."""
    states = tmp_path / "states"
    states.mkdir()
    (states / f"state_full_{DOC}.json").write_text(json.dumps(state), encoding="utf-8")
    pass_dir = tmp_path / "judge_panel_3375_cX_l6_p1"
    pass_dir.mkdir()
    (pass_dir / f"{DOC}.json").write_text(
        json.dumps({"opaque_id": DOC, "kept": []}), encoding="utf-8"
    )
    items, rows, passes = ci.trace(
        states, [pass_dir], judged={DOC: "Le cadrage du texte."}
    )
    by = {(row["doc"], row["lens"]): row for row in rows}
    return by[(DOC, "jtms")], ci.ledger(items, rows, passes)["l6"]["lenses"]["jtms"]


def test_an_atms_node_does_not_make_the_jtms_lens_discriminate(tmp_path: Path):
    # One valid JTMS belief, no withdrawal, no killed unit; the only false
    # entry is an ATMS node without a consistent environment. On main the
    # lens read ``discriminates``.
    state = _state(
        [
            _belief("unit_1: a premise of the text", True),
            _belief("ATMS:a premise of the text", False),
            _belief("ATMS:summary", True),
        ]
    )
    row, counts = _jtms_row(tmp_path, state)
    assert row["verdict"] == ci.CONSISTENT_ONLY
    assert counts["discriminates"] == 0
    assert counts["latent_discriminating"] == 0


def test_atms_entries_alone_leave_the_lens_absent(tmp_path: Path):
    # The JTMS phase left no belief of its own: no JTMS output to read.
    state = _state(
        [_belief("ATMS:a premise of the text", False), _belief("ATMS:summary", True)]
    )
    row, _ = _jtms_row(tmp_path, state)
    assert row["verdict"] == ci.ABSENT


def test_a_killed_jtms_unit_still_discriminates(tmp_path: Path):
    # The filter must not swallow the JTMS phase's own signal.
    state = _state(
        [_belief("unit_1: a premise of the text", False), _belief("ATMS:n2", False)]
    )
    row, counts = _jtms_row(tmp_path, state)
    assert row["verdict"] == ci.DISCRIMINATES
    assert counts["latent_discriminating"] == 1


def test_an_entry_without_a_name_cannot_be_attributed_to_a_unit():
    # An older nameless belief is present, but does not identify a passage.
    assert ci._jtms({"jtms_beliefs": {"b": {"valid": False}}}) == ci.UNDECIDED
