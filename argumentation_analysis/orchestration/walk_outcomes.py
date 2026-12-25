"""#3948 — the branch outcomes of the per-unit walks, kept on the state.

A unit walk (`_walk_single_fallacy_unit`: the per-argument pass and the
post-vote winner reading) is the only walk that reads the document's own
statements (#3416), and a branch that refuses an attribution BY the document
ends as ``refuted_by_document`` with the cited sentence. #3376 carried every
branch's end on the analysis result so the state could tell a refusal from a
branch never explored — but only the document pass reached a state (a trace
line per ``legitimate_in_register`` branch, the raw list on the synthesis
report). The per-unit walks' outcomes stayed in the plugin's answer and died
there: on 60 recorded states, 406 persisted branch outcomes and not one
carrying ``refuted_by_document``.

This module is the ONE producer of that record, and its ONE reader:

* :meth:`WalkRecord.fold` — the outcomes of one walk, whichever shape the
  plugin answered in (the guided path's ``branch_outcomes`` list, or the
  one-shot path's top-level verdict);
* :class:`WalkRecord` — two structures beside ``per_unit_outcomes`` on the
  ``analysis_coverage["fallacy_per_argument"]`` entry:

  * ``branch_outcomes`` — the outcomes COUNTED, by unit, by pass and by
    action: ``{unit: {pass: {action: n}}}``;
  * ``branch_refutations`` — the refutations that cite the document, one
    entry per distinct citation on a unit (``unit``, ``pass``, ``start_pk``,
    ``action``, ``reason``, ``document_statement``);
  * ``author_disagreements`` — #3747, below;
  * ``confirmations_asked_again`` / ``confirmations_without_verdict`` —
    #4099: the confirmations that stated no reason and were sent back once,
    and the branches that left without a verdict, by unit and pass.

**#3747 — the stated author.** The per-unit walks are told whose move the
unit's extraction says it is, and keep the right to answer another author.
The walk states the author it was handed on its answer
(:data:`STATED_MOVE_AUTHOR_KEY`); a finding that answers another author is
one disagreement, counted by unit and pass under
:data:`AUTHOR_DISAGREEMENTS_KEY`. One rule decides it,
``fallacy_attribution.move_author_disagreement`` — the same that decides the
``author_disagreement`` field on the fallacy record, so the count and the
field cannot disagree. A disagreement alone makes a record: a walk can
disagree and name no branch outcome (the direct one-shot does).

**Size, calibrated before the shape** (100 recorded states, 0 LLM call): the
document pass persists 12.5 outcomes per state raw (p90 24, max 27 — one per
wide-net candidate, at most 20, plus the fan-out sub-branches, at most 12),
at 376 bytes each (p90 608) because the model's reason runs to 280
characters at the median (p90 502, max 798). Kept whole on the per-unit
walks, the record would have outweighed its entry (1.3 KB at the median,
``indent=2``) by two orders of magnitude. So the reason is capped like every
rendered model reason (:data:`WALK_REASON_CAP`, the one ``state_writers``
applies), the citation at :data:`WALK_STATEMENT_CAP` — the 81 statements
the first reading handed a unit on the recorded panel run to 188 characters
at most (p90 158), so a faithful echo is never cut — and only the
refutations keep their text: a count says how every other branch ended.

The counts then weigh what the units examined weigh (51 at most, 25 at the
median): 3.4 KB at the median (6.8 KB at most) if a unit's walk names one
action, 8.2 KB (16.6 KB) if it names four — measured by building the record
with :meth:`WalkRecord.fold` over the recorded panel's own unit lists. A
refutation entry with both texts at their cap weighs 743 bytes. The entry
goes from 1.3 KB to 4.7–9.5 KB on a state file that measures 1.3 MB at the
median: the price of a count that says how every branch ended.

**What it does not hold.** A one-shot answer names no branch: its detections
are ``per_unit_outcomes``, and only its named verdicts (refuted by the
document, legitimate in its register, no proposition) are recorded, as one
outcome each. The citation is the model's: since #3956 the plugin hands a
``refuted_by_document`` outcome only when the citation equals one of the
statements the walk carried, so this record states what the walk cited, and
it still does not say the document says it elsewhere than in those
statements. A refusal whose citation matched none of them is counted under
:data:`UNMATCHED_CITATIONS_KEY`, by unit and pass — the strict rule's cost,
measured rather than guessed — and its text is not kept.

**What does not move.** A walk that names no outcome adds nothing, and a
record with nothing to hold writes no key: an entry without the keys stays
byte-identical, the states recorded before this module read as « no branch
outcome recorded » — never as « no refusal ». Measured on the panel: 0 of
the 91 entries that hold the coverage carry either key.
"""

