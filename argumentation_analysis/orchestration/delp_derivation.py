# -*- coding: utf-8 -*-
"""The DeLP derivation, line by line, joined to the units and the FOL formulas
(#3545, item 94b).

The defect this closes
----------------------
The DeLP phase recorded, per program line, the inventory ids that line was
derived from (#3845: ``program_sources``). **Nothing read that join**: a
recorded state could say WHICH units a rule cites, and no state could say
whether the FOL translator formalised those same units. The derivation was in
the record and stopped there.

What this reader holds, and what it refuses
-------------------------------------------
* **One derivation per PROGRAM LINE.** The record carries one source list per
  line, and a rule's premises and its conclusion share it. A per-literal
  split would be invented, so there is none: the coverage is the line's.
* **The join is by RECORDED field, never by a repair.** The argument's own
  ``source_quote`` is looked for verbatim in the unit's text. A second,
  stricter reading is kept beside it — the unit's own provenance quote must
  EQUAL the argument's — and the two are reported apart, because a quote that
  several units contain joins more than one of them.
* **An absence is named.** A line with no source list (``unsourced``), a
  source that joins no unit (``unjoined``), a unit the FOL translator never
  formalised (``none``) — none of them is a zero.

The inventory
-------------
The ids are the translator's own (``structured_arg_translator._build_inventory``):
the arguments are cleaned (strip, drop the empty) over ALL of them and THEN
capped at ``_MAX_INVENTORY`` (40 since #4059). A reader that capped first would number the
same ids differently as soon as one argument is blank, so the cap is imported
from the translator instead of being written here.

Privacy
-------
The formulas and the unit texts are content-derived. This module carries them
because the derivation needs them; whatever PRINTS them (the census) prints
counts and opaque ids only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from argumentation_analysis.orchestration.selection import merged_population_units
from argumentation_analysis.orchestration.structured_arg_translator import (
    _MAX_INVENTORY,
)

#: A strict rule (``head <- body.``) or a defeasible one (``head -< body.``).
#: The head is everything before the arrow, spaces included: the translator
#: writes a head of two arguments as ``p(a, b)`` (#3921 — ``[^ ]+`` read such
#: a rule as ``other``).
RULE_LINE = re.compile(r"^(?P<head>.+?)\s+(?P<arrow><-|-<)\s+(?P<body>.+)\.$")

#: A fact (``atom.``), with the flat-argument shape the translator writes and
#: the strong negation its validator admits (``~p(a).``, #3921).
FACT_LINE = re.compile(r"^(?P<atom>~?[A-Za-z_][A-Za-z0-9_]*(?:\([^()]*\))?)\.$")

#: The coverage a line can carry, by the join of record (the quote found
#: verbatim in a unit's text).
COVER_ALL = "all"
COVER_SOME = "some"
COVER_NONE = "none"
COVER_UNJOINED = "unjoined"
COVER_UNSOURCED = "unsourced"

#: What the stricter control (the unit's own provenance quote) adds: a line
#: whose sources do not all join one unit each is a PARTIAL join, and says so
#: instead of reading as a coverage.
COVER_PARTIAL_JOIN = "partial_join"

KIND_RULE = "rule"
KIND_FACT = "fact"
KIND_OTHER = "other"

#: The arrow of a defeasible rule. The other arrow, ``<-``, is strict; a fact
#: carries none.
DEFEASIBLE_ARROW = "-<"

#: A literal as the translator writes it: an optional strong negation, an
#: ASCII predicate, an optional argument list. Uppercase arguments are
#: variables (DeLP syntax).
DELP_LITERAL = re.compile(
    r"^\s*(?P<neg>~?)\s*(?P<pred>[a-z_][A-Za-z0-9_]*)\s*(?:\((?P<args>[^()]*)\))?"
)

#: A parsed literal: its negation, its predicate, its arguments.
DelpLiteral = Tuple[bool, str, Tuple[str, ...]]


def delp_literal(text: str) -> Optional[DelpLiteral]:
    """A literal's negation, predicate and arguments, or ``None``."""
    match = DELP_LITERAL.match(text or "")
    if not match:
        return None
    args = match.group("args")
    arguments = (
        tuple(part.strip() for part in args.split(","))
        if args is not None and args.strip()
        else ()
    )
    return match.group("neg") == "~", match.group("pred"), arguments


