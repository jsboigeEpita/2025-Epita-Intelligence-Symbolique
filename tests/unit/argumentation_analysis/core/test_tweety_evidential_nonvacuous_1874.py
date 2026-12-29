"""#1874 phase 1 (DoD): a non-vacuity control for the Maven assembly.

The earlier nonempty-model control did not establish that the support relation
was used. Tweety 1.31 exposes the EVIDENTIAL enum but its associated-theory
switch has no case for it. The handler now refuses that unsupported path rather
than returning a model that silently ignores supports.
"""

import pytest

from argumentation_analysis.agents.core.logic.bipolar_handler import BipolarHandler
from argumentation_analysis.core.jvm_setup import initialize_jvm

pytestmark = [pytest.mark.jpype, pytest.mark.tweety]


@pytest.fixture(scope="module", autouse=True)
def _jvm():
    """Idempotent: the session conftest normally started it already."""
    initialize_jvm()


def test_evidential_framework_loaded_and_reasoner_produces_model():
    # The real consumer loads BipolarArgumentationFramework at construction.
    handler = BipolarHandler()

    # The enum exists, but Tweety 1.31's reduction has no EVIDENTIAL case.
    # A nonempty Dung model alone does not establish support-sensitive reasoning.
    assert handler.Support.Type.EVIDENTIAL is not None
    with pytest.raises(NotImplementedError, match="evidential support"):
        handler.analyze_bipolar_framework(
            ["a", "b", "c"], [["a", "b"]], [["c", "b"]],
            framework_type="evidential",
        )
