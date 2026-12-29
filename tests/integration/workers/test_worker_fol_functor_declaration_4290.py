# -*- coding: utf-8 -*-
"""#4290 on the real JVM: the belief set the agent builds is read by the
parser, and a name in TERM position is read as a functor.

Measured on this seat's JVM (2026-12-29):

* ``type(thing=closegap(thing))`` declares a functor — with NO space around
  ``=`` (a space is an illegal character of the functor definition);
* a name in TERM position is refused without that declaration
  (``Functor 'CloseGap' has not been declared``) — the defect the night-337
  run died on;
* a predicate declaration does not serve there.

The formulas are synthetic: no corpus text.
"""

import sys
from unittest.mock import MagicMock

import pytest

_jpype_is_mocked = isinstance(sys.modules.get("jpype"), MagicMock)

pytestmark = [
    pytest.mark.skipif(
        _jpype_is_mocked,
        reason="#4290 tests require the real JVM (jpype mocked by --disable-jvm-session)",
    ),
]

# A name in TERM position — an application that is the ARGUMENT of another
# application.
NESTED = "Hope(french_high_command, CloseGap(armies_north))"


@pytest.fixture(scope="module")
def handler():
    from argumentation_analysis.core.jvm_setup import initialize_jvm

    initialize_jvm()
    from argumentation_analysis.agents.core.logic import fol_handler as fol
    from argumentation_analysis.agents.core.logic.tweety_bridge import TweetyBridge

    return fol.FOLHandler(TweetyBridge().initializer)


def test_the_belief_set_the_agent_builds_is_read_by_the_parser(handler):
    from argumentation_analysis.agents.core.logic.fol_logic_agent import (
        FOLLogicAgent,
    )

    belief_set = "\n".join(FOLLogicAgent.build_signature_prefixed_formulas([NESTED]))
    belief = handler.create_belief_set_from_string(belief_set)
    assert belief.size() == 1


def test_the_declaration_without_the_functor_is_refused(handler):
    # The defect, measured: the belief set without the declaration is refused.
    from argumentation_analysis.agents.core.logic.fol_logic_agent import (
        FOLLogicAgent,
    )

    meta = FOLLogicAgent.extract_fol_metadata([NESTED])
    without = [
        line for line in meta["signature_lines"] if not line.startswith("type(thing=")
    ]
    belief_set = "\n".join(without + [""] + meta["formulas"])
    with pytest.raises(ValueError) as failure:
        handler.create_belief_set_from_string(belief_set)
    assert "has not been declared" in str(failure.value)


def test_the_operators_the_parser_reads_are_the_double_ones(handler):
    from argumentation_analysis.agents.core.logic.fol_logic_agent import (
        FOLLogicAgent,
    )

    formulas = ["RapidRetreatTo(armies_north, amiens) && Saved(armies_north)"]
    belief_set = "\n".join(FOLLogicAgent.build_signature_prefixed_formulas(formulas))
    belief = handler.create_belief_set_from_string(belief_set)
    assert belief.size() == 1


def test_the_single_operators_are_mapped_onto_the_double_ones(handler):
    from argumentation_analysis.agents.core.logic.fol_logic_agent import (
        FOLLogicAgent,
    )

    formulas = ["RapidRetreatTo(armies_north, amiens) & Saved(armies_north)"]
    belief_set = "\n".join(FOLLogicAgent.build_signature_prefixed_formulas(formulas))
    belief = handler.create_belief_set_from_string(belief_set)
    assert belief.size() == 1
    assert "&&" in belief_set


def test_the_consistency_check_decides_where_it_used_to_abort(handler):
    # The acceptance of #4290: the check is no longer undetermined.
    from argumentation_analysis.agents.core.logic import fol_handler as fol
    from argumentation_analysis.agents.core.logic.fol_logic_agent import (
        FOLLogicAgent,
    )

    if fol._get_eprover_path() is None:
        pytest.skip("the EProver binary is not wired on this seat")

    formulas = [
        "Broken(defences_french, sedan)",
        "RapidRetreatTo(armies_north, amiens) && RapidRetreatTo(armies_north, south) => Saved(armies_north)",
        "!(ImmediatelyRealised(french_high_command, strategic_fact))",
        "Hope(french_high_command, CloseGap(armies_north))",
    ]
    content_str, _formulas, _meta = FOLLogicAgent.signature_and_formulas(formulas)
    # The external prover decides a signature with functors; the in-JVM
    # reasoner refuses one ("The Herbrand base is defined only for signatures
    # without functors"), which is the reasoner's own limit.
    verdict, message, solver = handler.check_consistency_by(content_str, "eprover")
    assert verdict is not None, message
    assert solver == "eprover"
    assert "Degraded" not in str(message)
