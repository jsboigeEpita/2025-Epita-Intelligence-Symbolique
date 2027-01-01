# -*- coding: utf-8 -*-
"""#4406 — the Dung EXTENSION and the Dung ATTACK GRAPH are two facts.

``decode_native_dung`` folded two different failures into one list: an
extension that cannot be read, and a graph that cannot be read. The only
reader of that list — the specialist role — then told the reader « L'extension
Dung … n'est pas décodable ». On a frame whose extension reads perfectly
under a graph the decoder cannot read, that sentence is **false**: the
extension IS decodable, the GRAPH is not.

The repair splits the two causes. The extension case keeps the extension
sentence; the graph case gets its own sentence, which names the graph — and
cites it as the graph, because the census reads a « Dung … » citation as a
claim on the extension.

Synthetic atoms only (privacy HARD): no corpus text, no LLM, no JVM.
"""

from __future__ import annotations

from typing import Any

from argumentation_analysis.reporting.restitution.native_dung import (
    decode_native_dung,
)
from argumentation_analysis.reporting.restitution.specialist_roles import (
    ROLE_NON_DISCRIMINANT,
    classify_specialist_roles,
)

from .test_dung_grounded_labelling_3153 import _state

# The extension reads ('all_members'), the attack graph does not (the pair is
# malformed). On main this frame was reported as an undecodable EXTENSION.
_FRAME_GRAPH_UNREADABLE = {
    "fw_g": {
        "name": "verification_grounded",
        "arguments": ["arg_1", "arg_2"],
        "attacks": [["arg_1"]],
        "extensions": {"all_members": ["arg_1"]},
    }
}

# The extension does not read (no decodable shape), the graph does.
_FRAME_EXTENSION_UNREADABLE = {
    "fw_g": {
        "name": "verification_grounded",
        "arguments": ["arg_1", "arg_2"],
        "attacks": [],
        "extensions": {},
    }
}


def _graph_undecodable(decoding: Any) -> Any:
    """The graph-undecodable record, asserted to EXIST (born-red on assertions).

    The pre-fix ``NativeDungDecoding`` carries no such field; reading it
    through a default would turn that absence into an empty tuple and could
    pass a control test that should redden the very day the field is lost.
    """
    assert hasattr(decoding, "graph_undecodable"), (
        "#4406: the decoder must expose the frameworks whose GRAPH could not "
        "be read — the extension and the graph fail apart"
    )
    return decoding.graph_undecodable


def _role_statements(frameworks: dict) -> str:
    roles = [
        assignment
        for assignment in classify_specialist_roles(_state(frameworks))
        if assignment.role == ROLE_NON_DISCRIMINANT
    ]
    return " ".join(assignment.statement for assignment in roles)


def _role_cites(frameworks: dict) -> list:
    roles = [
        assignment
        for assignment in classify_specialist_roles(_state(frameworks))
        if assignment.role == ROLE_NON_DISCRIMINANT
    ]
    return [cite for assignment in roles for cite in assignment.cites]


class TestTheTwoCausesAreToldApart:
    def test_a_readable_extension_under_an_unreadable_graph_is_not_an_undecodable_extension(
        self,
    ) -> None:
        """Born red on main: the frame's extension reads ('all_members'), so
        the projection claimed an undecodable extension."""
        decoding = decode_native_dung(_state(_FRAME_GRAPH_UNREADABLE))
        assert decoding.non_concluable == [], (
            "#4406: the extension is readable; the graph is what fails — an "
            "extension is not undecodable because its graph is"
        )
        assert _graph_undecodable(decoding) == ("grounded",)

    def test_an_unreadable_extension_stays_an_undecodable_extension(self) -> None:
        """The control: the extension case keeps its own list."""
        decoding = decode_native_dung(_state(_FRAME_EXTENSION_UNREADABLE))
        assert decoding.non_concluable == ["grounded"]
        assert _graph_undecodable(decoding) == ()

    def test_a_readable_frame_reports_neither(self) -> None:
        """The control: a frame that reads entirely reports no unknown."""
        decoding = decode_native_dung(
            _state(
                {
                    "fw_g": {
                        "name": "verification_grounded",
                        "arguments": ["arg_1", "arg_2"],
                        "attacks": [["arg_1", "arg_2"]],
                        "extensions": {"all_members": ["arg_1"]},
                    }
                }
            )
        )
        assert decoding.non_concluable == []
        assert _graph_undecodable(decoding) == ()


class TestTheRoleSaysTheTrueCause:
    def test_the_graph_case_does_not_claim_the_extension_is_undecodable(self) -> None:
        """Born red on main: the role said « L'extension Dung grounded n'est
        pas décodable » about a frame whose extension reads."""
        statements = _role_statements(_FRAME_GRAPH_UNREADABLE)
        assert "L'extension Dung grounded n'est pas décodable" not in statements
        assert "graphe d'attaque" in statements

    def test_the_graph_case_cites_the_graph_not_the_extension(self) -> None:
        """The citation is what the census reads: a « Dung … » citation is a
        claim ON THE EXTENSION, so a claim about the graph must not wear it."""
        cites = _role_cites(_FRAME_GRAPH_UNREADABLE)
        assert "Dung grounded" not in cites
        assert "graphe Dung grounded" in cites

    def test_the_extension_case_keeps_the_extension_sentence(self) -> None:
        """The control: a genuinely undecodable extension is still told as one."""
        statements = _role_statements(_FRAME_EXTENSION_UNREADABLE)
        assert "L'extension Dung grounded n'est pas décodable" in statements
        assert "Dung grounded" in _role_cites(_FRAME_EXTENSION_UNREADABLE)
