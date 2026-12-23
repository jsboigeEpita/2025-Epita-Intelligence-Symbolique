# -*- coding: utf-8 -*-
"""#4062 — the cross-passage check asks for the links between names.

Measured on the recorded cycles (issue #4062, 2026-12-22): production found
2 of 54 planted contradictions and the four ``inconsistent`` records it
ever filed were all translation failures, while the same call plus one
``links`` rule found 54 of 54 — the translation prompt told the model not
to invent relations between passages, so « nobody was arrested » and «
four students were arrested » became two unrelated names, and a theory of
unrelated names is always satisfiable. The silence was then retold to the
reader as a result, and three times as a strength of the speech.

This file pins the repair on invented sentences: no key, no network, no
corpus, no JVM. The lens is a small FAITHFUL propositional double — it
parses ``!``, ``&&``, ``||``, ``=>``, ``<=>`` and parentheses and decides
by enumerating the atoms' assignments, so an UNSAT here is the solver's
own verdict on the same formulas Tweety would receive, never a guess about
the document. The witnesses were RED on the pre-#4062 head:

- two passages whose names are joined ONLY by a link give a located pair;
- the links are IN the theories the solver decides (the mutation control:
  without them, the first witness is red again);
- a passage unsatisfiable alone is counted, never reported;
- a ``checked`` record adds nothing to the Act II prompt;
- a reply cut at the token limit is counted, never read as "no
  contradiction";
- one call per document, the left-out passages counted;
- every contradicting pair is recorded, not only the farthest;
- unsatisfiable links alone make the check undecided;
- a record written before the change still loads.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import re
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Sequence

import pytest

from argumentation_analysis.agents.core.reading import (
    build_cross_passage_consistency,
    cross_passage_note,
)
from argumentation_analysis.orchestration.state_writers import (
    CAPABILITY_STATE_WRITERS,
)

# ---------------------------------------------------------------------------
# A small faithful propositional solver (no JVM): the same formulas, the
# same operators, decided by enumeration.
# ---------------------------------------------------------------------------

_ATOM = re.compile(r"[a-z][a-z0-9_]*")


class _Unparsable(Exception):
    """A formula the double cannot read: the reasoner's absence, not a verdict."""


def _tokens(formula: str) -> List[str]:
    tokens: List[str] = []
    i, n = 0, len(formula)
    while i < n:
        ch = formula[i]
        if ch.isspace():
            i += 1
            continue
        for op in ("<=>", "=>", "&&", "||"):
            if formula.startswith(op, i):
                tokens.append(op)
                i += len(op)
                break
        else:
            if ch in "!()":
                tokens.append(ch)
                i += 1
                continue
            match = _ATOM.match(formula, i)
            if match is None:
                raise _Unparsable(formula[:40])
            tokens.append(match.group(0))
            i = match.end()
    return tokens


def _parse(tokens: Sequence[str]) -> Any:
    pos = 0

    def peek() -> Optional[str]:
        return tokens[pos] if pos < len(tokens) else None

    def eat(expected: Optional[str] = None) -> str:
        nonlocal pos
        token = peek()
        if token is None or (expected is not None and token != expected):
            raise _Unparsable(" ".join(tokens))
        pos += 1
        return token

    def iff() -> Any:
        node = imp()
        while peek() == "<=>":
            eat()
            node = ("iff", node, imp())
        return node

    def imp() -> Any:
        node = disjunction()
        while peek() == "=>":
            eat()
            node = ("imp", node, disjunction())
        return node

    def disjunction() -> Any:
        node = conjunction()
        while peek() == "||":
            eat()
            node = ("or", node, conjunction())
        return node

    def conjunction() -> Any:
        node = negation()
        while peek() == "&&":
            eat()
            node = ("and", node, negation())
        return node

    def negation() -> Any:
        if peek() == "!":
            eat()
            return ("not", negation())
        if peek() == "(":
            eat()
            node = iff()
            eat(")")
            return node
        token = peek()
        if token is None or _ATOM.fullmatch(token) is None:
            raise _Unparsable(" ".join(tokens))
        eat()
        return ("atom", token)

    node = iff()
    if pos != len(tokens):
        raise _Unparsable(" ".join(tokens))
    return node


def _atoms(node: Any, seen: set) -> None:
    if node[0] == "atom":
        seen.add(node[1])
    elif node[0] == "not":
        _atoms(node[1], seen)
    else:
        _atoms(node[1], seen)
        _atoms(node[2], seen)


