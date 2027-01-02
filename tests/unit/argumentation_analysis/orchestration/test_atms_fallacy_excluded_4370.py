# -*- coding: utf-8 -*-
"""#4370 — the set that leaves out the flagged arguments is formed.

The ATMS step assumes the units' words (``name = u.text[:80]``) and carries
their ids beside them (``arg_ids``). A fallacy names its target by its **id**
(``target_argument`` in the fallacy payload — #1633 — or ``target_argument_id``
in a state record). The second hypothesis compared the two — words against an
id, with a prefix match on top — so ``h_fallacy_excluded`` was never formed
(measured on 311 recorded states: 1080 sets, 0 of this one). These witnesses
pin the rule that replaces it: the target is read through the one owner of the
key convention and matched **by identity** against the assumptions' ids.
"""

import asyncio
from typing import Any, Dict, List

import pytest

from argumentation_analysis.orchestration.invoke_callables import (
    _generate_hypotheses,
    _invoke_atms,
)

NAMES = [
    "First argument about climate",
    "Second argument about economy",
    "Third argument on schooling",
]
IDS = ["arg_11", "arg_12", "arg_13"]


def _by_id(hypotheses: List[Dict[str, Any]], hypothesis_id: str) -> Dict[str, Any]:
    return next(h for h in hypotheses if h["id"] == hypothesis_id)


def _ids(hypotheses: List[Dict[str, Any]]) -> List[str]:
    return [h["id"] for h in hypotheses]


@pytest.mark.parametrize(
    "key", ["target_argument", "target_argument_id", "target_arg_id"]
)
def test_the_flagged_unit_is_the_target_s_id_and_the_set_leaves_out_exactly_it(
    key: str,
) -> None:
    """The three keys a fallacy record names its target with, one owner."""
    fallacies = [{"type": "ad_hominem", key: IDS[1]}]
    hypotheses = _generate_hypotheses(NAMES, [], fallacies, {}, arg_ids=IDS)
    excluded = _by_id(hypotheses, "h_fallacy_excluded")
    assert excluded["assumptions"] == [NAMES[0], NAMES[2]]
    assert "h_partial_accept" not in _ids(hypotheses)


def test_the_excluded_set_replaces_the_rank_set_second_in_the_list() -> None:
    fallacies = [{"type": "ad_hominem", "target_argument": IDS[2]}]
    hypotheses = _generate_hypotheses(NAMES, [], fallacies, {}, arg_ids=IDS)
    assert _ids(hypotheses) == ["h_full_trust", "h_fallacy_excluded", "h_skeptical"]


def test_two_flagged_units_are_both_left_out() -> None:
    fallacies = [
        {"type": "ad_hominem", "target_argument": IDS[0]},
        {"type": "pente_glissante", "target_argument": IDS[2]},
    ]
    hypotheses = _generate_hypotheses(NAMES, [], fallacies, {}, arg_ids=IDS)
    excluded = _by_id(hypotheses, "h_fallacy_excluded")
    assert excluded["assumptions"] == [NAMES[1]]


def test_a_target_that_is_no_assumption_s_id_excludes_nothing() -> None:
    """An id outside the selection names no assumption: nothing is left out."""
    fallacies = [{"type": "ad_hominem", "target_argument": "arg_99"}]
    hypotheses = _generate_hypotheses(NAMES, [], fallacies, {}, arg_ids=IDS)
    assert "h_fallacy_excluded" not in _ids(hypotheses)
    assert _by_id(hypotheses, "h_partial_accept")["assumptions"] == NAMES[:-1]


def test_words_that_merely_start_like_the_target_exclude_nothing() -> None:
    """The rule is identity, never a prefix: a name is not an id."""
    names = ["arg_2 is weak on its own", "The clean one"]
    ids = ["arg_7", "arg_8"]
    fallacies = [{"type": "ad_hominem", "target_argument": "arg_2"}]
    hypotheses = _generate_hypotheses(names, [], fallacies, {}, arg_ids=ids)
    assert "h_fallacy_excluded" not in _ids(hypotheses)