def delp_unifies(head: DelpLiteral, query: DelpLiteral) -> bool:
    """Same predicate, same arity, and every argument pair equal or a variable.

    Polarity is NOT compared: a head on the complement of the query is the
    other camp of the same question, and the caller reads it as such.
    """
    if head[1] != query[1] or len(head[2]) != len(query[2]):
        return False
    return all(
        left == right or left[:1].isupper() or right[:1].isupper()
        for left, right in zip(head[2], query[2])
    )


def delp_head(line: str) -> Optional[DelpLiteral]:
    """The head of a program line: before the arrow of a rule, the fact itself."""
    head = re.split(r"<-|-<", line, maxsplit=1)[0]
    return delp_literal(head)


def strict_program_heads(lines: Sequence[str]) -> List[DelpLiteral]:
    """The heads of the program's FACTS and STRICT rules, in line order.

    A literal that heads a fact or a ``<-`` rule is warranted by
    construction: no defeasible argument can even form against it. A literal
    that only heads a ``-<`` rule is the dialectic's to settle.
    """
    return [
        head
        for head in (
            delp_head(line.strip()) for line in lines if DEFEASIBLE_ARROW not in line
        )
        if head is not None
    ]


def strict_knowledge_decides(query: str, strict_heads: Sequence[DelpLiteral]) -> bool:
    """True when the query's literal — or its complement — heads a strict line.

    Such a query names no dialectical decision, in either camp: nothing
    defeasible was weighed. Readers that say what the DIALECTIC decided
    (the convergence lens, Act III's verdicts) must leave it out; a query
    that only unifies with a ``-<`` head stays theirs.
    """
    parsed = delp_literal(query)
    return parsed is not None and any(
        delp_unifies(head, parsed) for head in strict_heads
    )


@dataclass(frozen=True)
class DelpContest:
    """One question the program argues both ways (#4377).

    ``pro`` and ``con`` are RAW line numbers of the program: the rules whose
    head is the query's literal, and those whose head is its complement, kept
    only when their conditions hold.
    """

    query: DelpLiteral
    answer: str
    pro: Tuple[int, ...]
    con: Tuple[int, ...]


def _body_literals(line: str) -> List[DelpLiteral]:
    """The conditions of a rule line; a fact has none."""
    parts = re.split(r"<-|-<", line.strip().rstrip("."), maxsplit=1)
    if len(parts) < 2:
        return []
    texts = re.split(r",(?![^()]*\))", parts[1])
    return [lit for lit in (delp_literal(text) for text in texts) if lit is not None]


def _bind(
    pattern: DelpLiteral, ground: DelpLiteral, bound: Mapping[str, str]
) -> Optional[Dict[str, str]]:
    """``bound`` extended so that ``pattern`` reads as ``ground``, or ``None``."""
    if pattern[:2] != ground[:2] or len(pattern[2]) != len(ground[2]):
        return None
    out = dict(bound)
    for left, right in zip(pattern[2], ground[2]):
        value = out.get(left, left)
        if value[:1].isupper():
            out[value] = right
        elif value != right:
            return None
    return out


def _applied(literal: DelpLiteral, bound: Mapping[str, str]) -> DelpLiteral:
    return literal[0], literal[1], tuple(bound.get(a, a) for a in literal[2])