def _evaluate(node: Any, values: Dict[str, bool]) -> bool:
    kind = node[0]
    if kind == "atom":
        return values[node[1]]
    if kind == "not":
        return not _evaluate(node[1], values)
    if kind == "and":
        return _evaluate(node[1], values) and _evaluate(node[2], values)
    if kind == "or":
        return _evaluate(node[1], values) or _evaluate(node[2], values)
    if kind == "imp":
        return not _evaluate(node[1], values) or _evaluate(node[2], values)
    return _evaluate(node[1], values) == _evaluate(node[2], values)


def _satisfiable(formulas: Sequence[str]) -> Optional[bool]:
    """True/False when every assignment was tried; None when unreadable."""
    try:
        trees = [_parse(_tokens(f)) for f in formulas]
    except _Unparsable:
        return None
    atoms: set = set()
    for tree in trees:
        _atoms(tree, atoms)
    if len(atoms) > 12:  # pragma: no cover — the fixtures never reach this
        return None
    for bits in itertools.product((False, True), repeat=len(atoms)):
        values = dict(zip(sorted(atoms), bits))
        if all(_evaluate(tree, values) for tree in trees):
            return True
    return False


class _FaithfulPropositional:
    """The injected lens: a real propositional decision, UNSAT included."""

    def __init__(self) -> None:
        self.theories: List[str] = []

    def check_consistency(self, belief_set: str, logic_type: str = "propositional"):
        self.theories.append(belief_set)
        formulas = [line.strip() for line in belief_set.splitlines() if line.strip()]
        verdict = _satisfiable(formulas)
        return verdict, "" if verdict is None else ("SAT" if verdict else "UNSAT")


class _UndecidedLens:
    """A silent reasoner: the honest absence, never a False."""

    def check_consistency(self, belief_set: str, logic_type: str = "propositional"):
        return None, "Degraded"


# ---------------------------------------------------------------------------
# Invented sentences (no corpus content) and their translations.
# ---------------------------------------------------------------------------

_THESIS_QUOTE = (
    "La direction affirme qu'aucune personne n'a été interpellée pendant "
    "la manifestation."
)
_PILLAR_QUOTE = (
    "Le compte rendu de la préfecture indique que quatre étudiants ont été "
    "interpellés le même soir."
)
_THIRD_PILLAR_QUOTE = (
    "Une note interne confirme que trois délégués ont été interpellés à la "
    "même heure."
)

#: The link is the only thing that joins the two passages' names: « four
#: students were arrested » IMPLIES « somebody was arrested », by the
#: meaning of the words alone, in any text and at any time.
_LINK = "four_students_interpellated => anybody_interpellated"
_SECOND_LINK = "three_delegates_interpellated => anybody_interpellated"


