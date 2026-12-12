"""#3974: reserved bookkeeping names do not become discourse records."""

from types import SimpleNamespace

from argumentation_analysis.orchestration.invoke_callables import (
    _jtms_counterfactual_withdrawals,
)
from argumentation_analysis.services.jtms.belief_names import is_discourse_belief
from argumentation_analysis.services.jtms.jtms_core import JTMS


def test_reserved_names_and_free_text():
    for name in ("_CONTRADICTION_", "defeat:synthetic", "FALLACY:synthetic"):
        assert not is_discourse_belief(name)
    for name in ("reading_1:synthetic", "a free claim", "arg_1:synthetic"):
        assert is_discourse_belief(name)


def test_counterfactual_traverses_bookkeeping_without_recording_it():
    net = JTMS()
    names = ("reading_1:premise", "defeat:synthetic", "a free claim")
    for name in names:
        net.add_belief(name)
    net.add_justification([names[0]], [], names[1])
    net.add_justification([names[1]], [], names[2])
    for name in names:
        net.set_belief_validity(name, True)
    before = {name: belief.valid for name, belief in net.beliefs.items()}
    # Even an erroneous unit mapping for the machinery cannot promote it.
    mapping = {"reading_1": names[0], "bad": names[1], "claim": names[2]}
    entries, tested, capped = _jtms_counterfactual_withdrawals(
        SimpleNamespace(jtms=net), mapping
    )
    assert tested == 1 and not capped
    assert len(entries) == 1
    assert entries[0]["premise"] == names[0]
    assert [fall["name"] for fall in entries[0]["falls"]] == [names[2]]
    assert entries[0]["rest_stands"] is False
    assert {name: belief.valid for name, belief in net.beliefs.items()} == before