def _derivable(lines: Sequence[str]) -> Tuple[Set[DelpLiteral], Dict[int, Set[Any]]]:
    """Every literal the program can argue for, and the lines that do.

    A forward closure over facts and rules, strict and defeasible alike: what
    has AN argument, not what is warranted. The solver alone says the latter.
    """
    parsed = [
        (number, head, _body_literals(line))
        for number, line in enumerate(lines)
        for head in [delp_head(line.strip())]
        if head is not None
    ]
    known: Set[DelpLiteral] = set()
    heads: Dict[int, Set[Any]] = {}
    grew = True
    while grew:
        grew = False
        for number, head, body in parsed:
            bindings: List[Dict[str, str]] = [{}]
            for condition in body:
                bindings = [
                    extended
                    for bound in bindings
                    for ground in known
                    for extended in [_bind(condition, ground, bound)]
                    if extended is not None
                ]
            for bound in bindings:
                literal = _applied(head, bound)
                if literal not in heads.setdefault(number, set()):
                    heads[number].add(literal)
                    known.add(literal)
                    grew = True
    return known, heads


def delp_contests(
    results: Iterable[Mapping[str, Any]], lines: Sequence[str]
) -> List[DelpContest]:
    """The answered queries the program argues BOTH ways, one per question.

    « The dialectic decided » is only true of a query whose literal and whose
    complement each have an argument with its conditions met. Measured on the
    recorded programs of ten cycles (c24 to c30): 52 of the 58 decided queries
    had one side only, so their verdict could not have been otherwise, while
    63 of the 71 undecided ones were argued both ways. A query that strict
    knowledge settles (:func:`strict_knowledge_decides`) is no contest either.
    """
    strict_heads = strict_program_heads(lines)
    _known, heads = _derivable(lines)
    contests: List[DelpContest] = []
    seen: Set[Tuple[str, Tuple[str, ...]]] = set()
    for entry in results:
        answer = str(entry.get("answer") or "").strip().upper()
        text = str(entry.get("query") or "")
        query = delp_literal(text)
        if query is None or answer not in ("YES", "NO", "UNDECIDED"):
            continue
        if query[1:] in seen or strict_knowledge_decides(text, strict_heads):
            continue
        sides: Dict[bool, List[int]] = {True: [], False: []}
        for number in sorted(heads):
            for same in {
                head[0] == query[0]
                for head in heads[number]
                if delp_unifies(head, query)
            }:
                sides[same].append(number)
        pro, con = tuple(sides[True]), tuple(sides[False])
        if pro and con:
            seen.add(query[1:])
            contests.append(DelpContest(query, answer, pro, con))
    return contests


def _norm(text: Any) -> str:
    """The comparison form of a piece of text: spaces folded, case folded."""
    return re.sub(r"\s+", " ", str(text or "")).strip().lower()


@dataclass(frozen=True)
class LineDerivation:
    """One program line, and what it rests on.

    ``coverage`` is the line's: the line's units are all formalised
    (``all``), some of them are (``some``), none is (``none``), its sources
    join no unit (``unjoined``), or it carries no source at all
    (``unsourced``). ``coverage_exact`` is the same question asked through
    the stricter join, where a source that joins more than one unit, or none,
    is named (``partial_join``).
    """

    line: int
    kind: str
    arrow: str
    sources: Tuple[str, ...]
    units: Tuple[str, ...]
    fol_units: Tuple[str, ...]
    formulas: Tuple[str, ...]
    coverage: str
    units_exact: Tuple[str, ...]
    coverage_exact: str


@dataclass(frozen=True)
class DelpRecord:
    """What one recorded state carries on the DeLP axis, joined.

    ``text_join`` and ``quote_join`` map an inventory id to the unit ids it
    reaches, by the two joins: the quote found verbatim in a unit's text, and
    the unit's own provenance quote equal to it.
    """

    derivations: Tuple[LineDerivation, ...]
    inventory: Tuple[str, ...]
    text_join: Mapping[str, Tuple[str, ...]]
    quote_join: Mapping[str, Tuple[str, ...]]
    queries: int
    has_program: bool


