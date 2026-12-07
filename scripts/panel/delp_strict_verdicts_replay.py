#!/usr/bin/env python3
"""#3913 — the free replay of Acte III's DeLP verdicts under the strict filter,
and the census of the facts whose source carries a negation they lack.

Two measurements on recorded states, in one pass, because they answer the two
halves of one question: what does Act III say the dialectic DECIDED, and is
what the program STATES faithful to its source? No LLM call, no JVM, no
network; counts and opaque labels only.

Verdicts (part 1)
-----------------
Act III's DeLP verdicts finding leaves out every query that STRICT knowledge
decides (its literal, or its complement, heads a fact or a ``<-`` rule):
nothing defeasible was weighed, and the finding's head says « la dialectique
défaisable a tranché ». Per document: the decided queries, how many of them
strict knowledge settles, how many of those are YES/NO (the answers the
finding names), and the finding BEFORE and AFTER the filter. « before » is
the same code with the filter neutralised — the module's
``strict_knowledge_decides`` replaced by a constant ``False`` for one call —
so the difference is the whole effect of the filter and nothing else.
``vanishing`` counts the documents whose finding existed before and does not
after (every decided YES/NO was strict).

Census (part 2)
---------------
One row per program FACT. Its source is the extract phase's argument the
translator drew it from (the ``program_sources`` join, #3845), not the
document's own words — one restatement away from the text. A fact is
flagged ``A`` when its source carries a French negation (ne, n', non,
jamais, aucun(e), rien, personne, nul(le)) and the fact carries no ``~``;
``A_broad`` when the source carries only « pas », « sans », « ni » or
« point »; ``B`` when the fact carries ``~`` and its source carries none.
``agree`` is everything else. A flag is a CANDIDATE for reading, not a
verdict: most negations in a passage deny something other than the fact
drawn from it. The reading sheet (``--sheet``) carries the argument texts
and is written only where git cannot track it.

Labels (#3910)
-------------
With ``--panel-file`` a label is the document's PANEL POSITION — ``d0``,
``d1``, … — the convention the cycle's verdict tables are written in.
Without one the ids come in sorted file order, which is another order: those
labels are ``s<N>``, a form no reader takes for a panel position. A document
the panel does not list keeps the ``s<N>`` form: an instrument never invents
a position for it. Lines are printed by label, the panel's documents first.
Several directories are each labelled on their own, and a line ``== <path>``
opens the lines of each.

Usage::

    python scripts/panel/delp_strict_verdicts_replay.py <states-dir> [<states-dir> ...]
    python scripts/panel/delp_strict_verdicts_replay.py <states-dir> --panel-file <panel.txt>
    python scripts/panel/delp_strict_verdicts_replay.py <states-dir> --sheet <ignored-path>

Exit codes: ``0`` the replay ran; ``2`` no state file was loaded, or the panel
file was refused — which is no measure at all, not a zero; ``3`` a leaf
control failed on at least one document (the verdicts read are then not
certified as the run's).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import (
    Any,
    Callable,
    Dict,
    Iterator,
    List,
    Mapping,
    Optional,
    Sequence,
    Tuple,
)

if str(Path(__file__).resolve().parents[2]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from argumentation_analysis.orchestration.delp_derivation import (  # noqa: E402
    DelpLiteral,
    _phase_results,
    delp_head,
    inventory_arguments,
    program_lines,
    query_results,
    read_delp_record,
    strict_knowledge_decides,
    strict_program_heads,
)
from argumentation_analysis.reporting.restitution import (  # noqa: E402
    act3_conclusion_plugin as plugin,
)

# The refusals and the header of the panel instruments (#2353), and the ONE
# rule that labels a document (#3910), so two instruments cannot name one
# document by two positions.
from scripts.panel._common import (  # noqa: E402
    OutputRefused,
    doc_labels,
    ensure_gitignored,
    read_panel,
    render_provenance,
)
from scripts.panel.delp_derivation_census import state_files  # noqa: E402

EXIT_OK, EXIT_NO_STATES, EXIT_CONTROL = 0, 2, 3

#: The name a cycle directory gives its states; the rest of the stem is the id.
_STATE_PREFIX = "state_full_"

#: The answers that decide something. ``UNKNOWN`` decides nothing.
_DECIDED = ("YES", "NO", "UNDECIDED")

#: Either arrow of a program rule. A line without one is a fact.
_ARROW = re.compile(r"<-|-<")

#: The filter as the module defines it, and the "before" world: the same
#: function with the test replaced by a constant. Captured once, so restoring
#: is the captured object and not a lookup that could meet the neutralised one.
_STRICT_TEST = getattr(plugin, "strict_knowledge_decides")
_STRICT_NAME = "strict_knowledge_decides"


def _neutralised(query: str, strict_heads: Sequence[DelpLiteral]) -> bool:
    """The filter with the strict test removed: no query is ever left out."""
    return False


def _finding(test: Callable[[str, Sequence[DelpLiteral]], bool], state: Any) -> Any:
    """Act III's verdicts finding with the strict test the caller chose."""
    setattr(plugin, _STRICT_NAME, test)
    try:
        return plugin._delp_verdicts_finding(state)
    finally:
        setattr(plugin, _STRICT_NAME, _STRICT_TEST)


