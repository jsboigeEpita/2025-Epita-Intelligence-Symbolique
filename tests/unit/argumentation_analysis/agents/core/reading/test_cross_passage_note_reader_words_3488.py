# -*- coding: utf-8 -*-
"""#3488 — the cross-passage note hands the writer reader words, never ids.

``cross_passage_note`` is the one producer of the Act II block for the
cross-passage check, and the Act II prompt forbids raw snake_case in the
prose because writers copied such tokens onto the reader surface (#3311,
#3328). Before this fix the producer itself handed three of them over:

- the single-passage case printed the batch's internal entry ids — ``s3``
  names nothing a reader can find;
- the no-located-pair line printed the raw ``reason`` key;
- the undecided / unreachable lines printed ``({reason})``, plus the typo
  « non tranche ».

The fix: every ``reason`` the module can write has one French clause in a
closed table kept beside the reasons — the RECORD keeps the raw key, only
the NOTE translates it — and the note spells « non tranché ».

#4062 — the note returns text ONLY for a located pair or for a check that
did not reach a verdict: a ``checked`` record renders nothing (its silence
was measured being retold as a result), and so does an ``inconsistent``
record with no located pair and no passage set aside. Relecture — the
pre-#4062 single-passage shape (``inconsistent`` + ``single_passage_unsat``)
is not silent: the old claim that the text contradicts itself stays
removed, but the limit renders in the same words as the ``undecided``
case. Those silent shapes are pinned here as SILENT; the no-token check
runs over every shape that renders.

Synthetic only — no key, no network, no corpus: the records are built by
hand over made-up moves.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

import argumentation_analysis.agents.core.reading.cross_passage as cp

_SID = re.compile(r"\bs\d+\b")
_SNAKE = re.compile(r"[a-z]+(?:_[a-z_]+)+")

_MODULE_PATH = (
    Path(cp.__file__)
    if not str(cp.__file__).endswith("__init__.py")
    else Path(cp.__file__).parent / "cross_passage.py"
)

# Every site that writes a ``reason`` into the cross-passage record. #3488
# item 113 — the table is closed over all of them, not only the builder: the
# phase's entry answers without a state, and the executor's failure sink
# rewrites a cut check in place.
_PACKAGE = _MODULE_PATH.parents[3]
_REASON_SOURCES = (
    (_MODULE_PATH, None),
    (
        _PACKAGE / "orchestration" / "invoke_callables.py",
        "_invoke_cross_passage_consistency",
    ),
    (
        _PACKAGE / "orchestration" / "state_writers.py",
        "_record_phase_failed_cross_passage",
    ),
)


def _string_parts(value: ast.expr) -> set:
    """The string constants an expression can evaluate to."""
    parts: set = set()
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, ast.Constant) and isinstance(item.value, str):
            parts.add(item.value)
        elif isinstance(item, ast.JoinedStr):
            stack.extend(
                part.value for part in item.values if isinstance(part, ast.Constant)
            )
        elif isinstance(item, ast.BinOp) and isinstance(item.op, ast.Add):
            stack.extend([item.left, item.right])
        elif isinstance(item, ast.IfExp):
            stack.extend([item.body, item.orelse])
    return parts


# The (status, reason) pairs that RENDER — the check did not reach a
# verdict (#4062), including the dynamic translation failure by a
# representative value, and the two #3683 keys the executor's failure sink
# writes (a check cut at its phase budget must not print its raw key).
_RENDERED_CASES = [
    ("unreachable", "no_first_reading_slots"),
    ("unreachable", "no_verbatim_quote_on_any_slot"),
    ("unreachable", "no_llm_translation_route"),
    ("unreachable", "translation_failed: RuntimeError"),
    ("unreachable", "translation_produced_no_formula"),
    ("unreachable", "translation_cut_at_token_limit"),
    ("undecided", "links_unsatisfiable"),
    ("undecided", "links_not_decided"),
    ("undecided", "the_reasoner_did_not_decide_a_pair_theory"),
    ("undecided", "some_pairs_not_opposed"),
    ("unreachable", "phase_budget_exceeded"),
    ("unreachable", "phase_failed"),
    ("undecided", ""),
]

# The shapes #4062 silences: no located pair, nothing to tell the writer.
# The ``inconsistent`` reason is a pre-#4062 key a recorded state still
# carries, with no passage set aside: it stays silent (the old claim that
# the text contradicts itself is not restored).
_SILENT_CASES = [
    ("checked", ""),
    ("inconsistent", "unsat_theory_without_a_decided_positioned_pair"),
]

_QUOTE_2 = "Le pilier repose sur un compte rendu non vérifié des échanges."
_QUOTE_1 = "La thèse soutient que la mesure a fait ses preuves."


def _moves() -> list:
    return [
        {
            "slot": "thesis",
            "kind": "claim",
            "quote": _QUOTE_1,
            "offset": 0,
        },
        {
            "slot": "pillar",
            "kind": "support",
            "quote": _QUOTE_2,
            "offset": 900,
        },
    ]


def _state(record: dict, moves: list | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        cross_passage_consistency=record,
        defining_moves={"moves": _moves() if moves is None else moves},
    )


def _record(status: str, reason: str, **extra) -> dict:
    base = {
        "status": status,
        "reason": reason,
        "checked": 12,
        "dropped_formulas": 0,
        "unquoted_slots": [],
        "pairs_decided": 0,
        "findings": [],
        "solo_unsat": [],
        "pairs_not_decided": 0,
        "passages_left_out": 0,
        "links_count": 0,
        "links_satisfiable": True,
        "reply_cut": 0,
        "candidate_pairs": 1,
        "basis": "cross_passage_consistency",
    }
    base.update(extra)
    return base


class TestNoTokenReachesTheWriter:
    """Parametrised over every rendered status × reason: the note carries
    no entry id and no snake_case token — RED on main, where the raw key
    and the ``s2`` id were printed."""

    @pytest.mark.parametrize(
        "status,reason", _RENDERED_CASES, ids=lambda v: str(v)[:40]
    )
    def test_the_note_carries_no_id_and_no_snake_token(
        self, status: str, reason: str
    ) -> None:
        record = _record(status, reason)
        if reason == "some_pairs_not_opposed":
            record["solo_unsat"] = ["s2"]
            record["pairs_not_decided"] = 1
        note = cp.cross_passage_note(_state(record))
        assert note, f"the note is empty for status={status!r}"
        assert not _SID.search(
            note
        ), f"an internal entry id reaches the writer: {_SID.search(note).group()!r}"
        assert not _SNAKE.search(
            note
        ), f"a raw token reaches the writer: {_SNAKE.search(note).group()!r}"

    def test_the_set_aside_passage_note_carries_the_quote(self) -> None:
        """A passage set aside (unsatisfiable alone) is named the way a
        located pair is: slot label, recorded quote between « », position in
        characters — never by its id, never as a contradiction."""
        record = _record(
            "undecided",
            "some_pairs_not_opposed",
            solo_unsat=["s2"],
            pairs_not_decided=1,
        )
        note = cp.cross_passage_note(_state(record))
        assert f"« {_QUOTE_2} »" in note
        assert "(position 900)" in note
        assert "pilier" in note  # the slot's reader name, not the id
        assert "non une contradiction du texte" in note

    def test_an_unresolvable_id_is_named_unlocalizable_never_printed(
        self,
    ) -> None:
        """A record whose id matches no move any more (a replay on a state
        that changed) still says something a reader can act on — the id
        itself never prints."""
        record = _record("undecided", "some_pairs_not_opposed", solo_unsat=["s7"])
        note = cp.cross_passage_note(_state(record))
        assert "localisable" in note
        assert "s7" not in note

    def test_non_tranche_is_spelled(self) -> None:
        record = _record("undecided", "the_reasoner_did_not_decide_a_pair_theory")
        note = cp.cross_passage_note(_state(record))
        assert "non tranché" in note
        assert "non tranche" not in note


class TestTheSilentShapes:
    """#4062 point 5 — the note returns text only for a located pair or for
    a check that did not reach a verdict. RED on main, where a checked
    record handed its « no contradiction » to the writer."""

    @pytest.mark.parametrize("status,reason", _SILENT_CASES, ids=lambda v: str(v)[:40])
    def test_no_located_pair_renders_nothing(self, status: str, reason: str) -> None:
        record = _record(status, reason, candidate_pairs=21)
        assert cp.cross_passage_note(_state(record)) == ""

    def test_an_old_checked_record_renders_nothing_either(self) -> None:
        """The retired batch fields of a recorded state change nothing."""
        record = _record("checked", "")
        record.pop("solo_unsat")
        record.update(
            {
                "single_passage_unsat": [],
                "cross_batch_pairs_not_decided": 10,
                "batches": 3,
                "candidate_pairs": 21,
            }
        )
        assert cp.cross_passage_note(_state(record)) == ""


class TestTheSetAsidePassageStillStatesTheLimit:
    """Relecture — a passage set aside as a translation failure is a LIMIT
    of the check: the record says so in the same words as the ``undecided``
    case, whether its status is ``undecided``, the historical
    ``inconsistent`` with no locatable pair (``single_passage_unsat``), or a
    ``checked`` record that still carries such a passage. The old claim
    that the text contradicts itself stays removed; a ``checked`` record
    with no passage set aside stays silent."""

    @staticmethod
    def _limit_lines(note: str) -> list:
        return [
            line
            for line in note.splitlines()
            if "mis de côté" in line or line.startswith("  — ")
        ]

    @staticmethod
    def _old_inconsistent(ids: list) -> dict:
        record = _record("inconsistent", "unsat_theory_including_single_passage: s2")
        record.pop("solo_unsat")
        record["single_passage_unsat"] = list(ids)
        return record

    def test_an_old_inconsistent_single_passage_record_states_the_limit(self):
        note = cp.cross_passage_note(_state(self._old_inconsistent(["s2"])))
        assert note, "the old record must state the limit, not fall silent"
        assert "non tranché" in note
        assert "non atteint" not in note
        assert "1 passage mis de côté" in note
        assert "non une contradiction du texte" in note
        assert f"« {_QUOTE_2} »" in note
        assert "(position 900)" in note
        # The old verdict is NOT restored: no located contradiction is
        # claimed for a single passage.
        assert "Le solveur établit une contradiction" not in note
        assert not _SID.search(note), _SID.search(note).group()
        assert not _SNAKE.search(note), _SNAKE.search(note).group()

    def test_the_old_inconsistent_record_speaks_the_same_words_as_undecided(self):
        old_note = cp.cross_passage_note(_state(self._old_inconsistent(["s2"])))
        new_note = cp.cross_passage_note(
            _state(_record("undecided", "some_pairs_not_opposed", solo_unsat=["s2"]))
        )
        assert self._limit_lines(old_note) == self._limit_lines(new_note)
        assert "non tranché" in old_note and "non tranché" in new_note

    def test_a_checked_record_carrying_a_set_aside_passage_is_not_silent(self):
        note = cp.cross_passage_note(_state(_record("checked", "", solo_unsat=["s2"])))
        assert note, "checked with a set-aside passage must state the limit"
        assert "non tranché" in note
        assert "1 passage mis de côté" in note
        assert "non une contradiction du texte" in note
        assert f"« {_QUOTE_2} »" in note
        assert "Le solveur établit une contradiction" not in note

    def test_a_checked_record_without_a_set_aside_passage_stays_silent(self):
        assert cp.cross_passage_note(_state(_record("checked", ""))) == ""
        record = _record("checked", "")
        record.pop("solo_unsat")
        record["single_passage_unsat"] = []
        assert cp.cross_passage_note(_state(record)) == ""

    def test_an_inconsistent_record_without_findings_nor_set_aside_stays_silent(self):
        record = _record(
            "inconsistent", "unsat_theory_without_a_decided_positioned_pair"
        )
        record.pop("solo_unsat")
        record["single_passage_unsat"] = []
        assert cp.cross_passage_note(_state(record)) == ""


class TestTheReasonTableIsClosed:
    """The coordinator's completeness control: walk the AST of every site
    that writes a ``reason`` and fail when one has no clause — RED on main,
    where no table exists."""

    @staticmethod
    def _reason_literals(source: str, function: str | None = None) -> set:
        """Every reason key written under ``source`` — in one function when
        named: a ``payload["reason"] =`` assignment or a literal
        ``{"reason": …}``."""
        tree = ast.parse(source)
        scopes = [tree]
        if function:
            scopes = [
                node
                for node in ast.walk(tree)
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.name == function
            ]
        literals = set()
        for scope in scopes:
            for node in ast.walk(scope):
                if isinstance(node, ast.Assign):
                    assigns_reason = any(
                        isinstance(t, ast.Subscript)
                        and isinstance(t.value, ast.Name)
                        and t.value.id == "payload"
                        and isinstance(t.slice, ast.Constant)
                        and t.slice.value == "reason"
                        for t in node.targets
                    )
                    if assigns_reason:
                        literals.update(_string_parts(node.value))
                if isinstance(node, ast.Dict):
                    for key, value in zip(node.keys, node.values):
                        if isinstance(key, ast.Constant) and key.value == "reason":
                            literals.update(_string_parts(value))
        return {
            lit.split(":", 1)[0].strip().rstrip(":").strip()
            for lit in literals
            if lit.strip()
        }

    def test_every_written_reason_has_a_clause(self) -> None:
        table = getattr(cp, "_REASON_CLAUSES", {})
        missing = {}
        for path, function in _REASON_SOURCES:
            written = self._reason_literals(path.read_text(encoding="utf-8"), function)
            assert written, (
                f"{path.name}:{function} — the AST walk found no reason there; "
                "the test is blind"
            )
            gap = sorted(written - set(table))
            if gap:
                missing[f"{path.name}:{function}"] = gap
        assert not missing, (
            f"reason keys without a French clause: {missing} — "
            "the note would print or drop them raw"
        )

    def test_every_clause_is_reader_words(self) -> None:
        """The table itself carries no token: translating a reason must
        never introduce what the reason key was banned for."""
        table = getattr(cp, "_REASON_CLAUSES", {})
        assert table, "no reason table on this module"
        for key, clause in table.items():
            assert not _SNAKE.search(clause), f"clause of {key!r} carries a token"
            assert not _SID.search(clause), f"clause of {key!r} carries an entry id"


class TestTheCountsSpeakTheirVerb:
    """#4062 — the count lines that still render agree with their verb.

    The coordinator's R1267 reading on #3872: with 21 pairs the note
    printed « 21 paires candidates **était** à opposer ». #4062 retired the
    checked sentence and the cross-batch sentence; the lines that remain
    (pairs not decided, passages set aside or left out) still count, and
    the verb still agrees with the count.
    """

    def test_the_singular_keeps_its_singular_verb(self) -> None:
        record = _record("undecided", "some_pairs_not_opposed", pairs_not_decided=1)
        note = cp.cross_passage_note(_state(record))
        assert "1 paire de passages n'a pas pu être décidée" in note

    def test_the_plural_agrees_with_the_count(self) -> None:
        record = _record("undecided", "some_pairs_not_opposed", pairs_not_decided=21)
        note = cp.cross_passage_note(_state(record))
        assert "21 paires de passages n'ont pas pu être décidées" in note

    def test_the_left_out_passages_agree_with_their_count(self) -> None:
        record = _record("undecided", "some_pairs_not_opposed", passages_left_out=2)
        note = cp.cross_passage_note(_state(record))
        assert "2 passages porteurs n'ont pas été traduits" in note


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