def inventory_arguments(arguments: Any) -> Dict[str, Dict[str, Any]]:
    """The translator's inventory, rebuilt: ``argN`` -> the argument.

    The order is the translator's: clean over ALL the arguments (strip, drop
    the empty ones), THEN cap at ``_MAX_INVENTORY``. Capping first would
    number the ids differently as soon as one argument is blank.
    """
    out: Dict[str, Dict[str, Any]] = {}
    if not isinstance(arguments, list):
        return out
    kept = 0
    for argument in arguments:
        text = argument.get("text", "") if isinstance(argument, dict) else argument
        if not isinstance(text, str) or not text.strip():
            continue
        if kept >= _MAX_INVENTORY:
            break
        kept += 1
        payload = dict(argument) if isinstance(argument, dict) else {"text": text}
        payload["text"] = text.strip()
        out[f"arg{kept}"] = payload
    return out


def _population(raw: Mapping[str, Any]) -> List[Any]:
    """The state's population units, or none.

    The population is the ONE merged population (``selection``): the units of
    ``identified_arguments``, with their provenance. A state without one has
    no unit to join, and the join says so.
    """
    identified = raw.get("identified_arguments")
    if not isinstance(identified, dict) or not identified:
        return []
    provenance = raw.get("argument_provenance")
    holder = SimpleNamespace(
        identified_arguments=identified,
        argument_provenance=provenance if isinstance(provenance, dict) else {},
    )
    try:
        return list(merged_population_units(holder))
    except Exception:  # pragma: no cover — a malformed population is an absence
        return []


def derivation_view(state: Any) -> Mapping[str, Any]:
    """The four leaves :func:`read_delp_record` reads, from either form of a state.

    The reader speaks the recorded state's own shape (a mapping). The
    orchestrator hands its consumers a state object. The view takes exactly
    the four leaves the reader consumes — no more, so a leaf the state does
    not carry stays absent instead of reading as empty. The DeLP lens of the
    convergence (#3906) reads through it. Act III keeps its own copy
    (``_derivation_state_view``) on purpose: the reading-surfaces guard
    (#1624) counts a prose module's state reads by their literal
    ``getattr``, and a read moved here would vanish from its census.
    """
    if isinstance(state, Mapping):
        return state
    return {
        "formal_synthesis_reports": getattr(state, "formal_synthesis_reports", None),
        "identified_arguments": getattr(state, "identified_arguments", None),
        "argument_provenance": getattr(state, "argument_provenance", None),
        "fol_analysis_results": getattr(state, "fol_analysis_results", None),
    }


def program_lines(raw: Mapping[str, Any]) -> List[str]:
    """The recorded DeLP program, one entry per RAW line.

    :attr:`LineDerivation.line` is the line's index in ``program.splitlines()``,
    blank lines included (the sources are aligned on it), so a reader that
    looks a derivation's line up must index this list, never a stripped one.
    """
    delp = _phase_results(raw).get("delp_reasoning")
    if not isinstance(delp, Mapping):
        return []
    return str(delp.get("program") or "").splitlines()


def query_results(raw: Mapping[str, Any]) -> List[Mapping[str, Any]]:
    """The recorded DeLP answers, as the phase payload carries them."""
    delp = _phase_results(raw).get("delp_reasoning")
    if not isinstance(delp, Mapping):
        return []
    results = delp.get("query_results")
    if not isinstance(results, list):
        return []
    return [entry for entry in results if isinstance(entry, Mapping)]


def _phase_results(raw: Mapping[str, Any]) -> Mapping[str, Any]:
    """The phase results of the recorded state, or an empty mapping."""
    reports = raw.get("formal_synthesis_reports")
    if not isinstance(reports, list) or not reports:
        return {}
    first = reports[0]
    if not isinstance(first, Mapping):
        return {}
    phase = first.get("phase_results")
    return phase if isinstance(phase, Mapping) else {}