def test_without_ids_the_name_is_the_only_identity_the_caller_gave() -> None:
    """The stateless convention of hypothesis 3: no ids, the name is the id."""
    fallacies = [{"type": "ad_hominem", "target_argument": "bad_arg"}]
    hypotheses = _generate_hypotheses(["clean_arg", "bad_arg"], [], fallacies, {})
    assert _by_id(hypotheses, "h_fallacy_excluded")["assumptions"] == ["clean_arg"]


def test_only_the_first_six_detections_flag_a_unit() -> None:
    """The head of six (#2850 lot 3): the seventh detection flags nothing."""
    other = {"type": "autre", "target_argument": "arg_99"}
    six = [dict(other) for _ in range(5)] + [
        {"type": "ad_hominem", "target_argument": IDS[0]}
    ]
    hypotheses = _generate_hypotheses(NAMES, [], six, {}, arg_ids=IDS)
    assert _by_id(hypotheses, "h_fallacy_excluded")["assumptions"] == NAMES[1:]

    seven = six[:5] + [other] + [{"type": "ad_hominem", "target_argument": IDS[0]}]
    hypotheses = _generate_hypotheses(NAMES, [], seven, {}, arg_ids=IDS)
    assert "h_fallacy_excluded" not in _ids(hypotheses)


def test_when_every_assumption_is_flagged_no_empty_set_is_formed() -> None:
    names = ["First argument", "Second argument"]
    ids = ["arg_1", "arg_2"]
    fallacies = [
        {"type": "ad_hominem", "target_argument": "arg_1"},
        {"type": "ad_hominem", "target_argument": "arg_2"},
    ]
    hypotheses = _generate_hypotheses(names, [], fallacies, {}, arg_ids=ids)
    assert "h_fallacy_excluded" not in _ids(hypotheses)
    assert _by_id(hypotheses, "h_partial_accept")["assumptions"] == ["First argument"]


def test_an_assumption_the_caller_gave_no_id_for_is_never_left_out() -> None:
    """A shorter id list names its first assumptions only: the others keep
    no identity, so no target can name them."""
    fallacies = [{"type": "ad_hominem", "target_argument": NAMES[2]}]
    hypotheses = _generate_hypotheses(NAMES, [], fallacies, {}, arg_ids=IDS[:2])
    assert "h_fallacy_excluded" not in _ids(hypotheses)


def test_a_record_that_is_not_a_dict_is_read_over() -> None:
    fallacies = ["not a record", {"type": "ad_hominem", "target_argument": IDS[0]}]
    hypotheses = _generate_hypotheses(NAMES, [], fallacies, {}, arg_ids=IDS)
    assert _by_id(hypotheses, "h_fallacy_excluded")["assumptions"] == NAMES[1:]


# ── Through the step itself: the whole set contradicts itself, the set without
#    the flagged unit holds ──


def _atms_context() -> Dict[str, Any]:
    return {
        "phase_extract_output": {
            "arguments": [
                {"text": "First argument about climate"},
                {"text": "Second argument about economy"},
                {"text": "Third argument about education"},
            ],
            "claims": [{"text": "Claim one"}],
        },
        "phase_hierarchical_fallacy_output": {
            "fallacies": [
                {"type": "ad_hominem", "target_argument": "arg_2"},
            ],
        },
    }


def test_the_set_holds_where_the_whole_set_contradicts_itself() -> None:
    result = asyncio.run(_invoke_atms("Test text with arguments.", _atms_context()))
    contexts = {c["hypothesis_id"]: c for c in result["atms_contexts"]}

    assert result["has_contradictions"] is True
    assert contexts["h_full_trust"]["coherent"] is False
    assert contexts["h_full_trust"]["contradicting_beliefs"] == ["CONTRA:ad_hominem"]

    excluded = contexts["h_fallacy_excluded"]
    assert excluded["assumptions"] == [
        "First argument about climate",
        "Third argument about education",
    ]
    assert excluded["coherent"] is True
    assert excluded["contradicting_beliefs"] == []
    assert "h_partial_accept" not in contexts