def _named(finding: Any) -> int:
    """How many atoms the statement names, each between its guillemets."""
    return finding.statement.count("«") if finding else 0


def _answers(results: Any) -> Counter[str]:
    return Counter(
        str(entry.get("answer") or "").upper()
        for entry in results
        if isinstance(entry, Mapping)
    )


def leaves_agree(raw: Mapping[str, Any]) -> bool:
    """Control: the two DeLP leaves carry the same answers.

    Act III reads the verdicts on the native leaf
    (``dung_frameworks[*].extensions.delp_query_results``); the program, and
    the lens, read them in the phase results. The filter joins the two — a
    state whose leaves disagree is not a state the replay can certify.
    """
    native: Counter[str] = Counter()
    frameworks = raw.get("dung_frameworks")
    for entry in (frameworks.values() if isinstance(frameworks, dict) else []):
        if not isinstance(entry, Mapping):
            continue
        extensions = entry.get("extensions")
        if isinstance(extensions, Mapping) and extensions.get("delp_query_results"):
            native.update(_answers(extensions["delp_query_results"]))
    return native == _answers(query_results(raw))


def verdict_counts(raw: Mapping[str, Any]) -> Dict[str, int]:
    """One document: its decided queries, the strict ones, the finding's span."""
    strict_heads = strict_program_heads(program_lines(raw))
    decided = strict_decided = strict_yes_no = 0
    for entry in query_results(raw):
        answer = str(entry.get("answer") or "").upper()
        if answer not in _DECIDED:
            continue
        decided += 1
        if strict_knowledge_decides(str(entry.get("query") or ""), strict_heads):
            strict_decided += 1
            strict_yes_no += answer in ("YES", "NO")
    state = SimpleNamespace(**dict(raw))
    before = _finding(_neutralised, state)
    after = _finding(_STRICT_TEST, state)
    return {
        "decided": decided,
        "strict": strict_decided,
        "strict_yes_no": strict_yes_no,
        "named_before": _named(before),
        "named_after": _named(after),
        "finding_before": before is not None,
        "finding_after": after is not None,
        "vanishing": before is not None and after is None,
    }


#: The letters a word boundary is drawn against (ASCII and accented).
_LETTERS = "A-Za-zÀ-ÖØ-öø-ÿ"

#: Negation adverbs and determiners of French, without « pas » and « sans ».
#: The boundaries are letters, so « ne » is not matched inside « pneu ». The
#: elision ``n'`` is the one form that must be FOLLOWED by a letter, so it
#: carries its own alternative: a shared end boundary would read the letter
#: after the apostrophe as « not the end of the word » and never match it.
_STRICT_NEGATION = re.compile(
    rf"(?<![{_LETTERS}])(?:(?:n['’])(?=[{_LETTERS}])"
    rf"|(?:ne|non|jamais|aucun|aucune|rien|personne|nul|nulle)(?![{_LETTERS}]))",
    re.IGNORECASE,
)
#: « pas » is also a noun (a step); « sans » names an absence, not a denial.
_BROAD_NEGATION = re.compile(
    rf"(?<![{_LETTERS}])(?:pas|sans|ni|point)(?![{_LETTERS}])", re.IGNORECASE
)