def _moves(*entries: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [dict(entry) for entry in entries]


def _move(slot: str, quote: str, offset: int) -> Dict[str, Any]:
    return {"kind": "claim", "slot": slot, "quote": quote, "offset": offset}


def _state(moves: List[Dict[str, Any]], record: Optional[dict] = None) -> Any:
    return SimpleNamespace(
        defining_moves={"moves": moves, "status": "ok", "basis": "first_reading"},
        cross_passage_consistency=(
            record
            if record is not None
            else {
                "status": "unreachable",
                "reason": "",
                "checked": 0,
                "findings": [],
                "basis": "cross_passage_consistency",
            }
        ),
    )


def _two_passage_state() -> Any:
    return _state(
        [
            _move("thesis", _THESIS_QUOTE, 0),
            _move("pillar", _PILLAR_QUOTE, 20400),
        ]
    )


def _translator(formulas: Dict[str, List[str]], links: Optional[List[str]] = None):
    """A deterministic translator: the call's passages answer their own
    formulas, and ONE ``links`` key answers the link list — the reply shape
    the #4062 prompt asks for."""

    async def llm(prompt: str) -> str:
        answer: Dict[str, Any] = {}
        for pid, passage_formulas in formulas.items():
            if f"Passage {pid}:\n" in prompt:
                answer[pid] = list(passage_formulas)
        if links is not None:
            answer["links"] = list(links)
        return json.dumps(answer)

    return llm


class _CutTranslator:
    """A reply cut at the token limit, named by its OWN finish reason."""

    def __init__(self, reply: str) -> None:
        self._reply = reply
        self.last_finish_reason = "length"

    async def __call__(self, prompt: str) -> str:
        return self._reply


def _through_production(moves: List[Dict[str, Any]], llm: Any, lens: Any) -> Any:
    """Builder → the capability's state writer: the only path a recorded
    state ever takes."""
    state = _state(moves)
    output = asyncio.run(build_cross_passage_consistency(state, llm, bridge=lens))
    CAPABILITY_STATE_WRITERS["cross_passage_consistency"](output, state, {})
    return state


class TestTheLinksFieldItselfIsPartOfTheReply:
    """Relecture de la PR: ``links`` absent, null, d'un mauvais type ou
    illisible élément par élément devenait ``[]``, et une théorie de noms
    sans lien est toujours SAT — la réponse illisible se lisait donc
    ``checked``, c'est-à-dire « aucune contradiction », alors que le champ
    demandé par la règle n'avait pas été rendu. Le témoin: deux formules
    SAT, aucun lien, verdict non ``checked``. Le contrôle: ``links: []``
    explicitement valide, verdict ``checked``."""

    @staticmethod
    def _payload(formulas: Dict[str, Any], **extra: Any) -> Dict[str, Any]:
        reply: Dict[str, Any] = dict(formulas)
        reply.update(extra)
        return reply

    _REPLIES = [
        # The key the rule asks for is not in the reply at all.
        _payload({"s1": ["p"], "s2": ["q"]}),
        # Null, a scalar, an object: none of them is the asked list.
        _payload({"s1": ["p"], "s2": ["q"]}, links=None),
        _payload({"s1": ["p"], "s2": ["q"]}, links="p => q"),
        _payload({"s1": ["p"], "s2": ["q"]}, links={"p": "q"}),
        # A NON-empty list whose every element is unreadable: the model
        # tried to name links; the empty list it collapses to is not the
        # explicit empty list the rule calls a good answer.
        _payload({"s1": ["p"], "s2": ["q"]}, links=[None, 3, {"a": 1}]),
        _payload({"s1": ["p"], "s2": ["q"]}, links=["", "   "]),
    ]

    @pytest.mark.parametrize(
        "reply",
        [json.dumps(p) for p in _REPLIES],
        ids=[
            "absent",
            "null",
            "scalar",
            "object",
            "unreadable_elements",
            "blank_strings_only",
        ],
    )
    def test_an_unreadable_links_field_never_reads_checked(self, reply: str):
        async def llm(prompt: str) -> str:
            return reply

        result = asyncio.run(
            build_cross_passage_consistency(
                _two_passage_state(), llm, bridge=_FaithfulPropositional()
            )
        )
        assert result["status"] == "undecided"
        assert result["reason"] == "links_field_unreadable"
        assert result["links_legible"] is False
        assert result["findings"] == []
        # The gap is COUNTED, never a silent zero: every candidate pair is
        # not decided, and none was opposed.
        assert result["candidate_pairs"] == 1
        assert result["pairs_decided"] == 0
        assert result["pairs_not_decided"] == 1
        # The named absence reaches the writer, in reader words.
        state = _two_passage_state()
        state.cross_passage_consistency = result
        note = cross_passage_note(state)
        assert "non tranché" in note
        assert "links_field_unreadable" not in note
        assert "liens de sens" in note

    def test_an_explicit_empty_links_list_is_still_checked(self):
        """The control: the same two SAT formulas, the asked key present
        and explicitly empty — the good answer the rule names. Without this
        control the witness above would be red on any reply."""

        async def llm(prompt: str) -> str:
            return json.dumps({"s1": ["p"], "s2": ["q"], "links": []})

        state = _through_production(
            [
                _move("thesis", _THESIS_QUOTE, 0),
                _move("pillar", _PILLAR_QUOTE, 20400),
            ],
            llm,
            _FaithfulPropositional(),
        )
        record = state.cross_passage_consistency
        assert record["status"] == "checked"
        assert record["links_legible"] is True
        assert record["links_count"] == 0
        assert record["pairs_decided"] == 1
        assert record["pairs_not_decided"] == 0
        # … and ``checked`` still says nothing to the writer, through the
        # real state writer.
        assert cross_passage_note(state) == ""

    def test_a_mixed_links_list_with_one_unreadable_entry_is_not_legible(self):
        """Relecture 2: ``["p => q", null]`` — one legible link and one
        unreadable entry — is NOT a legible field. The legible link alone
        leaves the two SAT formulas satisfiable (pre-fix: ``checked``), or
        would decide a pair, while part of what the model tried to name is
        lost: the contract is every entry a non-empty string, or the list
        explicitly empty. Anything else -> undecided, counted, never
        ``checked``."""
        result = asyncio.run(
            build_cross_passage_consistency(
                _two_passage_state(),
                _translator({"s1": ["p"], "s2": ["q"]}, ["p => q", None]),
                bridge=_FaithfulPropositional(),
            )
        )
        assert result["status"] == "undecided"
        assert result["reason"] == "links_field_unreadable"
        assert result["links_legible"] is False
        assert result["findings"] == []
        assert result["pairs_decided"] == 0
        assert result["pairs_not_decided"] == result["candidate_pairs"] == 1

    @pytest.mark.parametrize(
        "mixed",
        [
            [_LINK, None],
            [_LINK, 3],
            [_LINK, ""],
            [_LINK, "   "],
            [_LINK, {"a": 1}],
        ],
        ids=["null", "number", "empty_string", "blank_string", "object"],
    )
    def test_every_entry_must_be_a_non_empty_string(self, mixed):
        """The contract is per entry: the same mixed list with any unreadable
        entry beside a real link never produces a verdict."""
        result = asyncio.run(
            build_cross_passage_consistency(
                _two_passage_state(),
                _translator(
                    {
                        "s1": ["!anybody_interpellated"],
                        "s2": ["four_students_interpellated"],
                    },
                    mixed,
                ),
                bridge=_FaithfulPropositional(),
            )
        )
        assert result["links_legible"] is False
        assert result["status"] == "undecided"
        assert result["reason"] == "links_field_unreadable"
        assert result["pairs_not_decided"] == 1
        assert result["findings"] == []

    def test_a_links_list_of_non_empty_strings_is_legible(self):
        """The positive half of the contract: a list whose EVERY entry is a
        non-empty string is legible; the links join the theories and the
        pair is located."""
        result = asyncio.run(
            build_cross_passage_consistency(
                _two_passage_state(),
                _translator(
                    {
                        "s1": ["!anybody_interpellated"],
                        "s2": ["four_students_interpellated"],
                    },
                    [_LINK],
                ),
                bridge=_FaithfulPropositional(),
            )
        )
        assert result["links_legible"] is True
        assert result["links_count"] == 1
        assert result["status"] == "inconsistent"
        assert len(result["findings"]) == 1

    def test_a_transport_error_counts_every_candidate_pair_undecided(self):
        """A route that raises decides nothing: the record cannot publish
        zero pairs undecided while pairs were in front of the check."""

        class _Exploding:
            async def __call__(self, prompt: str) -> str:
                raise RuntimeError("route down")

        result = asyncio.run(
            build_cross_passage_consistency(
                _two_passage_state(), _Exploding(), bridge=_FaithfulPropositional()
            )
        )
        assert result["status"] == "unreachable"
        assert result["reason"] == "translation_failed: RuntimeError"
        assert result["candidate_pairs"] == 1
        assert result["pairs_not_decided"] == 1
        assert result["pairs_decided"] == 0

    def test_a_reply_with_no_formula_counts_every_candidate_pair_undecided(self):
        """An empty answer decides nothing either: the zero of
        ``pairs_not_decided`` would otherwise read as full coverage."""

        async def llm(prompt: str) -> str:
            return "{}"

        result = asyncio.run(
            build_cross_passage_consistency(
                _two_passage_state(), llm, bridge=_FaithfulPropositional()
            )
        )
        assert result["status"] == "unreachable"
        assert result["reason"] == "translation_produced_no_formula"
        assert result["candidate_pairs"] == 1
        assert result["pairs_not_decided"] == 1
        assert result["pairs_decided"] == 0

    def test_no_translation_route_counts_every_candidate_pair_undecided(self):
        result = asyncio.run(
            build_cross_passage_consistency(
                _two_passage_state(), None, bridge=_FaithfulPropositional()
            )
        )
        assert result["reason"] == "no_llm_translation_route"
        assert result["candidate_pairs"] == 1
        assert result["pairs_not_decided"] == 1


class TestAPassageFormulaListIsLegiblePerElement:
    """Relecture de la PR — une liste de formules partiellement illisible
    restait acceptée : ``["p", " "]`` gardait ``p`` sans compter l'élément
    perdu, et ``s1: ["p", " "]`` + ``s2: ["q"]`` + ``links: []`` rendait
    ``checked`` avec ``dropped_formulas=0``. ``str(f)`` envoyait en plus
    ``None`` ou ``3`` au solveur comme du texte. Le même contrat par élément
    que ``links`` s'applique : une liste de passage n'est lisible que si
    elle est non vide et que CHAQUE entrée est une chaîne non vide ; sinon
    le passage est compté dans ``dropped_formulas``, reste hors de toute
    paire, et ses paires sont indécidées — comme un passage entièrement
    absent."""

    def test_the_reviewers_case_never_reads_checked(self):
        """The reviewer's exact case: ``s1: ["p", " "]``, ``s2: ["q"]``,
        ``links: []``, SAT solver."""
        lens = _FaithfulPropositional()
        result = asyncio.run(
            build_cross_passage_consistency(
                _two_passage_state(),
                _translator({"s1": ["p", " "], "s2": ["q"]}, []),
                bridge=lens,
            )
        )
        assert result["status"] == "undecided"
        assert result["reason"] == "some_pairs_not_opposed"
        assert result["dropped_formulas"] == 1
        assert result["pairs_decided"] == 0
        assert result["pairs_not_decided"] == 1
        assert result["candidate_pairs"] == 1
        assert result["findings"] == []
        assert result["solo_unsat"] == []
        # The illegible passage stays out of every theory the solver saw.
        assert not any(
            "p" in line.split() for t in lens.theories for line in t.splitlines()
        )
        state = _two_passage_state()
        state.cross_passage_consistency = result
        note = cross_passage_note(state)
        assert "non tranché" in note
        assert "1 passage(s) sans traduction exploitable" in note
        assert "1 paire de passages n'a pas pu être décidée" in note

    @pytest.mark.parametrize(
        "bad",
        [None, 3],
        ids=["null", "number"],
    )
    def test_a_null_or_a_number_is_not_coerced_into_a_formula(self, bad: Any):
        lens = _FaithfulPropositional()
        result = asyncio.run(
            build_cross_passage_consistency(
                _two_passage_state(),
                _translator({"s1": ["p", bad], "s2": ["q"]}, []),
                bridge=lens,
            )
        )
        assert result["status"] == "undecided"
        assert result["dropped_formulas"] == 1
        assert result["pairs_decided"] == 0
        assert result["pairs_not_decided"] == 1
        # ``str(None)`` / ``str(3)`` must never reach the solver as atoms.
        theories = "\n".join(lens.theories)
        assert "None" not in theories
        assert "3" not in theories
        assert "p" not in theories.split()

    def test_a_reply_of_only_valid_formulas_is_still_checked(self):
        """The positive control: a list whose EVERY entry is a non-empty
        string is legible and the pair is decided."""
        state = _through_production(
            [
                _move("thesis", _THESIS_QUOTE, 0),
                _move("pillar", _PILLAR_QUOTE, 20400),
            ],
            _translator({"s1": ["p"], "s2": ["q"]}, []),
            _FaithfulPropositional(),
        )
        record = state.cross_passage_consistency
        assert record["status"] == "checked"
        assert record["dropped_formulas"] == 0
        assert record["pairs_decided"] == 1
        assert record["pairs_not_decided"] == 0
        assert cross_passage_note(state) == ""

    def test_an_illegible_passage_stays_out_of_every_pair(self):
        """Three positioned carriers, the middle one with a blank entry in
        its list: it is dropped, the other two are still decided, and the
        two pairs that need it are counted undecided — never ``checked``."""
        state = _state(
            [
                _move("thesis", _THESIS_QUOTE, 0),
                _move("mechanism", _THIRD_PILLAR_QUOTE, 1200),
                _move("pillar", _PILLAR_QUOTE, 20400),
            ]
        )
        lens = _FaithfulPropositional()
        result = asyncio.run(
            build_cross_passage_consistency(
                state,
                _translator({"s1": ["p"], "s2": ["q", " "], "s3": ["r"]}, []),
                bridge=lens,
            )
        )
        assert result["status"] == "undecided"
        assert result["reason"] == "some_pairs_not_opposed"
        assert result["dropped_formulas"] == 1
        assert result["candidate_pairs"] == 3
        assert result["pairs_decided"] == 1
        assert result["pairs_not_decided"] == 2
        # ``q`` (the legible half of s2's list) never reaches a theory either.
        assert "q" not in "\n".join(lens.theories).split()


class TestTheLinksJoinTheNames:
    def test_two_passages_joined_only_by_a_link_give_a_located_pair(self):
        """The issue's first witness: the two passages' names are unrelated
        (``nobody_interpellated`` vs ``four_students_interpellated``), only
        the link makes them contradict — the production prompt forbade the
        link, so the theory was SAT and nothing was located."""
        lens = _FaithfulPropositional()
        result = asyncio.run(
            build_cross_passage_consistency(
                _two_passage_state(),
                _translator(
                    {
                        "s1": ["!anybody_interpellated"],
                        "s2": ["four_students_interpellated"],
                    },
                    [_LINK],
                ),
                bridge=lens,
            )
        )
        assert result["status"] == "inconsistent"
        assert len(result["findings"]) == 1
        finding = result["findings"][0]
        assert {finding["left"]["slot"], finding["right"]["slot"]} == {
            "thesis",
            "pillar",
        }
        assert finding["left"]["quote"] == _THESIS_QUOTE
        assert finding["right"]["quote"] == _PILLAR_QUOTE
        assert finding["gap"] == 20400
        assert result["pairs_decided"] == 1
        assert result["pairs_not_decided"] == 0

    def test_the_links_are_in_the_theory_the_solver_decides(self):
        """The mutation control: the pair's theory carries the link. Remove
        the links from the theories and the first witness is red again —
        SAT, no finding, no location."""
        lens = _FaithfulPropositional()
        asyncio.run(
            build_cross_passage_consistency(
                _two_passage_state(),
                _translator(
                    {
                        "s1": ["!anybody_interpellated"],
                        "s2": ["four_students_interpellated"],
                    },
                    [_LINK],
                ),
                bridge=lens,
            )
        )
        pair_theory = [
            t
            for t in lens.theories
            if "four_students_interpellated" in t and "anybody_interpellated" in t
        ]
        assert pair_theory, "the pair's theory never reached the solver"
        assert any(
            _LINK in theory and "!anybody_interpellated" in theory
            for theory in pair_theory
        ), "the link is not in the theory the solver decides"

    def test_unsatisfiable_links_alone_make_the_check_undecided(self):
        """A links list that contradicts itself is a translation failure of
        the links: set aside, undecided — never a verdict built on it."""
        result = asyncio.run(
            build_cross_passage_consistency(
                _two_passage_state(),
                _translator(
                    {"s1": ["p"], "s2": ["q"]},
                    ["meeting_open", "!meeting_open"],
                ),
                bridge=_FaithfulPropositional(),
            )
        )
        assert result["status"] == "undecided"
        assert result["reason"] == "links_unsatisfiable"
        assert result["findings"] == []
        assert result["pairs_decided"] == 0
        assert result["pairs_not_decided"] == 1

    def test_a_name_collision_without_a_link_is_still_no_false_pair(self):
        """The control the repair must not lose: two translations that do
        NOT share a meaning make no contradiction — a SAT theory creates
        nothing, and the check says nothing to the writer."""
        state = _two_passage_state()
        result = asyncio.run(
            build_cross_passage_consistency(
                state,
                _translator({"s1": ["p"], "s2": ["q"]}, []),
                bridge=_FaithfulPropositional(),
            )
        )
        assert result["status"] == "checked"
        assert result["findings"] == []
        state.cross_passage_consistency = result
        assert cross_passage_note(state) == ""


class TestAPassageUnsatisfiableAlone:
    def test_it_is_counted_never_reported(self):
        """The issue's second witness: a reply that makes one passage
        unsatisfiable alone is a translation failure. It never makes the
        record inconsistent, and the passage is counted."""
        moves = [
            _move("thesis", _THESIS_QUOTE, 0),
            _move("pillar", _PILLAR_QUOTE, 20400),
        ]
        lens = _FaithfulPropositional()
        state = _through_production(
            moves,
            _translator({"s1": ["p", "!p"], "s2": ["q"]}, []),
            lens,
        )
        record = state.cross_passage_consistency
        assert record["status"] != "inconsistent"
        assert record["status"] == "undecided"
        assert record["findings"] == []
        assert record["solo_unsat"] == ["s1"]
        assert record["pairs_not_decided"] == 1
        note = cross_passage_note(state)
        assert note, "an undecided record renders its named absence"
        assert "non tranché" in note
        assert "interne à un seul passage" not in note
        assert "1 passage mis de côté" in note
        assert "non une contradiction du texte" in note
        assert "1 paire de passages n'a pas pu être décidée" in note

    def test_the_note_names_the_set_aside_passage_like_a_pair(self):
        """The set-aside passage keeps its slot, quote and position — the
        words a reader can act on — and is never called a contradiction of
        the text."""
        moves = [
            _move("thesis", _THESIS_QUOTE, 0),
            _move("pillar", _PILLAR_QUOTE, 20400),
        ]
        state = _through_production(
            moves,
            _translator({"s1": ["p", "!p"], "s2": ["q"]}, []),
            _FaithfulPropositional(),
        )
        note = cross_passage_note(state)
        assert f"« {_THESIS_QUOTE} » (position 0)" in note
        assert "la thèse" in note
        assert "s1" not in note


class TestCheckedSaysNothingToTheWriter:
    def test_a_checked_record_adds_nothing_to_the_act2_prompt(self):
        """The issue's third witness: a checked record's verdict never
        reaches the Act II prompt. On main the note handed « Contrôle
        atteint : le solveur n'établit aucune contradiction » to the
        writer, and the writer retold it as a strength of the speech."""
        from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
            build_act2_evidence,
            build_act2_prompt,
        )

        state = _through_production(
            [
                _move("thesis", _THESIS_QUOTE, 0),
                _move("pillar", _PILLAR_QUOTE, 20400),
            ],
            _translator({"s1": ["p"], "s2": ["q"]}, []),
            _FaithfulPropositional(),
        )
        assert state.cross_passage_consistency["status"] == "checked"
        assert cross_passage_note(state) == ""
        evidence = build_act2_evidence(state)
        assert evidence.cross_passage == ""
        prompt = build_act2_prompt(evidence)
        assert "COHÉRENCE ENTRE PASSAGES" not in prompt

    def test_a_located_pair_still_reaches_the_act2_prompt(self):
        """The control: the section is not gone — a located pair is still
        woven into the prompt, quotes and positions included."""
        from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
            build_act2_evidence,
            build_act2_prompt,
        )

        state = _through_production(
            [
                _move("thesis", _THESIS_QUOTE, 0),
                _move("pillar", _PILLAR_QUOTE, 20400),
            ],
            _translator(
                {
                    "s1": ["!anybody_interpellated"],
                    "s2": ["four_students_interpellated"],
                },
                [_LINK],
            ),
            _FaithfulPropositional(),
        )
        prompt = build_act2_prompt(build_act2_evidence(state))
        assert "COHÉRENCE ENTRE PASSAGES" in prompt
        assert _THESIS_QUOTE in prompt
        assert _PILLAR_QUOTE in prompt

    def test_an_old_checked_record_adds_nothing_either(self):
        """A record written before the change (its count, its sentences)
        renders nothing too: the repair must silence the whole branch, not
        only the new records."""
        state = _state(
            [_move("thesis", _THESIS_QUOTE, 0), _move("pillar", _PILLAR_QUOTE, 20400)],
            record={
                "status": "checked",
                "reason": "",
                "checked": 21,
                "dropped_formulas": 0,
                "unquoted_slots": [],
                "pairs_decided": 21,
                "findings": [],
                "single_passage_unsat": [],
                "cross_batch_pairs_not_decided": 0,
                "batches": 3,
                "candidate_pairs": 21,
                "basis": "cross_passage_consistency",
            },
        )
        assert cross_passage_note(state) == ""