def contest_passages(
    raw: Mapping[str, Any], contest: DelpContest
) -> List[Tuple[str, str]]:
    """The pairs of passages behind a contest, the closest pair first (#4377).

    A rule line cites one or several inventory arguments, and only one of them
    may bear on the question. The pair whose two arguments share the most
    words answers it from both sides; a tie keeps the program's order.
    """
    phase = _phase_results(raw)
    delp = phase.get("delp_reasoning")
    sources = delp.get("program_sources") if isinstance(delp, Mapping) else None
    extract = phase.get("extract")
    inventory = inventory_arguments(
        extract.get("arguments") if isinstance(extract, Mapping) else None
    )

    def cited(numbers: Sequence[int]) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for number in numbers:
            group = (
                sources[number]
                if isinstance(sources, list) and number < len(sources)
                else []
            )
            for source in group if isinstance(group, list) else []:
                argument = inventory.get(source) if isinstance(source, str) else None
                if argument and argument.get("source_quote") and argument not in out:
                    out.append(argument)
        return out

    def words(argument: Mapping[str, Any]) -> Set[str]:
        return set(re.findall(r"\w{4,}", _norm(argument["text"])))

    pairs = [(p, c) for p in cited(contest.pro) for c in cited(contest.con) if p != c]
    pairs.sort(key=lambda pair: -len(words(pair[0]) & words(pair[1])))
    return [(str(p["source_quote"]), str(c["source_quote"])) for p, c in pairs]


def fol_formulas_by_unit(raw: Mapping[str, Any]) -> Dict[str, List[str]]:
    """The FOL formulas of the state, indexed by the units they cite.

    The translator records, per formula, the units it came from
    (``formulas[i]`` ⇄ ``formula_sources[i]``). A record that carries no
    source for its formulas formalises nothing that can be joined: those
    formulas are not in the index, and the coverage says ``none`` rather
    than counting an unknown.
    """
    out: Dict[str, List[str]] = {}
    entries = raw.get("fol_analysis_results")
    if not isinstance(entries, list):
        return out
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        formulas = entry.get("formulas")
        sources = entry.get("formula_sources")
        if not isinstance(formulas, list) or not isinstance(sources, list):
            continue
        for formula, cited in zip(formulas, sources):
            if not isinstance(formula, str) or not formula.strip():
                continue
            ids = cited if isinstance(cited, list) else [cited]
            for unit in ids:
                if isinstance(unit, str) and unit:
                    out.setdefault(unit, []).append(formula)
    return out


def _joins(
    inventory: Mapping[str, Dict[str, Any]], units: Sequence[Any]
) -> Tuple[Dict[str, Tuple[str, ...]], Dict[str, Tuple[str, ...]]]:
    """The two joins, by inventory id.

    * the join of record: the argument's ``source_quote`` found VERBATIM in a
      unit's text;
    * the control: the unit's own provenance ``source_quote`` EQUAL to it.
    """
    unit_ids = [str(getattr(u, "unit_id", "") or "") for u in units]
    unit_texts = [_norm(getattr(u, "text", "")) for u in units]
    unit_quotes = [_norm(getattr(u, "source_quote", "")) for u in units]
    by_text: Dict[str, Tuple[str, ...]] = {}
    by_quote: Dict[str, Tuple[str, ...]] = {}
    for arg_id, argument in inventory.items():
        quote = _norm(argument.get("source_quote"))
        if not quote:
            by_text[arg_id] = ()
            by_quote[arg_id] = ()
            continue
        by_text[arg_id] = tuple(
            unit_ids[i] for i, text in enumerate(unit_texts) if quote in text
        )
        by_quote[arg_id] = tuple(
            unit_ids[i] for i, q in enumerate(unit_quotes) if q == quote
        )
    return by_text, by_quote


def _kind_and_arrow(line: str) -> Tuple[str, str]:
    """The line's kind and its arrow (``<-`` strict, ``-<`` defeasible)."""
    rule = RULE_LINE.match(line)
    if rule:
        return KIND_RULE, rule.group("arrow")
    if FACT_LINE.match(line):
        return KIND_FACT, ""
    return KIND_OTHER, ""


def _coverage(units: Sequence[str], covered: Set[str]) -> str:
    """The line's coverage, by the join of record."""
    if not units:
        return COVER_UNJOINED
    joined = set(units)
    if joined <= covered:
        return COVER_ALL
    if joined & covered:
        return COVER_SOME
    return COVER_NONE