from typing import Any, Dict, List, Mapping, Set, Tuple

from argumentation_analysis.core.fallacy_attribution import (
    move_author_disagreement,  # #3747
)

__all__ = [
    "AUTHOR_DISAGREEMENTS_KEY",
    "BRANCH_OUTCOMES_KEY",
    "BRANCH_REFUTATIONS_KEY",
    "CONFIRMATIONS_ASKED_AGAIN_KEY",
    "CONFIRMATIONS_WITHOUT_VERDICT_KEY",
    "PASS_PER_ARGUMENT",
    "PASS_WINNER_READING",
    "REFUTED_BY_DOCUMENT",
    "STATED_MOVE_AUTHOR_KEY",
    "UNMATCHED_CITATIONS_KEY",
    "WALK_REASON_CAP",
    "WALK_STATEMENT_CAP",
    "WalkRecord",
    "cap_walk_text",
    "walk_author_disagreements",
    "walk_branch_outcomes",
    "walk_outcome_census",
]

#: The cap on a walk outcome's model-written reason — the one every rendered
#: model reason already gets (``state_writers`` applies it to the register
#: line). One constant, one home: the trace line and this record cannot
#: drift apart.
WALK_REASON_CAP = 160

#: #3948 — the cap on the cited document statement. Calibrated on the 81
#: statements handed to a unit on the recorded panel: 188 characters at most.
WALK_STATEMENT_CAP = 240

#: The two callers of ``_walk_single_fallacy_unit``, a closed vocabulary.
PASS_PER_ARGUMENT = "per_argument"
PASS_WINNER_READING = "winner_reading"

#: The terminal action of a branch refused BY the document (#3416).
REFUTED_BY_DOCUMENT = "refuted_by_document"

#: Where the record lives on the ``fallacy_per_argument`` coverage entry.
BRANCH_OUTCOMES_KEY = "branch_outcomes"
BRANCH_REFUTATIONS_KEY = "branch_refutations"
#: #3956 — the refusals whose citation matched none of the handed statements,
#: counted by unit and pass. The citation itself is not kept.
UNMATCHED_CITATIONS_KEY = "unmatched_citations"
#: #3747 — where the walk states, on its answer, the author it was handed.
#: Written by the production wrapper (``_walk_single_fallacy_unit``), never
#: by a model: the record can then tell « the walk answered another author
#: than its unit states » from « the walk was told nothing ».
STATED_MOVE_AUTHOR_KEY = "stated_move_author"
#: #3747 — the findings that answered another author than their unit's
#: extraction states, counted by unit and pass.
AUTHOR_DISAGREEMENTS_KEY = "author_disagreements"
#: #4099 — confirmations sent back for their reason, and the branches that
#: left without a verdict, counted by unit and pass.
CONFIRMATIONS_ASKED_AGAIN_KEY = "confirmations_asked_again"
CONFIRMATIONS_WITHOUT_VERDICT_KEY = "confirmations_without_verdict"

_OutcomeCounts = Dict[str, Dict[str, Dict[str, int]]]
_Refutations = List[Dict[str, str]]
#: A count by unit and pass — the shape ``unmatched_citations`` (#3956) and
#: ``author_disagreements`` (#3747) share.
_PassCounts = Dict[str, Dict[str, int]]
_UnmatchedCounts = _PassCounts
_DisagreementCounts = _PassCounts
_ConfirmationCounts = _PassCounts


def _measured_count(count: Any) -> bool:
    """True for a count that is one: a positive integer, never a bool.

    A bool, zero, a negative number or a string is not a measurement
    (#3029): the entry that holds it is skipped, not repaired.
    """
    return isinstance(count, int) and not isinstance(count, bool) and count > 0


def cap_walk_text(value: Any, cap: int) -> str:
    """A model-written string, capped like every other rendered string.

    A value that is not text empties the field: ``str()`` of an object would
    invent prose (#1019, the rule of every reply field since #3789).
    """
    text = value.strip() if isinstance(value, str) else ""
    if len(text) > cap:
        return text[: cap - 4].rstrip() + " […]"
    return text