def fact_kind(fact_negated: bool, source: str) -> str:
    """The census class of one fact, read against its source's text."""
    strict = bool(_STRICT_NEGATION.search(source))
    broad = strict or bool(_BROAD_NEGATION.search(source))
    if fact_negated:
        return "agree" if broad else "B"
    if strict:
        return "A"
    return "A_broad" if broad else "agree"


def fact_census(raw: Mapping[str, Any]) -> Tuple[Dict[str, int], List[str]]:
    """One document's facts by census class, and the reading sheet's rows.

    The rows carry the argument texts (corpus-derived): they are returned,
    never printed, and reach a disk only through ``--sheet``.
    """
    lines = program_lines(raw)
    extract = _phase_results(raw).get("extract")
    inventory = inventory_arguments(
        extract.get("arguments") if isinstance(extract, Mapping) else None
    )
    counts = {"facts": 0, "A": 0, "A_broad": 0, "B": 0, "unsourced": 0, "agree": 0}
    rows: List[str] = []
    for derivation, line, head in fact_lines(raw):
        texts = [
            str(inventory[source].get("text", ""))
            for source in derivation.sources
            if source in inventory
        ]
        counts["facts"] += 1
        if not texts:
            counts["unsourced"] += 1
            continue
        kind = fact_kind(head[0], " | ".join(texts))
        counts[kind] += 1
        rows.append(
            f"line={derivation.line + 1} kind={kind} fact={line} "
            f"SOURCE: {' | '.join(texts)}"
        )
    return counts, rows


def fact_lines(raw: Mapping[str, Any]) -> List[Tuple[Any, str, DelpLiteral]]:
    """The program's fact lines: no arrow, and a head that parses.

    The reader's own ``kind`` is not used. Its rule pattern stops a rule's
    head at the first space, so a rule whose head takes two arguments (as the
    translator writes them, ``p(a, b)``) is classed ``other`` with an empty
    arrow; and its fact pattern admits no ``~``. A census of facts that
    trusted ``kind`` would see such a rule as a fact, and no negated fact at
    all. A fact is a line without an arrow.
    """
    lines = program_lines(raw)
    found: List[Tuple[Any, str, DelpLiteral]] = []
    for derivation in read_delp_record(raw).derivations:
        if not 0 <= derivation.line < len(lines):
            continue
        line = lines[derivation.line].strip()
        if _ARROW.search(line):
            continue
        head = delp_head(line)
        if head is not None:
            found.append((derivation, line, head))
    return found


def filter_is_inert_without_program() -> bool:
    """Control: with no recorded program the strict test decides nothing.

    Act III's filter must never guess: a state without a program keeps its
    verdicts as recorded. This is the boundary the witnesses pin, measured
    on the instrument's own code at run time.
    """
    heads: List[Any] = strict_program_heads([])
    return not heads and not strict_knowledge_decides("p(a)", heads)


def write_sheet(path: Path, rows: List[str]) -> str:
    """Write the reading sheet where git cannot track it; say what happened."""
    try:
        ensure_gitignored(path)
    except OutputRefused as exc:
        return f"sheet refused: {exc}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return f"sheet written: {path} ({len(rows)} rows)"


def load_documents(
    directories: Sequence[Path],
) -> Iterator[Tuple[str, Dict[str, Any]]]:
    """``(id, state)`` for every state the directories hold, in file order.

    The file set is the derivation census's (``state_files``), so two replays
    over one directory read the same states; the id is the one the file
    names. An unreadable file is named and skipped, as the census does.
    """
    for directory in directories:
        for path in state_files(directory):
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                print(f"unreadable state {path.name}: {type(exc).__name__}")
                continue
            if isinstance(raw, dict):
                stem = path.stem
                yield (
                    (
                        stem[len(_STATE_PREFIX) :]
                        if stem.startswith(_STATE_PREFIX)
                        else stem
                    ),
                    raw,
                )