class TestTheReplyItself:
    def test_a_reply_cut_at_the_token_limit_is_counted_never_a_verdict(self):
        """A cut answer is a missing passage: the record says the cut, the
        pairs are undecided, and the status is not ``checked`` — the
        silence of a truncated reply is never read as "no contradiction".
        The signal is the call's OWN finish reason, the same channel the
        first reading reads (#3658 item 36d)."""
        state = _two_passage_state()
        result = asyncio.run(
            build_cross_passage_consistency(
                state,
                _CutTranslator('{"s1": ["p"], "s2": ["q"]'),
                bridge=_FaithfulPropositional(),
            )
        )
        assert result["status"] != "checked"
        assert result["reply_cut"] == 1
        assert result["reason"] == "translation_cut_at_token_limit"
        assert result["pairs_not_decided"] == 1
        state.cross_passage_consistency = result
        assert "coupée à la limite de longueur" in cross_passage_note(state)

    def test_one_call_per_document_and_the_left_out_passages_are_counted(self):
        """One call takes the whole carrier set up to the declared cap; the
        thesis is kept first; the rest is left out, counted, and their
        pairs stay undecided — never read as "no contradiction"."""
        quotes = [
            f"Pilier synthétique numéro {index} du dossier." for index in range(1, 14)
        ]
        moves = [_move("thesis", _THESIS_QUOTE, 0)] + [
            _move("pillar", quote, 200 * (index + 1))
            for index, quote in enumerate(quotes)
        ]
        prompts: List[str] = []

        async def llm(prompt: str) -> str:
            prompts.append(prompt)
            answer: Dict[str, Any] = {"links": []}
            for pid in (f"s{index + 1}" for index in range(14)):
                if f"Passage {pid}:\n" in prompt:
                    answer[pid] = [f"claim{pid}"]
            return json.dumps(answer)

        state = _state(moves)
        result = asyncio.run(
            build_cross_passage_consistency(state, llm, bridge=_FaithfulPropositional())
        )
        assert len(prompts) == 1
        assert _THESIS_QUOTE in prompts[0]
        assert result["passages_left_out"] == 2
        assert result["status"] == "undecided"
        assert result["reason"] == "some_pairs_not_opposed"
        assert result["findings"] == []
        assert result["candidate_pairs"] == 91
        assert result["pairs_decided"] == 66
        assert result["pairs_not_decided"] == 25

    def test_every_decided_pair_is_recorded_not_only_the_farthest(self):
        """A document whose thesis contradicts two different pillars, both
        through the links: both pairs are findings."""
        moves = [
            _move("thesis", _THESIS_QUOTE, 0),
            _move("pillar", _PILLAR_QUOTE, 600),
            _move("pillar", _THIRD_PILLAR_QUOTE, 1200),
        ]
        result = asyncio.run(
            build_cross_passage_consistency(
                _state(moves),
                _translator(
                    {
                        "s1": ["!anybody_interpellated"],
                        "s2": ["four_students_interpellated"],
                        "s3": ["three_delegates_interpellated"],
                    },
                    [_LINK, _SECOND_LINK],
                ),
                bridge=_FaithfulPropositional(),
            )
        )
        assert result["status"] == "inconsistent"
        assert len(result["findings"]) == 2
        assert result["pairs_decided"] == 3
        assert {f["right"]["quote"] for f in result["findings"]} == {
            _PILLAR_QUOTE,
            _THIRD_PILLAR_QUOTE,
        }


