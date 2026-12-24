"""Offline decision ledger for the missing-premise experiment (#3545).

This module does NOT generate proposals, select central claims, or decide
whether a rule occurs elsewhere in a document. The caller supplies four actual
solver checks and an independently determined document-wide presence verdict.
Unknowns are kept distinct from negative results. No source text is logged.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Callable, Optional, Sequence


@dataclass(frozen=True)
class Proposal:
    premises: tuple[str, ...]
    conclusion: str
    missing_rule: str


@dataclass(frozen=True)
class Checks:
    premises_entail: Optional[bool]
    augmented_entail: Optional[bool]
    augmented_consistent: Optional[bool]
    rule_entails: Optional[bool]
    rule_stated_in_document: Optional[bool]

    def disposition(self) -> str:
        """Return rejected, unknown, or candidate; never promote an unknown."""
        required = (
            (self.premises_entail, False),
            (self.augmented_entail, True),
            (self.augmented_consistent, True),
            (self.rule_entails, False),
            (self.rule_stated_in_document, False),
        )
        if any(
            value is not None and value is not expected for value, expected in required
        ):
            return "rejected"
        if any(value is None for value, _ in required):
            return "unknown"
        return "candidate"


Entails = Callable[[Sequence[str], str], Optional[bool]]
Consistent = Callable[[Sequence[str]], Optional[bool]]


def evaluate(
    proposal: Proposal,
    entails: Entails,
    consistent: Consistent,
    stated_in_document: Optional[bool],
) -> Checks:
    """Run each check separately; callbacks must use the SAME FOL signature.

    Exceptions propagate: a crashed solver must not become a negative answer.
    A document verdict must be obtained independently over the whole document.
    """
    if not proposal.premises or not proposal.conclusion or not proposal.missing_rule:
        raise ValueError(
            "a non-empty premise, conclusion and missing rule are required"
        )
    augmented = (*proposal.premises, proposal.missing_rule)
    return Checks(
        premises_entail=entails(proposal.premises, proposal.conclusion),
        augmented_entail=entails(augmented, proposal.conclusion),
        augmented_consistent=consistent(augmented),
        rule_entails=entails((proposal.missing_rule,), proposal.conclusion),
        rule_stated_in_document=stated_in_document,
    )


def census(records: Sequence[Checks]) -> dict[str, int]:
    """Counts only; a candidate is not yet a manually verified finding."""
    counts = Counter(record.disposition() for record in records)
    return {name: counts[name] for name in ("rejected", "unknown", "candidate")}