def walk_branch_outcomes(walk_result: Any) -> List[Dict[str, Any]]:
    """The outcomes ONE walk's answer names, in the plugin's own vocabulary.

    The guided path (and its one-shot fallback, which carries the branches
    that ran before it) lists them: ``branch_outcomes``. The direct one-shot
    path names no branch and may carry ONE verdict about the text on its
    ``exploration_method``; that verdict is an outcome of the walk, and it
    is read here in the plugin's own words — a refusal that cites the
    document on the one-shot path is the same refusal as on the leaf site.
    """
    if not isinstance(walk_result, Mapping):
        return []
    outcomes: List[Dict[str, Any]] = []
    for outcome in walk_result.get("branch_outcomes") or []:
        if isinstance(outcome, Mapping) and str(outcome.get("action") or "").strip():
            outcomes.append(dict(outcome))
    method = str(walk_result.get("exploration_method") or "")
    verdict = _ONE_SHOT_VERDICTS.get(method)
    if verdict is not None:
        outcomes.append(verdict(walk_result))
    return outcomes


def _refuted_by_document(answer: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "action": REFUTED_BY_DOCUMENT,
        "reason": answer.get("reason"),
        "document_statement": answer.get("document_statement"),
    }


def _legitimate_in_register(answer: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "action": "legitimate_in_register",
        "reason": answer.get("register_reason"),
    }


def _no_proposition(answer: Mapping[str, Any]) -> Dict[str, Any]:
    return {"action": "no_proposition", "reason": answer.get("no_proposition_reason")}


def _refused_by_unmatched_citation(answer: Mapping[str, Any]) -> Dict[str, Any]:
    """#3956 — the one-shot path's refusal when its citation matched nothing.

    The reply refused a guarded attribution and offered a sentence that is
    not one of the statements the prompt carried: no refutation is recorded,
    the detection is not filed in its place, and the mismatch is flagged so
    the record counts it.
    """
    return {
        "action": "refused",
        "reason": answer.get("reason"),
        "citation_unmatched": True,
    }


#: The one-shot verdicts, by the ``exploration_method`` that carries them
#: (``FallacyWorkflowPlugin``): each builds the one outcome it names.
_ONE_SHOT_VERDICTS: Dict[str, Any] = {
    "one_shot_" + REFUTED_BY_DOCUMENT: _refuted_by_document,
    "one_shot_legitimate_in_register": _legitimate_in_register,
    "one_shot_no_proposition": _no_proposition,
    # #3956 — a citation that matched no handed statement.
    "one_shot_refused": _refused_by_unmatched_citation,
}


def walk_author_disagreements(walk_result: Any) -> List[Tuple[str, str]]:
    """#3747 — the ``(unit_stated, answered)`` pairs ONE walk's answer names.

    The walk states the author it was handed under
    :data:`STATED_MOVE_AUTHOR_KEY`; each of its findings states the author it
    answered. A finding whose author differs from the stated one is one
    disagreement, decided by ``move_author_disagreement`` — the rule the
    fallacy record's ``author_disagreement`` field reads too. A walk that
    was told nothing, a finding that states no author, a value outside the
    vocabulary: nothing.
    """
    if not isinstance(walk_result, Mapping):
        return []
    stated = walk_result.get(STATED_MOVE_AUTHOR_KEY)
    pairs: List[Tuple[str, str]] = []
    for finding in walk_result.get("fallacies") or []:
        answered = finding.get("move_author") if isinstance(finding, Mapping) else None
        pair = move_author_disagreement(answered, stated)
        if pair is not None:
            pairs.append(pair)
    return pairs


