"""Could a lens have answered otherwise? (#3883, Epic #3882).

    python scripts/panel/lens_answers.py \\
        --states-dir <results>/panel_cycles/<tag>/states [<...> ...] \\
        [--skeletons <results>/lens_answers_<tags>.json]

No model call, no network. For every lens and every line an act writer can
receive from it (an Act III finding, a formal verdict, a weak point, a quality
strength, the governance and debate lines), per recorded cycle:

  docs     documents the lens hands a line
  answers  different answers among them, once the quotations, the unit ids,
           the numbers, the names and the singular/plural are removed
  largest  documents sharing the most frequent answer
  fixed    ``yes`` when two documents or more all receive one answer

A document's answer is the set of its clauses (split at « ; », « : » and
« et »), so the number of items quoted, and their order, do not count. A lens
whose line is ``fixed`` said the same thing about every one of these documents
once their own words are removed: what it adds is only what it quotes.

The counter-argument line is a model's prose and is not counted.

stdout carries counts only. ``--skeletons`` writes the answers themselves, which
may still hold words of the document, so it must be a gitignored path.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, FrozenSet, List, Optional, Set, Tuple

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.panel import _common as c  # noqa: E402
from scripts.panel import credit_items as ci  # noqa: E402
from argumentation_analysis.reporting.restitution import (  # noqa: E402
    act2_narrative_plugin as act2,
    act3_conclusion_plugin as act3,
)

# The act writers' formal kinds, in ledger lens names.
_FORMAL_KIND = {"pl": "propositional", "fol": "fol", "modal": "modal", "dung": "dung"}

# (lens, the line the writer receives)
Row = Tuple[str, str]

_QUOTED = re.compile(r"«[^«»]*»")
# The revision line lists the beliefs it names bare, after its last head.
_REVISION_BELIEFS = re.compile(r"porte sur : .*?(?= ; la contradiction |\Z)", re.DOTALL)
# The player whose case a bipolar passage carries is a name, not an answer.
_PLAYER = re.compile(r", dans le cas de [^;]*")
_READING_NOTE = re.compile(
    r"\((?:position rapportée|extrait partiel|sur [^()]*|\+[^()]*)\)"
)
_PLURALS = (
    ("ressortent garanties", "ressort garantie"),
    ("sont renversées", "est renversée"),
    ("resteraient indécises", "resterait indécise"),
    ("survivent intacts", "survit intact"),
    ("s'appuient", "s'appuie"),
)
# How many arguments the Dung graph was built on is coverage, not an answer.
_POPULATION = re.compile(
    r"\bretenus(?: pour le graphe, sur n unité argumentatives identifiées)?"
)
# Lines whose text is a model's own prose: two differ whatever the method did.
_PROSE_LINES = ("counter_arguments",)


def skeleton(text: str) -> str:
    """A line with its quotations, ids, names, numbers and plurals removed."""
    out = str(text)
    while True:
        shorter = _QUOTED.sub("q", out)
        if shorter == out:
            break
        out = shorter
    out = _REVISION_BELIEFS.sub("porte sur : q", out)
    out = _PLAYER.sub("", out).lower()
    out = _READING_NOTE.sub("", out)
    out = re.sub(r"\barg_\d+", "q", out)
    out = re.sub(r"\d+", "n", out)
    # « x » et 2 autres resteraient indécises → one query left undecided
    out = re.sub(r"\b(?:n )+autres? ", "q ", out)
    for plural, singular in _PLURALS:
        out = out.replace(plural, singular)
    out = re.sub(r"\bn (\w+?)s\b", r"n \1", out)
    out = _POPULATION.sub("extraits", out)
    out = re.sub(r"\bq(?:\s*(?:,|\||\bet\b)\s*q)+", "q", out)
    return re.sub(r"\s+", " ", out).strip()


def clauses(text: str) -> Set[str]:
    """The claims a line makes, each as a skeleton."""
    parts = re.split(r" ; |; | : | et ", skeleton(text))
    return {p.strip(" .") for p in parts if p.strip(" .") not in ("", "q")}


def lines_of(state: Dict[str, Any]) -> List[Tuple[Row, str]]:
    """Every (lens, kind of line) → text an act writer receives from a state."""
    ns = SimpleNamespace(**state)
    out: List[Tuple[Row, str]] = []
    third = act3.build_act3_evidence(ns)
    for finding in third.structured_findings:
        lens = ci.LENS_OF_CAPABILITY.get(
            finding.capability, f"unmapped {finding.capability}"
        )
        out.append(((lens, "finding"), finding.statement))
    for point in third.weak_points:
        lens = "fallacy" if point.source == "fallacy" else _FORMAL_KIND[point.source]
        out.append(((lens, "weak point"), point.label))
    for strength in third.quality_strengths:
        out.append((("quality", "strength"), strength.virtue))
    for line in act3.build_act3_prompt(third).splitlines():
        if line.startswith("  - GOUVERNANCE"):
            out.append((("governance", "governance"), line))
        elif line.startswith("  - DÉBAT"):
            out.append((("debate", "debate"), line))
    second = act2.build_act2_evidence(state)
    for formal in list(second.formal_findings) + list(second.lens_coverage):
        lens = _FORMAL_KIND.get(formal.kind, formal.kind)
        out.append(((lens, "verdict"), formal.verdict))
    return out


def answers(states: List[Dict[str, Any]]) -> Dict[Row, List[FrozenSet[str]]]:
    """Per row, the answer each document that gets a line receives."""
    out: Dict[Row, List[FrozenSet[str]]] = defaultdict(list)
    for state in states:
        per_doc: Dict[Row, Set[str]] = defaultdict(set)
        for row, text in lines_of(state):
            per_doc[row] |= clauses(text)
        for row, claims in per_doc.items():
            out[row].append(frozenset(claims))
    return out


def counts(given: List[FrozenSet[str]]) -> Dict[str, Any]:
    seen = Counter(given)
    return {
        "docs": len(given),
        "answers": len(seen),
        "largest": max(seen.values()) if seen else 0,
        "fixed": len(given) >= 2 and len(seen) == 1,
    }


def table(by_tag: Dict[str, Dict[Row, List[FrozenSet[str]]]]) -> List[str]:
    rows = sorted({row for given in by_tag.values() for row in given})
    total: Dict[Row, List[FrozenSet[str]]] = {
        row: [a for given in by_tag.values() for a in given.get(row, [])]
        for row in rows
    }
    columns = list(by_tag.items())
    if len(columns) > 1:
        columns.append(("all", total))
    head = ["lens", "line"] + [f"{tag} docs/answers/largest" for tag, _ in columns]
    out = ["| " + " | ".join(head + ["fixed"]) + " |"]
    out.append("|" + "---|" * (len(head) + 1))
    for row in rows:
        cells = []
        for _, given in columns:
            got = counts(given.get(row, []))
            cells.append(f"{got['docs']}/{got['answers']}/{got['largest']}")
        fixed = "yes" if counts(total[row])["fixed"] else ""
        out.append("| " + " | ".join([row[0], row[1], *cells, fixed]) + " |")
    silent = sorted(set(ci.LENS_NAMES) - {lens for lens, _ in rows} - set(_PROSE_LINES))
    out.append("")
    if silent:
        out.append(f"No line on these states: {', '.join(silent)}.")
    out.append(
        f"Not counted, their line is a model's own prose: {', '.join(_PROSE_LINES)}."
    )
    return out


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--states-dir", type=Path, nargs="+", required=True)
    parser.add_argument("--skeletons", type=Path)
    args = parser.parse_args(argv)
    if args.skeletons:
        c.ensure_gitignored(args.skeletons)

    by_tag: Dict[str, Dict[Row, List[FrozenSet[str]]]] = {}
    for states_dir in args.states_dir:
        tag = states_dir.resolve().parent.name
        if tag in by_tag:
            parser.error(f"two states directories share the tag {tag}")
        docs = c.docs_in(states_dir)
        if not docs:
            parser.error(f"no state in {states_dir}")
        print(f"{tag}: {len(docs)} states read")
        by_tag[tag] = answers([c.load_state(states_dir, doc) for doc in docs])

    print()
    print("\n".join(table(by_tag)))
    if args.skeletons:
        dump = {
            tag: {
                f"{lens} / {line}": sorted((sorted(a) for a in Counter(given)), key=len)
                for (lens, line), given in sorted(rows.items())
            }
            for tag, rows in by_tag.items()
        }
        args.skeletons.write_text(
            json.dumps(dump, ensure_ascii=False, indent=1), encoding="utf-8"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