def read_delp_record(raw: Mapping[str, Any]) -> DelpRecord:
    """Read one recorded state: its DeLP derivation, joined."""
    phase = _phase_results(raw)
    delp = phase.get("delp_reasoning")
    delp = delp if isinstance(delp, Mapping) else {}
    program = str(delp.get("program") or "")
    raw_sources = delp.get("program_sources")
    raw_sources = raw_sources if isinstance(raw_sources, list) else []

    extract = phase.get("extract")
    extract = extract if isinstance(extract, Mapping) else {}
    inventory = inventory_arguments(extract.get("arguments"))

    units = _population(raw)
    by_text, by_quote = _joins(inventory, units)
    formulas_by_unit = fol_formulas_by_unit(raw)
    covered = set(formulas_by_unit)

    derivations: List[LineDerivation] = []
    for number, line in enumerate(program.splitlines()):
        stripped = line.strip()
        if not stripped:
            continue
        kind, arrow = _kind_and_arrow(stripped)
        group = raw_sources[number] if number < len(raw_sources) else []
        sources = (
            tuple(s for s in group if isinstance(s, str))
            if isinstance(group, list)
            else ()
        )
        text_units = sorted({u for source in sources for u in by_text.get(source, ())})
        exact_units = sorted(
            {u for source in sources for u in by_quote.get(source, ())}
        )
        fol_units = sorted(set(text_units) & covered)
        formulas: List[str] = []
        for unit in fol_units:
            for formula in formulas_by_unit.get(unit, []):
                if formula not in formulas:
                    formulas.append(formula)

        if not sources:
            coverage = COVER_UNSOURCED
            coverage_exact = COVER_UNSOURCED
        else:
            coverage = _coverage(text_units, covered)
            unique = all(len(by_quote.get(s, ())) == 1 for s in sources)
            if not unique:
                coverage_exact = COVER_PARTIAL_JOIN
            else:
                coverage_exact = _coverage(exact_units, covered)

        derivations.append(
            LineDerivation(
                line=number,
                kind=kind,
                arrow=arrow,
                sources=sources,
                units=tuple(text_units),
                fol_units=tuple(fol_units),
                formulas=tuple(formulas),
                coverage=coverage,
                units_exact=tuple(exact_units),
                coverage_exact=coverage_exact,
            )
        )

    queries = delp.get("query_results")
    return DelpRecord(
        derivations=tuple(derivations),
        inventory=tuple(inventory),
        text_join=by_text,
        quote_join=by_quote,
        queries=len(queries) if isinstance(queries, list) else 0,
        has_program=bool(program.strip()),
    )


def line_derivations(raw: Mapping[str, Any]) -> List[LineDerivation]:
    """The recorded state's derivations, one per program line."""
    return list(read_delp_record(raw).derivations)


@dataclass(frozen=True)
class DelpCensus:
    """The counts of a panel, or of one document, on the DeLP axis.

    Every count names what it counted. ``pairs_*`` count RULE lines only (a
    fact is not a pair); ``pairs_all`` counts the pairs whose units are ALL
    formalised, ``pairs_some`` the ones with at least one. The ``exact_*``
    counts are the same question through the stricter join.
    """

    documents: int = 0
    with_program: int = 0
    inventory_arguments: int = 0
    lines: int = 0
    pairs: int = 0
    facts: int = 0
    other: int = 0
    queries: int = 0
    pairs_sourced: int = 0
    pairs_unsourced: int = 0
    pair_ids: int = 0
    pair_ids_joined: int = 0
    pairs_fully_joined: int = 0
    pairs_all: int = 0
    pairs_some: int = 0
    pairs_none: int = 0
    pairs_unjoined: int = 0
    quotes_ambiguous: int = 0
    quotes_unjoined: int = 0
    quotes_exact_unique: int = 0
    quotes_exact_ambiguous: int = 0
    quotes_exact_unjoined: int = 0
    pair_ids_exact: int = 0
    pairs_exact_all: int = 0
    pairs_exact_some: int = 0
    pairs_exact_none: int = 0
    pairs_exact_partial: int = 0
    documents_all_pairs_covered: int = 0
    documents_any_pair_covered: int = 0
    documents_fully_covered_pair: int = 0
    documents_exact_all_pairs: int = 0
    documents_exact_any_pair: int = 0