class WalkRecord:
    """The branch outcomes of walks, counted by unit, pass and action.

    Built empty (one pass's own walks) or read back from a mapping that
    holds the keys — the coverage entry on the state, or a phase output
    carrying them to a writer. A malformed entry (a count that is not one, a
    refutation that is not a mapping) is skipped, not repaired: it is not a
    measurement (#1019).

    #3747 — the same record holds the stated-author disagreements, by unit
    and pass: they are outcomes of the same walks, and a disagreement alone
    is enough to make a record.
    """

    def __init__(self) -> None:
        self._counts: _OutcomeCounts = {}
        self._refutations: _Refutations = []
        self._unmatched: _UnmatchedCounts = {}
        self._cited: Set[Tuple[str, str, str]] = set()
        self._disagreements: _DisagreementCounts = {}
        self._asked_again: _ConfirmationCounts = {}
        self._without_verdict: _ConfirmationCounts = {}

    @classmethod
    def from_mapping(cls, holder: Any) -> "WalkRecord":
        """The record a coverage entry (or a phase output) already holds."""
        record = cls()
        if not isinstance(holder, Mapping):
            return record
        counts = holder.get(BRANCH_OUTCOMES_KEY)
        if isinstance(counts, Mapping):
            for unit, passes in counts.items():
                if not isinstance(unit, str) or not isinstance(passes, Mapping):
                    continue
                for pass_name, actions in passes.items():
                    if not isinstance(pass_name, str) or not isinstance(
                        actions, Mapping
                    ):
                        continue
                    for action, count in actions.items():
                        if (
                            isinstance(action, str)
                            and action
                            and isinstance(count, int)
                            and not isinstance(count, bool)
                            and count > 0
                        ):
                            record._count(unit, pass_name, action, count)
        refutations = holder.get(BRANCH_REFUTATIONS_KEY)
        if isinstance(refutations, list):
            for refutation in refutations:
                if not isinstance(refutation, Mapping):
                    continue
                entry = {
                    "unit": str(refutation.get("unit") or ""),
                    "pass": str(refutation.get("pass") or ""),
                    "start_pk": str(refutation.get("start_pk") or ""),
                    "action": str(refutation.get("action") or ""),
                    "reason": str(refutation.get("reason") or ""),
                    "document_statement": str(
                        refutation.get("document_statement") or ""
                    ),
                }
                record._cite(entry)
        unmatched = holder.get(UNMATCHED_CITATIONS_KEY)
        if isinstance(unmatched, Mapping):
            for unit, passes in unmatched.items():
                if not isinstance(unit, str) or not isinstance(passes, Mapping):
                    continue
                for pass_name, count in passes.items():
                    if (
                        isinstance(pass_name, str)
                        and pass_name
                        and isinstance(count, int)
                        and not isinstance(count, bool)
                        and count > 0
                    ):
                        record._unmatched_count(unit, pass_name, count)
        disagreements = holder.get(AUTHOR_DISAGREEMENTS_KEY)
        if isinstance(disagreements, Mapping):
            for unit, passes in disagreements.items():
                if not isinstance(unit, str) or not isinstance(passes, Mapping):
                    continue
                for pass_name, count in passes.items():
                    if isinstance(pass_name, str) and _measured_count(count):
                        record._disagreement_count(unit, pass_name, count)
        for key, held in (
            (CONFIRMATIONS_ASKED_AGAIN_KEY, record._asked_again),
            (CONFIRMATIONS_WITHOUT_VERDICT_KEY, record._without_verdict),
        ):
            confirmations = holder.get(key)
            if not isinstance(confirmations, Mapping):
                continue
            for unit, passes in confirmations.items():
                if not isinstance(unit, str) or not isinstance(passes, Mapping):
                    continue
                for pass_name, count in passes.items():
                    if isinstance(pass_name, str) and _measured_count(count):
                        cls._add(held, unit, pass_name, count)
        return record

    @staticmethod
    def _add(held: _PassCounts, unit: str, pass_name: str, count: int) -> None:
        per_pass = held.setdefault(unit, {})
        per_pass[pass_name] = per_pass.get(pass_name, 0) + count

    def _count(self, unit: str, pass_name: str, action: str, count: int) -> None:
        per_pass = self._counts.setdefault(unit, {})
        per_action = per_pass.setdefault(pass_name, {})
        per_action[action] = per_action.get(action, 0) + count

    def _unmatched_count(self, unit: str, pass_name: str, count: int) -> None:
        per_pass = self._unmatched.setdefault(unit, {})
        per_pass[pass_name] = per_pass.get(pass_name, 0) + count

    def _disagreement_count(self, unit: str, pass_name: str, count: int) -> None:
        per_pass = self._disagreements.setdefault(unit, {})
        per_pass[pass_name] = per_pass.get(pass_name, 0) + count

    def _cite(self, entry: Dict[str, str]) -> None:
        key = (entry["unit"], entry["pass"], entry["document_statement"])
        if key in self._cited:
            return
        self._cited.add(key)
        self._refutations.append(dict(entry))

    def fold(self, unit_id: str, pass_name: str, walk_result: Any) -> int:
        """Add one walk's outcomes under ``unit_id``; returns how many."""
        unit_id = str(unit_id or "")
        if not unit_id:
            return 0
        recorded = 0
        for outcome in walk_branch_outcomes(walk_result):
            action = str(outcome["action"])
            self._count(unit_id, pass_name, action, 1)
            # #3956 — a refusal whose citation matched no handed statement:
            # counted apart, its text never kept.
            if outcome.get("citation_unmatched"):
                self._unmatched_count(unit_id, pass_name, 1)
            # #4099 — the second asks of this branch, and whether it left
            # without a verdict.
            asked: Any = outcome.get("confirmations_asked_again")
            if _measured_count(asked):
                self._add(self._asked_again, unit_id, pass_name, asked)
            if outcome.get("confirmation_without_verdict"):
                self._add(self._without_verdict, unit_id, pass_name, 1)
            if action == REFUTED_BY_DOCUMENT:
                self._cite(
                    {
                        "unit": unit_id,
                        "pass": pass_name,
                        "start_pk": str(outcome.get("start_pk") or ""),
                        "action": action,
                        "reason": cap_walk_text(outcome.get("reason"), WALK_REASON_CAP),
                        "document_statement": cap_walk_text(
                            outcome.get("document_statement"), WALK_STATEMENT_CAP
                        ),
                    }
                )
            recorded += 1
        # #3747 — a finding that answered another author than its unit's
        # extraction states: one disagreement each, whichever path answered.
        for _pair in walk_author_disagreements(walk_result):
            self._disagreement_count(unit_id, pass_name, 1)
        return recorded

    def merge(self, other: "WalkRecord") -> int:
        """Fold another record's counts and refutations into this one.

        The counts add: two walks of one unit are two walks. A refutation
        already cited on a unit is kept once — the first reason it arrived
        with. Returns how many outcomes the other record held.
        """
        arrived = 0
        for unit, passes in other.counts().items():
            for pass_name, actions in passes.items():
                for action, count in actions.items():
                    self._count(unit, pass_name, action, count)
                    arrived += count
        for unit, counted_passes in other.unmatched_citations().items():
            for pass_name, count in counted_passes.items():
                self._unmatched_count(unit, pass_name, count)
        for unit, counted_passes in other.author_disagreements().items():
            for pass_name, count in counted_passes.items():
                self._disagreement_count(unit, pass_name, count)
        for held, arriving in (
            (self._asked_again, other.confirmations_asked_again()),
            (self._without_verdict, other.confirmations_without_verdict()),
        ):
            for unit, counted_passes in arriving.items():
                for pass_name, count in counted_passes.items():
                    self._add(held, unit, pass_name, count)
        for entry in other.refutations():
            self._cite(dict(entry))
        return arrived

    def without_pass(self, pass_name: str) -> "WalkRecord":
        """A copy holding every pass but ``pass_name``.

        A pass that runs again replaces its own measure — the rule of its
        sibling ``per_unit_outcomes`` — and keeps the other pass's.
        """
        kept = WalkRecord()
        for unit, passes in self._counts.items():
            for name, actions in passes.items():
                if name != pass_name:
                    for action, count in actions.items():
                        kept._count(unit, name, action, count)
        for unit, counted_passes in self._unmatched.items():
            for name, count in counted_passes.items():
                if name != pass_name:
                    kept._unmatched_count(unit, name, count)
        for unit, counted_passes in self._disagreements.items():
            for name, count in counted_passes.items():
                if name != pass_name:
                    kept._disagreement_count(unit, name, count)
        for held, kept_counts in (
            (self._asked_again, kept._asked_again),
            (self._without_verdict, kept._without_verdict),
        ):
            for unit, counted_passes in held.items():
                for name, count in counted_passes.items():
                    if name != pass_name:
                        self._add(kept_counts, unit, name, count)
        for entry in self._refutations:
            if entry["pass"] != pass_name:
                kept._cite(dict(entry))
        return kept

    def counts(self) -> _OutcomeCounts:
        """The counts by unit, pass and action, as plain JSON-able structures."""
        return {
            unit: {pass_name: dict(actions) for pass_name, actions in passes.items()}
            for unit, passes in self._counts.items()
        }

    def refutations(self) -> _Refutations:
        """The cited refutations, as plain JSON-able mappings."""
        return [dict(entry) for entry in self._refutations]

    def unmatched_citations(self) -> _UnmatchedCounts:
        """#3956 — refusals whose citation matched no handed statement, by
        unit and pass; the citation itself is not kept."""
        return {unit: dict(passes) for unit, passes in self._unmatched.items()}

    def author_disagreements(self) -> _DisagreementCounts:
        """#3747 — the findings that answered another author than their
        unit's extraction states, by unit and pass."""
        return {unit: dict(passes) for unit, passes in self._disagreements.items()}

    def confirmations_asked_again(self) -> _ConfirmationCounts:
        """#4099 — confirmations that stated no reason and were sent back, by
        unit and pass."""
        return {unit: dict(passes) for unit, passes in self._asked_again.items()}

    def confirmations_without_verdict(self) -> _ConfirmationCounts:
        """#4099 — branches such a confirmation left without a verdict, by
        unit and pass."""
        return {unit: dict(passes) for unit, passes in self._without_verdict.items()}

    def fields(self) -> Dict[str, Any]:
        """The keys to set on the entry — empty when nothing is held.

        Each key is written when it holds something and only then: a walk
        that disagreed and named no branch outcome writes its count alone,
        never an empty ``branch_outcomes`` that would read as « no branch
        outcome recorded » (#3747).
        """
        fields: Dict[str, Any] = {}
        if self._counts:
            fields[BRANCH_OUTCOMES_KEY] = self.counts()
            fields[BRANCH_REFUTATIONS_KEY] = self.refutations()
        if self._unmatched:
            fields[UNMATCHED_CITATIONS_KEY] = self.unmatched_citations()
        if self._disagreements:
            fields[AUTHOR_DISAGREEMENTS_KEY] = self.author_disagreements()
        if self._asked_again:
            fields[CONFIRMATIONS_ASKED_AGAIN_KEY] = self.confirmations_asked_again()
        if self._without_verdict:
            fields[CONFIRMATIONS_WITHOUT_VERDICT_KEY] = (
                self.confirmations_without_verdict()
            )
        return fields

    def __bool__(self) -> bool:
        return bool(self._counts) or bool(self._disagreements)


