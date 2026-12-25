"""Offline building blocks for the #3545 missing-premise experiment.

No model is configured here. Callers must inject both independent model
questions and keep the returned private material outside tracked files.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Optional, Sequence

from scripts.panel.missing_premise_checks import Checks, Proposal


@dataclass(frozen=True)
class GeneratedProposal:
    formulas: Proposal
    premise_quotes: tuple[str, ...]
    conclusion_quote: str
    rule_sentence: str


@dataclass(frozen=True)
class Finding:
    proposal: Optional[GeneratedProposal]
    checks: Optional[Checks]
    reason: str
    error_type: str = ""


Generator = Callable[[str], Awaitable[Optional[GeneratedProposal]]]
DocumentCheck = Callable[[str, str], Awaitable[Optional[bool]]]


class Experiment:
    """A shared cap covers both proposal and whole-document questions."""

    def __init__(self, generator: Generator, document_check: DocumentCheck) -> None:
        self.generator = generator
        self.document_check = document_check
        self._model_slots = asyncio.Semaphore(2)

    async def inspect(
        self,
        document: str,
        units: Sequence[str],
        solver_factory: Callable[[], "FolSolver"],
    ) -> list[Finding]:
        if not document.strip() or len(units) > 3 or any(not u.strip() for u in units):
            raise ValueError(
                "a whole document and at most three nonempty units are required"
            )
        if any(unit not in document for unit in units):
            raise ValueError("each selected unit must occur in the whole document")

        async def one(unit: str) -> Finding:
            try:
                async with self._model_slots:
                    item = await self.generator(unit)
            except Exception as exc:
                return Finding(None, None, "generator_error", type(exc).__name__)
            if item is None:
                return Finding(None, None, "no_proposal")
            proposal = item.formulas
            if (
                len(item.premise_quotes) != len(proposal.premises)
                or not item.conclusion_quote.strip()
                or not item.rule_sentence.strip()
                or any(
                    not quote.strip() or quote not in unit
                    for quote in item.premise_quotes
                )
                or item.conclusion_quote not in unit
            ):
                return Finding(item, None, "quote_not_anchored")
            try:
                solver = solver_factory()
                solver.prepare(proposal)
            except ValueError:
                return Finding(item, None, "invalid_formula")
            except Exception:
                return Finding(item, None, "solver_error")
            try:
                if not solver.has_conclusion_predicate(proposal):
                    return Finding(item, None, "conclusion_predicate_absent")
                augmented = (*proposal.premises, proposal.missing_rule)
                answers = (
                    (
                        "premises_entail",
                        solver.entails(proposal.premises, proposal.conclusion),
                        False,
                    ),
                    (
                        "augmented_entail",
                        solver.entails(augmented, proposal.conclusion),
                        True,
                    ),
                    ("augmented_consistent", solver.consistent(augmented), True),
                    (
                        "rule_entails",
                        solver.entails((proposal.missing_rule,), proposal.conclusion),
                        False,
                    ),
                )
            except Exception:
                return Finding(item, None, "solver_error")
            for reason, answer, expected in answers:
                if answer is None:
                    return Finding(item, None, "solver_unknown_" + reason)
                if answer is not expected:
                    return Finding(item, None, reason)
            try:
                async with self._model_slots:
                    stated = await self.document_check(document, item.rule_sentence)
            except Exception as exc:
                return Finding(item, None, "document_check_error", type(exc).__name__)
            if type(stated) is not bool:
                return Finding(item, None, "document_check_unknown")
            checks = Checks(False, True, True, False, stated)
            return Finding(item, checks, "rule_stated" if stated else "kept")

        return list(await asyncio.gather(*(one(unit) for unit in units)))


class FolSolver:
    """Build a single Tweety signature and validate all formulas before queries.

    The handler is injected to permit a JVM-less double. No solver message is
    propagated, since it can contain source-derived formulas.
    """

    def __init__(
        self, handler: Any, metadata: Callable[[list[str]], dict[str, Any]]
    ) -> None:
        self.handler = handler
        self.metadata = metadata
        self._original: tuple[str, ...] = ()
        self._normalized: tuple[str, ...] = ()
        self._signature: tuple[str, ...] = ()

    def prepare(self, proposal: Proposal) -> None:
        original = (*proposal.premises, proposal.missing_rule, proposal.conclusion)
        if not proposal.premises or any(not formula.strip() for formula in original):
            raise ValueError("empty formula")
        meta = self.metadata(list(original))
        formulas = tuple(meta["formulas"])
        signature = tuple(meta["signature_lines"])
        if len(formulas) != len(original) or not signature:
            raise ValueError("could not build the shared signature")
        empty = self.handler.create_belief_set_from_string("\n".join((*signature, "")))
        for formula in formulas:
            valid, _ = self.handler.validate_formula_with_signature(
                empty.getSignature(), formula
            )
            if not valid:
                raise ValueError("invalid FOL formula")
        self._original, self._normalized, self._signature = (
            original,
            formulas,
            signature,
        )

    def _normalized_formula(self, formula: str) -> str:
        return self._normalized[self._original.index(formula)]

    def _base(self, formulas: Sequence[str]) -> Any:
        text = "\n".join(
            (*self._signature, "", *(self._normalized_formula(f) for f in formulas))
        )
        return self.handler.create_belief_set_from_string(text)

    def has_conclusion_predicate(self, proposal: Proposal) -> bool:
        premises = set(
            self.metadata([*proposal.premises, proposal.missing_rule])["predicate_map"]
        )
        query = set(self.metadata([proposal.conclusion])["predicate_map"])
        return bool(query and query.intersection(premises))

    def entails(self, axioms: Sequence[str], query: str) -> Optional[bool]:
        result, _ = self.handler.execute_fol_query(
            self._base(axioms), self._normalized_formula(query)
        )
        return result if type(result) is bool else None

    def consistent(self, axioms: Sequence[str]) -> Optional[bool]:
        result, _ = self.handler.check_consistency(self._base(axioms))
        return result if type(result) is bool else None
