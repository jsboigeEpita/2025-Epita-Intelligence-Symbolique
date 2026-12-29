"""#4304 — the evidential support type, measured on the real JVM.

The issue's witness: the arguments ``a, b, c``, the attack ``a -> b`` and the
support ``c -> b``, compared with the same framework without the support.

Measured on Tweety 1.31:

* the associated theory of ``Support.Type.EVIDENTIAL`` carries **neither** the
  support relations **nor** the direct attacks — it is the empty theory, with
  or without the support, with or without the attack. A verdict read from it
  cannot tell a supported framework from an unsupported one;
* the deductive reduction **does** read that support (``c -> b``): two attacks,
  and the grounded model is ``{a}``;
* the necessity reduction reads a support whose supporter is attacked (the
  witness of #4277: the attack ``a -> b`` with the support ``b -> c`` leaves
  ``{a}``, where without the support ``{a, c}`` stays).

So the refusal is not about supports in general: it is about this type, whose
reduction carries nothing at all. The name-only contract is in
``test_bipolar_evidential_name_4304.py``.
"""

from __future__ import annotations

import pytest

from argumentation_analysis.agents.core.logic.bipolar_handler import BipolarHandler
from argumentation_analysis.core.jvm_setup import initialize_jvm

pytestmark = [pytest.mark.jpype, pytest.mark.tweety]


@pytest.fixture(scope="module", autouse=True)
def _jvm() -> None:
    """Idempotent: the session conftest normally started it already."""
    initialize_jvm()


def _associated(
    support_type: str,
    attack: tuple[str, str] | None = ("a", "b"),
    support: tuple[str, str] | None = ("c", "b"),
) -> tuple[int, list[str]]:
    """The associated theory of the witness framework.

    Returns the number of attacks the associated theory carries, and its
    grounded model — the verdict a caller would read from it.
    """
    import jpype

    JClass = jpype.JClass
    framework = JClass(
        "org.tweetyproject.arg.bipolar.syntax.BipolarArgumentationFramework"
    )()
    argument = JClass("org.tweetyproject.arg.dung.syntax.Argument")
    attack_type = JClass("org.tweetyproject.arg.dung.syntax.Attack")
    support_class = JClass("org.tweetyproject.arg.bipolar.syntax.Support")
    grounded = JClass("org.tweetyproject.arg.dung.reasoner.SimpleGroundedReasoner")

    arguments = {name: argument(name) for name in ("a", "b", "c")}
    for item in arguments.values():
        framework.add(item)
    if attack is not None:
        framework.add(attack_type(arguments[attack[0]], arguments[attack[1]]))
    if support is not None:
        framework.add(support_class(arguments[support[0]], arguments[support[1]]))

    theory = framework.getAssociatedTheory(getattr(support_class.Type, support_type))
    model = sorted(str(arg.getName()) for arg in grounded().getModel(theory))
    return len(theory.getAttacks()), model


def test_the_evidential_reduction_carries_nothing() -> None:
    """The associated theory of that type is the empty one.

    The framework holds the attack ``a -> b``; the theory carries no attack.
    """
    attacks, model = _associated("EVIDENTIAL")
    assert attacks == 0
    assert model == ["a", "b", "c"]


def test_the_support_changes_nothing_under_the_evidential_type() -> None:
    """The issue's comparison: the same framework, with and without the support.

    The reduction cannot read the support, so the two frameworks give the same
    theory — a verdict computed from it would not know the support was there.
    """
    with_support = _associated("EVIDENTIAL", support=("c", "b"))
    without_support = _associated("EVIDENTIAL", support=None)
    assert with_support == without_support == (0, ["a", "b", "c"])


def test_the_direct_attack_is_dropped_too() -> None:
    """Not only the support: the direct attack does not reach the theory.

    The issue says a nonempty grounded extension is not evidence that the
    support relations were used. Here the extension is nonempty *because* the
    theory holds no attack at all: it is the same on a framework without any
    edge.
    """
    with_attack = _associated("EVIDENTIAL", attack=("a", "b"), support=None)
    without_edge = _associated("EVIDENTIAL", attack=None, support=None)
    assert with_attack == without_edge == (0, ["a", "b", "c"])


def test_the_deductive_reduction_reads_the_issue_support() -> None:
    """The control: a support-sensitive reduction exists in the same library.

    With the support ``c -> b``, the attack on ``b`` also defeats ``c``: the
    theory carries a second attack, and the grounded model follows it.
    """
    with_support = _associated("DEDUCTIVE", support=("c", "b"))
    without_support = _associated("DEDUCTIVE", support=None)
    assert with_support == (2, ["a"])
    assert without_support == (1, ["a", "c"])


def test_the_necessity_reduction_reads_a_support_whose_supporter_falls() -> None:
    """The witness of #4277: the supporter is attacked, so the support tells.

    With the attack ``a -> b`` and the support ``b -> c``, ``c`` needs ``b``:
    ``b`` is attacked, so ``c`` falls with it and the model is ``{a}``.
    """
    with_support = _associated("NECESSITY", attack=("a", "b"), support=("b", "c"))
    without_support = _associated("NECESSITY", attack=("a", "b"), support=None)
    assert with_support == (2, ["a"])
    assert without_support == (1, ["a", "c"])


def test_the_handler_answers_the_necessity_witness() -> None:
    """The handler keeps answering the support it reads.

    The same witness through the handler: the support changes the answer, so
    the refusal of the evidential type is not a refusal of supports.
    """
    handler = BipolarHandler()
    args: list[str] = ["a", "b", "c"]
    attacks = [["a", "b"]]
    without = handler.analyze_bipolar_framework(args, attacks, [], "necessity")
    with_support = handler.analyze_bipolar_framework(
        args, attacks, [["b", "c"]], "necessity"
    )
    assert without["extensions"] == [["a", "c"]]
    assert with_support["extensions"] == [["a"]]


def test_the_withdrawn_name_is_refused_on_the_real_jvm() -> None:
    handler = BipolarHandler()
    with pytest.raises(NotImplementedError, match="evidential support"):
        handler.analyze_bipolar_framework(
            ["a", "b", "c"], [["a", "b"]], [["c", "b"]], "evidential"
        )