def reading_order(
    labels: Mapping[str, str],
) -> Callable[[Tuple[str, Any]], Tuple[str, int]]:
    """The sort key that prints a directory by label: the panel's documents in
    the panel's order (``d``) come before the ones it does not list (``s``)."""
    return lambda item: (labels[item[0]][0], int(labels[item[0]][1:]))


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("states", nargs="+", help="directories of recorded states")
    parser.add_argument(
        "--panel-file",
        type=Path,
        default=None,
        help="the panel's ids, one per line: a label is then the panel position (d<N>)",
    )
    parser.add_argument(
        "--sheet",
        type=Path,
        default=None,
        help="where to write the reading sheet (a gitignored path, or outside the repository)",
    )
    args = parser.parse_args(argv)
    directories = [Path(item) for item in args.states]
    shown = list(sys.argv[1:]) if argv is None else list(argv)

    missing = [str(path) for path in directories if not path.is_dir()]
    if missing:
        print("not a directory: " + ", ".join(missing))
        return EXIT_NO_STATES
    try:
        panel = read_panel(args.panel_file)
    except ValueError as exc:
        print(f"panel file refused: {exc}")
        return EXIT_NO_STATES
    per_directory = [list(load_documents([path])) for path in directories]
    loaded = sum(len(items) for items in per_directory)
    print(
        render_provenance(Path(__file__), shown, directories=directories, loaded=loaded)
    )
    if not loaded:
        print("no state file loaded - this is not a zero, it is no measure")
        return EXIT_NO_STATES
    if panel is not None:
        print("labels: d<N> = position in the panel file")
    else:
        print(
            "labels: s<N> = sorted state-file order (no --panel-file given) — "
            "not a panel position"
        )
    inert = filter_is_inert_without_program()
    print(f"control: filter inert without a program={inert}")

    verdict_keys = (
        "decided",
        "strict",
        "strict_yes_no",
        "named_before",
        "named_after",
        "finding_before",
        "finding_after",
        "vanishing",
    )
    census_keys = ("facts", "A", "A_broad", "B", "unsourced", "agree")
    verdict_totals = {key: 0 for key in verdict_keys}
    census_totals = {key: 0 for key in census_keys}
    leaves_failed = 0
    sheet: List[str] = []
    for directory, documents in zip(directories, per_directory):
        if not documents:
            continue
        if len(directories) > 1:
            print(f"== {directory}")
        labels = doc_labels([doc for doc, _ in documents], panel)
        for doc, raw in sorted(documents, key=reading_order(labels)):
            label = labels[doc]
            verdicts = verdict_counts(raw)
            agree = leaves_agree(raw)
            leaves_failed += not agree
            census, rows = fact_census(raw)
            legend = " ".join(f"{key}={value}" for key, value in verdicts.items())
            print(f"{label}: {legend} | leaves={'ok' if agree else 'FAILED'}")
            print(f"    " + " ".join(f"{key}={value}" for key, value in census.items()))
            for key in verdict_keys:
                verdict_totals[key] += verdicts[key]
            for key in census_keys:
                census_totals[key] += census[key]
            sheet.extend(f"{label} {row}" for row in rows)

    legend = " ".join(f"{key}={value}" for key, value in verdict_totals.items())
    print(f"TOTAL verdicts: {legend} | leaves_failed={leaves_failed}")
    print("TOTAL census: " + " ".join(f"{k}={v}" for k, v in census_totals.items()))
    if args.sheet is not None:
        print(write_sheet(args.sheet, sheet))
    if leaves_failed:
        print(
            f"CONTROL FAILED on {leaves_failed} document(s): the verdict leaves "
            "disagree - what these lines measure is the replay, not the run"
        )
        return EXIT_CONTROL
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