class TestTheSilentReasonerAndTheOldRecords:
    def test_a_silent_reasoner_stays_an_absence(self):
        result = asyncio.run(
            build_cross_passage_consistency(
                _two_passage_state(),
                _translator({"s1": ["p"], "s2": ["!p"]}, []),
                bridge=_UndecidedLens(),
            )
        )
        assert result["status"] == "undecided"
        assert result["findings"] == []
        state = _two_passage_state()
        state.cross_passage_consistency = result
        assert "non tranché" in cross_passage_note(state)

    def test_records_written_before_the_change_still_load(self):
        """The retired fields (``batches``, ``cross_batch_pairs_not_decided``,
        ``single_passage_unsat``) are not written any more, but a recorded
        state still carries them: the note reads them, crashes on nothing,
        and never retells the old single-passage verdict."""
        old_undecided = _state(
            [_move("thesis", _THESIS_QUOTE, 0), _move("pillar", _PILLAR_QUOTE, 20400)],
            record={
                "status": "undecided",
                "reason": "the_reasoner_did_not_decide_a_batch_theory",
                "checked": 9,
                "dropped_formulas": 0,
                "unquoted_slots": [],
                "pairs_decided": 0,
                "findings": [],
                "single_passage_unsat": [],
                "cross_batch_pairs_not_decided": 10,
                "batches": 3,
                "candidate_pairs": 21,
                "basis": "cross_passage_consistency",
            },
        )
        note = cross_passage_note(old_undecided)
        assert note
        assert "non tranché" in note
        assert "10 paires" in note
        assert "n'ont pas pu être décidées" in note

        old_single_passage = _state(
            [_move("thesis", _THESIS_QUOTE, 0), _move("pillar", _PILLAR_QUOTE, 20400)],
            record={
                "status": "inconsistent",
                "reason": "unsat_theory_including_single_passage: s2",
                "checked": 9,
                "dropped_formulas": 0,
                "unquoted_slots": [],
                "pairs_decided": 0,
                "findings": [],
                "single_passage_unsat": ["s2"],
                "cross_batch_pairs_not_decided": 0,
                "batches": 1,
                "candidate_pairs": 1,
                "basis": "cross_passage_consistency",
            },
        )
        note = cross_passage_note(old_single_passage)
        # Relecture — the old contradiction verdict is NOT restored, but the
        # limit is stated: the check did not conclude and one passage was set
        # aside because its translation contradicts itself.
        assert "Le solveur établit une contradiction" not in note
        assert "non tranché" in note
        assert "1 passage mis de côté" in note
        assert "non une contradiction du texte" in note
        assert f"« {_PILLAR_QUOTE} »" in note
        assert "s2" not in note

    def test_a_record_with_no_status_at_all_is_still_no_block(self):
        assert cross_passage_note({}) == ""
        assert cross_passage_note(object()) == ""


if __name__ == "__main__":  # pragma: no cover
    pytest.main([__file__, "-v"])