def walk_outcome_census(state: Any) -> Dict[str, Any]:
    """#3948 — count a state's walk outcomes by action, and by unit.

    The instrument #3881's return criterion and #3882's credit ledger both
    lacked: on a recorded state, what the per-unit walks' branches concluded.
    Returns::

        {
            "by_action": {pass: {action: n}},        # outcomes, per pass
            "by_unit":   {unit: {pass: {action: n}}},  # the record itself
            "refutations": [{unit, pass, start_pk, action, reason,
                             document_statement}],
            "unmatched_citations": {unit: {pass: n}},  # #3956, text not kept
            "author_disagreements": {unit: {pass: n}},  # #3747
            "confirmations_asked_again": {unit: {pass: n}},  # #4099
            "confirmations_without_verdict": {unit: {pass: n}},  # #4099
        }

    A state without the record counts nothing — which is « no branch
    outcome recorded », never « no refusal »: the two are told apart by the
    presence of ``branch_outcomes`` on the entry, not by this census. The
    same holds for ``author_disagreements``: absent means no walk was
    counted, never that no walk disagreed.
    """
    coverage = getattr(state, "analysis_coverage", None)
    if isinstance(state, Mapping):
        coverage = state.get("analysis_coverage")
    entry = (
        coverage.get("fallacy_per_argument") if isinstance(coverage, Mapping) else None
    )
    record = WalkRecord.from_mapping(entry)
    by_action: Dict[str, Dict[str, int]] = {}
    by_unit = record.counts()
    for passes in by_unit.values():
        for pass_name, actions in passes.items():
            per_action = by_action.setdefault(pass_name, {})
            for action, count in actions.items():
                per_action[action] = per_action.get(action, 0) + count
    return {
        "by_action": by_action,
        "by_unit": by_unit,
        "refutations": record.refutations(),
        "unmatched_citations": record.unmatched_citations(),
        "author_disagreements": record.author_disagreements(),
        "confirmations_asked_again": record.confirmations_asked_again(),
        "confirmations_without_verdict": record.confirmations_without_verdict(),
    }
