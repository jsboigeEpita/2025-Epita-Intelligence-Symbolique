# -*- coding: utf-8 -*-
"""The passages a reading named, read by the acts as units of the text (#4441).

The first reading and « À lire d'abord » name passages the extraction never
cut into arguments. The run makes a unit of each (``reading_N`` #3518,
``warned_N`` #4138), examines it, and records the fallacies it finds there
with that id as their target. ``identified_arguments`` does not hold these
ids, so an act that walks the arguments counted those fallacies and told none:
41 of the 205 recorded on the ten documents of c30, on the very passages a
reader is to be warned about.

One view repairs both acts: the state as they read it, where a passage that
carries a fallacy is a unit like another — its words, its place, its
fallacies, the objections they drew. The record itself is not touched, and the
passages where nothing was found stay out: « examined, nothing kept » would
read as « holds » on a passage another reading warns about.

The words come from the one producer that minted the ids
(``selection.anchored_units_for_named_moves``), deterministic from the state.
"""

from __future__ import annotations

import copy
from types import SimpleNamespace
from typing import Any, Dict, List, Mapping


def _field(state: Any, name: str) -> Any:
    if isinstance(state, Mapping):
        return state.get(name)
    return getattr(state, name, None)


def _flagged_ids(state: Any) -> List[str]:
    """The targets of recorded fallacies that are passages and not arguments."""
    from argumentation_analysis.orchestration.selection import (
        SUPPLIED_UNIT_ID_PREFIXES,
    )

    arguments = _field(state, "identified_arguments")
    fallacies = _field(state, "identified_fallacies")
    if not isinstance(arguments, Mapping) or not isinstance(fallacies, Mapping):
        return []
    found: Dict[str, None] = {}
    for finding in fallacies.values():
        target = (
            finding.get("target_argument_id") if isinstance(finding, Mapping) else None
        )
        if (
            isinstance(target, str)
            and target not in arguments
            and target.startswith(SUPPLIED_UNIT_ID_PREFIXES)
        ):
            found.setdefault(target, None)
    return list(found)


def with_named_passages(state: Any) -> Any:
    """``state`` as the acts read it; ``state`` itself when nothing is missing."""
    flagged = _flagged_ids(state)
    if not flagged:
        return state
    from argumentation_analysis.orchestration.selection import (
        anchored_units_for_named_moves,
        merged_population_units,
    )

    source = SimpleNamespace(**state) if isinstance(state, Mapping) else state
    supplied = {
        unit.unit_id: unit
        for unit in anchored_units_for_named_moves(
            source, merged_population_units(source)
        )
    }
    added = {unit_id: supplied[unit_id] for unit_id in flagged if unit_id in supplied}
    if not added:
        return state

    provenance = _field(state, "argument_provenance")
    changed: Dict[str, Any] = {
        "identified_arguments": {
            **_field(state, "identified_arguments"),
            **{unit_id: unit.text for unit_id, unit in added.items()},
        },
        "argument_provenance": {
            **(provenance if isinstance(provenance, Mapping) else {}),
            **{
                unit_id: {
                    "producer": unit.producer,
                    "offset": unit.offset,
                    "source_quote": unit.source_quote,
                }
                for unit_id, unit in added.items()
            },
        },
    }
    counters = _field(state, "counter_arguments")
    if isinstance(counters, list):
        changed["counter_arguments"] = [
            _with_its_passage(
                counter, _field(state, "identified_fallacies") or {}, added
            )
            for counter in counters
        ]
    if isinstance(state, Mapping):
        return {**state, **changed}
    view = copy.copy(state)
    for name, value in changed.items():
        setattr(view, name, value)
    return view


def _with_its_passage(
    counter: Any, fallacies: Mapping[str, Any], added: Mapping[str, Any]
) -> Any:
    """An objection to a fallacy found on such a passage answers that passage.

    The record left its target empty: the id was « absent from the run's
    identified arguments ».
    """
    if not isinstance(counter, Mapping) or counter.get("target_arg_id"):
        return counter
    finding = fallacies.get(str(counter.get("source_fallacy_id") or ""))
    target = finding.get("target_argument_id") if isinstance(finding, Mapping) else None
    return {**counter, "target_arg_id": target} if target in added else counter


def reason_in_short(reason: str) -> str:
    """The first sentence of a detection's reason: what the passage does.

    The second one attaches the finding to our classification. A quotation is
    never cut on its own dots.
    """
    from argumentation_analysis.utils.sentences import split_sentences

    for _, end in split_sentences(reason):
        said = reason[:end]
        if said.count("«") <= said.count("»"):
            return said.strip()
    return reason.strip()


def is_extracted(unit_id: Any) -> bool:
    """Whether the extraction cut this unit; what a sentence counts as the
    extracted arguments is the same number in every section of the report."""
    from argumentation_analysis.orchestration.selection import (
        SUPPLIED_UNIT_ID_PREFIXES,
    )

    return not str(unit_id).startswith(SUPPLIED_UNIT_ID_PREFIXES)


def extracted_arguments(state: Any) -> Dict[str, Any]:
    """The arguments the extraction cut, without the passages added here."""
    arguments = _field(state, "identified_arguments")
    if not isinstance(arguments, Mapping):
        return {}
    return {u: text for u, text in arguments.items() if is_extracted(u)}


def extracted_passage_groups(state: Any) -> List[Any]:
    """The passages the extracted arguments stand on, grouped as they are
    without the passages added here (one more can join or split two groups)."""
    from argumentation_analysis.core.passage_groups import passage_groups

    from .lens_convergence import unit_passages

    return passage_groups(map(str, extracted_arguments(state)), unit_passages(state))