def census(states: Iterable[Mapping[str, Any]]) -> DelpCensus:
    """Count the DeLP derivation of every recorded state.

    The counts are the reader's own; nothing is inferred from a document
    that carries no program (it is counted as a document without one, not as
    a document with zero pairs).
    """
    counters: Dict[str, int] = {}
    documents = with_program = 0
    for raw in states:
        if not isinstance(raw, Mapping):
            continue
        documents += 1
        record = read_delp_record(raw)
        if not record.has_program:
            continue
        with_program += 1
        counters["inventory_arguments"] = counters.get("inventory_arguments", 0) + len(
            record.inventory
        )
        counters["queries"] = counters.get("queries", 0) + record.queries
        for arg_id in record.inventory:
            hits = record.text_join.get(arg_id, ())
            if not hits:
                counters["quotes_unjoined"] = counters.get("quotes_unjoined", 0) + 1
            elif len(hits) > 1:
                counters["quotes_ambiguous"] = counters.get("quotes_ambiguous", 0) + 1
            exact = record.quote_join.get(arg_id, ())
            if len(exact) == 1:
                counters["quotes_exact_unique"] = (
                    counters.get("quotes_exact_unique", 0) + 1
                )
            elif len(exact) > 1:
                counters["quotes_exact_ambiguous"] = (
                    counters.get("quotes_exact_ambiguous", 0) + 1
                )
            else:
                counters["quotes_exact_unjoined"] = (
                    counters.get("quotes_exact_unjoined", 0) + 1
                )

        pairs = 0
        pairs_all = pairs_some = 0
        exact_all = exact_any = 0
        for derivation in record.derivations:
            counters["lines"] = counters.get("lines", 0) + 1
            if derivation.kind == KIND_RULE:
                pairs += 1
                counters["pairs"] = counters.get("pairs", 0) + 1
                counters["pair_ids"] = counters.get("pair_ids", 0) + len(
                    derivation.sources
                )
                joined = sum(
                    1 for s in derivation.sources if record.text_join.get(s, ())
                )
                counters["pair_ids_joined"] = (
                    counters.get("pair_ids_joined", 0) + joined
                )
                if derivation.sources:
                    counters["pairs_sourced"] = counters.get("pairs_sourced", 0) + 1
                else:
                    counters["pairs_unsourced"] = counters.get("pairs_unsourced", 0) + 1
                if derivation.sources and joined == len(derivation.sources):
                    counters["pairs_fully_joined"] = (
                        counters.get("pairs_fully_joined", 0) + 1
                    )
                if derivation.coverage == COVER_ALL:
                    counters["pairs_all"] = counters.get("pairs_all", 0) + 1
                    pairs_all += 1
                elif derivation.coverage == COVER_SOME:
                    counters["pairs_some"] = counters.get("pairs_some", 0) + 1
                    pairs_some += 1
                elif derivation.coverage == COVER_NONE:
                    counters["pairs_none"] = counters.get("pairs_none", 0) + 1
                elif derivation.coverage == COVER_UNJOINED:
                    counters["pairs_unjoined"] = counters.get("pairs_unjoined", 0) + 1
                counters["pair_ids_exact"] = counters.get("pair_ids_exact", 0) + sum(
                    1 for s in derivation.sources if record.quote_join.get(s, ())
                )
                if derivation.coverage_exact == COVER_ALL:
                    counters["pairs_exact_all"] = counters.get("pairs_exact_all", 0) + 1
                    exact_all += 1
                elif derivation.coverage_exact == COVER_SOME:
                    counters["pairs_exact_some"] = (
                        counters.get("pairs_exact_some", 0) + 1
                    )
                    exact_any += 1
                elif derivation.coverage_exact == COVER_NONE:
                    counters["pairs_exact_none"] = (
                        counters.get("pairs_exact_none", 0) + 1
                    )
                elif derivation.coverage_exact == COVER_PARTIAL_JOIN:
                    counters["pairs_exact_partial"] = (
                        counters.get("pairs_exact_partial", 0) + 1
                    )
            elif derivation.kind == KIND_FACT:
                counters["facts"] = counters.get("facts", 0) + 1
            else:
                counters["other"] = counters.get("other", 0) + 1

        if pairs:
            if pairs_all == pairs:
                counters["documents_all_pairs_covered"] = (
                    counters.get("documents_all_pairs_covered", 0) + 1
                )
            if pairs_all:
                counters["documents_fully_covered_pair"] = (
                    counters.get("documents_fully_covered_pair", 0) + 1
                )
            if pairs_all or pairs_some:
                counters["documents_any_pair_covered"] = (
                    counters.get("documents_any_pair_covered", 0) + 1
                )
            if exact_all == pairs:
                counters["documents_exact_all_pairs"] = (
                    counters.get("documents_exact_all_pairs", 0) + 1
                )
            if exact_all:
                counters["documents_exact_any_pair"] = (
                    counters.get("documents_exact_any_pair", 0) + 1
                )

    # The frozen dataclass is built once, from the counters.
    fields = {f.name for f in DelpCensus.__dataclass_fields__.values()}
    values = {name: value for name, value in counters.items() if name in fields}
    return DelpCensus(documents=documents, with_program=with_program, **values)


