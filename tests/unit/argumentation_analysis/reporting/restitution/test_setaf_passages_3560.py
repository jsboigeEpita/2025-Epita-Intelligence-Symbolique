# -*- coding: utf-8 -*-
"""#3560 — Acte III tells a collective attack by its passages, never by ids.

On one c30 report the finding reached the writer as « une coalition de 3
arguments (« arg_127 », …) »; the act told that « several arguments together »
overturn « a position », and no reader could tell which. The witnesses pin, on
an invented document:

* every passage of the coalition and its target is quoted, no id is printed;
* the closing says what the frame records and no more;
* a passage that cannot be quoted, or that two units share, tells nothing: the
  statement stays in the annex;
* two coalitions are told at most, each whole.

Privacy: invented sentences only. No JVM, no LLM, no network.
"""

from __future__ import annotations

import re
from types import SimpleNamespace
from typing import Any, Dict, List

from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    _setaf_finding,
)

_UNITS = {
    "arg_1": "Le maire affirme que le pont peut rester ouvert tout l'hiver.",
    "arg_2": "Le registre note trois fissures nouvelles depuis le mois de mars.",
    "arg_3": "Le règlement ferme tout pont qui porte plus de deux fissures.",
    "arg_4": "Les camions passent encore la nuit malgré le panneau rouge.",
    "arg_5": "Le garde a compté douze camions entre minuit et six heures.",
    "arg_6": "Le règlement interdit le pont à plus de dix camions par nuit.",
}


def _state(attacks: List[Dict[str, Any]], **over: Any) -> SimpleNamespace:
    fields: Dict[str, Any] = {
        "raw_text": " ".join(_UNITS.values()),
        "identified_arguments": dict(_UNITS),
        "argument_provenance": {},
        "dung_frameworks": {"f": {"formalism_specific": {"set_attacks": attacks}}},
    }
    fields.update(over)
    return SimpleNamespace(**fields)


def _attack(target: str, *attackers: str) -> Dict[str, Any]:
    return {"attackers": list(attackers), "target": target}


def _told(state: SimpleNamespace) -> str:
    finding = _setaf_finding(state)
    assert finding is not None
    assert finding.reader_statement is not None
    return finding.reader_statement


def test_the_passages_are_quoted_and_no_id_is_printed() -> None:
    told = _told(_state([_attack("arg_1", "arg_2", "arg_3")]))
    for unit in ("arg_1", "arg_2", "arg_3"):
        assert _UNITS[unit].rstrip(".") in told
    assert not re.search(r"arg_\d", told)
    assert "avance ensemble" in told
    assert "aucun comme suffisant seul" in told


def test_a_reported_target_says_so() -> None:
    state = _state(
        [_attack("arg_1", "arg_2", "arg_3")],
        argument_provenance={"arg_1": {"move_author": "reported"}},
    )
    assert "» (position rapportée), le document" in _told(state)


def test_a_passage_the_document_does_not_hold_tells_nothing() -> None:
    units = dict(_UNITS, arg_3="Une phrase que personne n'a jamais écrite ici.")
    state = _state([_attack("arg_1", "arg_2", "arg_3")], identified_arguments=units)
    assert _told(state) == ""
    finding = _setaf_finding(state)
    assert finding is not None and "« arg_3 »" in finding.statement


def test_two_units_with_the_same_passage_tell_nothing() -> None:
    units = dict(_UNITS, arg_3=_UNITS["arg_2"])
    state = _state([_attack("arg_1", "arg_2", "arg_3")], identified_arguments=units)
    assert _told(state) == ""


def test_two_coalitions_are_told_at_most() -> None:
    told = _told(
        _state(
            [
                _attack("arg_1", "arg_2", "arg_3"),
                _attack("arg_4", "arg_5", "arg_6"),
                _attack("arg_1", "arg_5", "arg_6"),
            ]
        )
    )
    assert told.count("avance ensemble") == 2
