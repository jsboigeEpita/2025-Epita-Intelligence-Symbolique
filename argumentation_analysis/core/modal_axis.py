"""#4301 — one predicate: was the modal lens actually asked?

The modal lens answers a question about the TEXT only when the belief set it
was given holds a modal operator (``[]`` / ``<>``). The main workflow's
``nl_to_logic`` translates propositionally, so the modal phase that used to
sit there re-checked up to six propositional sentences a second time: the lens
answered 297 times and was never once asked a modal question, and the report
then told the reader a fact about the document ("no modal operator detected",
"théorie modale consistante") that the record did not hold. That phase has
since left the main workflow (#4301, the count and its table on the issue);
the predicate below still governs every entry the record holds, whichever
route wrote it — the coverage review's modal translation above all.

This module holds the ONE predicate every reader uses. It reads the FORMULAS
of an entry — never a new field — so an entry recorded before #4301 is read
the same way as one written after it (the old states carry the same shape).

Two populations, one decision:

* :func:`modal_results_asked` — the entries whose verdict is a modal one. A
  reader that tells a VERDICT reads this one.
* :func:`modal_results_readable` — the same, plus the entries that record an
  honest unavailability (``unavailable:*``, #1279): the lens RAN and could not
  answer, so its absence is still told (#1019 — never a silent degradation).

An entry that is in neither — a verdict decided over a base with no modal
operator — is not a modal result: no reader may speak of it.
"""

from __future__ import annotations

from typing import Any, List, Mapping, Tuple

# The two operators the modal parser reads. A base that holds none of them is
# a propositional base: it is not a modal question.
MODAL_OPERATORS: Tuple[str, ...] = ("[]", "<>")

# The status token the producer writes when the lens ran and could not answer
# (#1278/#1279: ``no-translation``, ``parse-fail``, ``no-solver``). It is not a
# verdict, and it is not the #4301 « not asked » record.
UNAVAILABLE_PREFIX = "unavailable:"


def has_modal_operator(formulas: Any) -> bool:
    """True when at least one of the formulas carries a modal operator.

    The operator is read on the formula TEXT, the way the modal parser reads
    it (``[]`` for necessity, ``<>`` for possibility). A word like
    "necessarily" is an atom's name, not an operator: the parser would read it
    as a propositional atom, so a base that only says it is still a
    propositional base.
    """
    if isinstance(formulas, str):
        formulas = [formulas]
    if not isinstance(formulas, (list, tuple)):
        return False
    for formula in formulas:
        text = str(formula)
        if any(operator in text for operator in MODAL_OPERATORS):
            return True
    return False


def modal_axis_asked(result: Any) -> bool:
    """True when this modal result answers a modal question.

    The predicate reads the entry's ``formulas`` — the KB the producer was
    given. An entry whose base holds no modal operator is not a modal result:
    whatever verdict it carries was decided about a propositional base, and
    no reader may tell it as a modal one (#4301).
    """
    if not isinstance(result, Mapping):
        return False
    return has_modal_operator(result.get("formulas"))


def modal_axis_unavailable(result: Any) -> bool:
    """True when the entry records an honest unavailability (#1279).

    ``valid`` is ``None`` and the message opens with ``unavailable:`` — the
    lens ran and could not decide. That is a degradation to tell, not a
    verdict and not the « not asked » record of #4301.
    """
    if not isinstance(result, Mapping) or result.get("valid") is not None:
        return False
    message = result.get("message")
    return isinstance(message, str) and message.startswith(UNAVAILABLE_PREFIX)


def _entries(results: Any) -> List[Mapping[str, Any]]:
    if not isinstance(results, (list, tuple)):
        return []
    return [r for r in results if isinstance(r, Mapping)]


def modal_results_asked(results: Any) -> List[Mapping[str, Any]]:
    """The entries of a modal result list that answer a modal question.

    The population of every reader that tells a VERDICT: the entries the modal
    lens was really asked about. One predicate, so the readers cannot drift
    apart.
    """
    return [r for r in _entries(results) if modal_axis_asked(r)]


def modal_results_readable(results: Any) -> List[Mapping[str, Any]]:
    """The entries of a modal result list a reader may speak of.

    The asked entries, plus the honest unavailabilities (the lens ran and
    could not answer, #1279). The entry #4301 removes is the one that is
    neither: a verdict over a base with no modal operator.
    """
    return [
        r for r in _entries(results) if modal_axis_asked(r) or modal_axis_unavailable(r)
    ]
