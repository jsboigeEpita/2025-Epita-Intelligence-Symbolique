"""#3960 — a belief forced False stays OUT: nothing is derived through it.

The well-founded labelling (#3018) computes ``T`` — the least set of beliefs
the rules support — then labels every belief: a True fact True, a False fact
False, a belief of ``T`` True, the rest unknown. ``_least_supported_model``
used to let a False fact enter ``T`` whenever one of its rules fired. The
fact itself still read False (facts are labelled first), but whatever its
rule supported was derived from it. So a fallacy-killed unit went on holding
up what stood on it alone, and a withdrawal asked on a copy (#3547) stopped
after one step: the pass forces the withdrawn premise False, each released
dependant was re-derived True, and the cascade never reached the end of the
chain.

The choice these cases hold: a False fact is OUT whatever its
justifications. A conclusion whose every rule stands on a False fact is
unknown (``None``), never True. The fact still counts as not-true where a
rule reads it in an OUT-list, and a fact keeps its own label whatever its
support — both directions.

Privacy: synthetic — opaque ids (``u1``…``u9``), no corpus content.
"""

from __future__ import annotations

from argumentation_analysis.services.jtms.jtms_core import JTMS


def _chain(size: int) -> JTMS:
    """``u1 → u2 → … → u<size>``, every unit belief a True fact (the
    pipeline's Step 3)."""
    net = JTMS()
    for rank in range(1, size + 1):
        net.add_belief(f"u{rank}")
        net.set_belief_validity(f"u{rank}", True)
    for rank in range(1, size):
        net.add_justification([f"u{rank}"], [], f"u{rank + 1}")
    return net


def _labels(net: JTMS) -> dict:
    return {name: belief.valid for name, belief in net.beliefs.items()}


class TestTheCoreWitness:
    def test_nothing_is_derived_through_a_false_fact(self) -> None:
        """Chain of 3: ``u2`` is forced False and its rule ``u1 → u2`` is
        kept; ``u3`` is released, so it answers to structure alone."""
        net = _chain(3)
        net.set_belief_validity("u2", False)
        net.set_belief_validity("u3", None)
        assert net.beliefs["u2"].valid is False
        assert net.beliefs["u1"].valid is True
        assert net.beliefs["u3"].valid is not True

    def test_the_release_reaches_the_end_of_the_chain(self) -> None:
        net = _chain(5)
        net.set_belief_validity("u2", False)
        for rank in (3, 4, 5):
            net.set_belief_validity(f"u{rank}", None)
        assert _labels(net) == {
            "u1": True,
            "u2": False,
            "u3": None,
            "u4": None,
            "u5": None,
        }

    def test_one_relabel_sees_the_whole_chain(self) -> None:
        """The labels come from one fixpoint: the dependants turn unknown in
        the relabel that forces the fact False, before anything is released."""
        net = _chain(4)
        net.set_belief_validity("u3", None)
        net.set_belief_validity("u4", None)
        assert (net.beliefs["u3"].valid, net.beliefs["u4"].valid) == (True, True)
        net.set_belief_validity("u2", False)
        assert _labels(net) == {"u1": True, "u2": False, "u3": None, "u4": None}


class TestWhatTheChoiceLeavesAlone:
    def test_a_second_live_support_keeps_the_belief_standing(self) -> None:
        """The mutation control: the release is about justification
        structure, not reachability — ``u9`` still holds ``u3`` up."""
        net = _chain(3)
        net.add_belief("u9")
        net.set_belief_validity("u9", True)
        net.add_justification(["u9"], [], "u3")
        net.set_belief_validity("u2", False)
        net.set_belief_validity("u3", None)
        assert net.beliefs["u2"].valid is False
        assert net.beliefs["u3"].valid is True

    def test_a_fact_keeps_its_label_whatever_its_support(self) -> None:
        """The pipeline's fallacy regime: every unit belief is a True fact,
        so a killed unit's dependants hold their own label."""
        net = _chain(4)
        net.set_belief_validity("u2", False)
        assert _labels(net) == {"u1": True, "u2": False, "u3": True, "u4": True}

    def test_a_false_fact_still_counts_as_not_true_in_an_out_list(self) -> None:
        """A rule reading the False fact in its OUT-list fires as before:
        the fact is OUT, so ``not u2`` holds."""
        net = _chain(3)
        net.add_belief("n2")
        net.add_justification(["u1"], ["u2"], "n2")
        net.set_belief_validity("u2", False)
        assert net.beliefs["n2"].valid is True

    def test_a_belief_that_is_no_fact_answers_to_its_rule(self) -> None:
        """Without any False fact the labelling is the one it was: ``u2``
        forced False is what makes the difference, nothing else."""
        net = _chain(3)
        net.set_belief_validity("u2", None)
        assert _labels(net) == {"u1": True, "u2": True, "u3": True}

    def test_the_copy_carries_the_choice(self) -> None:
        """The counterfactual passes run on ``copy()`` (#3547): the copy
        relabels from the recorded facts and the rules, the same way."""
        net = _chain(5)
        net.set_belief_validity("u2", False)
        net.set_belief_validity("u3", None)
        copy = net.copy()
        assert _labels(copy) == _labels(net)
        copy.set_belief_validity("u4", None)
        copy.set_belief_validity("u5", None)
        assert _labels(copy) == {
            "u1": True,
            "u2": False,
            "u3": None,
            "u4": None,
            "u5": None,
        }