def census_table(report: DelpCensus) -> str:
    """The census as text: counts and opaque ids only, never a content."""
    lines = [
        f"documents: {report.documents} (with a DeLP program: {report.with_program})",
        f"inventory arguments: {report.inventory_arguments}",
        f"program lines: {report.lines} "
        f"(rules: {report.pairs}, facts: {report.facts}, other: {report.other})",
        f"queries: {report.queries}",
        f"pairs with a source list: {report.pairs_sourced} "
        f"(without: {report.pairs_unsourced})",
        f"pair source ids: {report.pair_ids} "
        f"(joined to a unit: {report.pair_ids_joined}; "
        f"every id joined: {report.pairs_fully_joined} pairs)",
        f"pair coverage (join of record): all {report.pairs_all}, "
        f"some {report.pairs_some}, none {report.pairs_none}, "
        f"unjoined {report.pairs_unjoined}",
        f"inventory quotes: ambiguous {report.quotes_ambiguous}, "
        f"unjoined {report.quotes_unjoined}",
        f"pair coverage (strict join): all {report.pairs_exact_all}, "
        f"some {report.pairs_exact_some}, none {report.pairs_exact_none}, "
        f"partial join {report.pairs_exact_partial} "
        f"(exact ids: {report.pair_ids_exact})",
        f"documents where every pair is covered: "
        f"{report.documents_all_pairs_covered}; "
        f"with at least one fully covered pair: "
        f"{report.documents_fully_covered_pair}; "
        f"with at least one covered pair: {report.documents_any_pair_covered}",
        f"documents where every pair is covered (strict join): "
        f"{report.documents_exact_all_pairs}; "
        f"with at least one fully covered pair: "
        f"{report.documents_exact_any_pair}",
    ]
    return "\n".join(lines)


__all__ = [
    "COVER_ALL",
    "COVER_NONE",
    "COVER_PARTIAL_JOIN",
    "COVER_SOME",
    "COVER_UNJOINED",
    "COVER_UNSOURCED",
    "DelpCensus",
    "DelpContest",
    "DelpRecord",
    "LineDerivation",
    "census",
    "census_table",
    "contest_passages",
    "delp_contests",
    "fol_formulas_by_unit",
    "inventory_arguments",
    "line_derivations",
    "read_delp_record",
]
