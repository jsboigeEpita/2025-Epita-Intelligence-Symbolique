import pytest
from abs_arg_dung.agent import DungAgent
from abs_arg_dung.enhanced_agent import EnhancedDungAgent
import sys
from unittest.mock import MagicMock

# #4249: under --disable-jvm-session jpype is the conftest stand-in, which
# no longer reports a started JVM; the tests guarded below need a real one
# (#2482 idiom).
_jpype_is_mocked = isinstance(sys.modules.get("jpype"), MagicMock)


@pytest.mark.skipif(
    _jpype_is_mocked,
    reason="--disable-jvm-session: jpype is a mock, this test needs a real JVM",
)
def test_self_attacking_argument():
    """
    Teste le comportement des agents avec un argument qui s'auto-attaque.
    """
    standard_agent = DungAgent()
    enhanced_agent = EnhancedDungAgent()

    for agent in [standard_agent, enhanced_agent]:
        agent.add_argument("a")
        agent.add_argument("b")
        agent.add_attack("a", "a")  # Self-attack
        agent.add_attack("a", "b")

    assert standard_agent.get_grounded_extension() == []
    assert enhanced_agent.get_grounded_extension() == []
