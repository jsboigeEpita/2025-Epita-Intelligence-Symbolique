#!/usr/bin/env python
"""#3556 (c25 item) — where the name check finds a player the record left unnamed.

The strategist records, for a player whose stance carries no quote, whether the
DOCUMENT names that player and where (``named_offset``). Panel cycle 25 read a
render saying a player's position was not attributed to the text while the
document names it — the name check had missed. This instrument asks the same
question the producer asks, on every player of every recorded state, and prints
how many the checked-out code names that the record did not.

Free by construction: the recorded states only, no model call, no network, no
JVM. The replay calls the production :func:`anchor_player` on the recorded
player dict and the recorded ``raw_text``, with the recorded players as peers —
the same inputs the run had. What it does NOT measure: whether the code the
cycle RAN is the checked-out code. Run it twice (once with another revision's
``strategist.py`` swapped in, as the born-red control does) to attribute a
flip to a change; the record column is what the cycle actually wrote.

A flip is read by eye against its sentence: the sheet (``--sheet``) carries one
row per flip with the sentence that produced the offset, and it is refused
outside a gitignored path — corpus text never reaches a tracked file (#2168,
#2353).

Labels are the panel's own positions (``d<N>``) — ``--panel-file``, or by
default the panel the cycle recorded — and ``s<N>`` without one (#3910); each
directory is labelled on its own behind its ``== <path>`` line. The
``labels:`` line names the panel file; one that cannot be read is refused
(exit ``2``). Exit 0 on a completed replay, 2 when no state was
loaded — a zero over no state is not a measurement.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.panel._common import (  # noqa: E402
    REPO_ROOT,
    doc_labels,
    docs_in,
    ensure_gitignored,
    labels_note,
    load_state,
    render_provenance,
    resolve_panel,
)

from argumentation_analysis.agents.core.context import (
    MODEL_KNOWLEDGE_BASIS,
)  # noqa: E402
from argumentation_analysis.agents.core.context.strategist import (  # noqa: E402
    _NAME_CONJUNCTIONS,
    _name_in_text,
    _name_without_leading_article,
    _proper_noun_offset,
    _surname_form,
    anchor_player,
)

INSTRUMENT = Path(__file__).resolve()

#: The causes a flip can have, in the priority order the producer applies.
#: ``none`` is "no step finds this name": it cannot be the cause of a flip,
#: and naming it keeps an unrelated name from being reported as a compound.
CAUSES = (
    "plain",
    "articleless",
    "whitespace",
    "surname",
    "conjunct",
    "no_name",
    "none",
)


def _literal_pattern(name: str) -> Optional["re.Pattern[str]"]:
    """The pre-#3556 whole-word pattern: one literal string, no whitespace
    freedom. Its only role here is to NAME the cause of a flip, never to
    decide one."""
    cleaned = str(name or "").strip()
    if not cleaned:
        return None
    return re.compile(r"(?<!\w)" + re.escape(cleaned) + r"(?!\w)", re.IGNORECASE)


def cause_of(name: str, raw_text: str) -> str:
    """Which step of the checked-out name check finds ``name`` in the text.

    ``whitespace``, ``conjunct`` and ``surname`` are steps added by this
    issue's items; ``plain``, ``articleless`` and ``no_name`` are the
    pre-existing steps. The literal pattern separates a whitespace match
    from a literal one at the same step, so the count says WHICH rule fired
    rather than only that one did. ``surname`` names the step that finds
    the name; the producer's peer guard is not re-run here, and a flip is
    only reported where the producer passed it.
    """
    cleaned = str(name or "").strip()
    if not cleaned:
        return "no_name"
    if _name_in_text(cleaned, raw_text) is not None:
        literal = _literal_pattern(cleaned)
        if literal is not None and literal.search(raw_text) is None:
            return "whitespace"
        return "plain"
    articleless = _name_without_leading_article(cleaned)
    if articleless and _name_in_text(articleless, raw_text) is not None:
        literal = _literal_pattern(articleless)
        if literal is not None and literal.search(raw_text) is None:
            return "whitespace"
        return "articleless"
    surname = _surname_form(cleaned)
    if surname is not None and _proper_noun_offset(surname, raw_text) is not None:
        return "surname"
    lowered = cleaned.casefold()
    if not any(separator in lowered for separator in _NAME_CONJUNCTIONS):
        return "none"
    return "conjunct"


def _named(record: Dict[str, Any]) -> bool:
    offset = record.get("named_offset")
    return isinstance(offset, int) and not isinstance(offset, bool)


def _player_rows(raw_text: str, players: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Replay the producer on every recorded player, one row each."""
    rows: List[Dict[str, Any]] = []
    for index, player in enumerate(players or []):
        if not isinstance(player, dict):
            continue
        replayed = anchor_player(player, raw_text, players)
        quoted = bool(str(player.get("quote") or "").strip())
        named_before = _named(player)
        named_after = _named(replayed)
        rows.append(
            {
                "index": index,
                "name": str(player.get("name") or ""),
                "role": str(player.get("role") or ""),
                "quoted": quoted,
                "basis_before": str(player.get("basis") or ""),
                "anchor_before": str(player.get("anchor") or ""),
                "named_before": named_before,
                "named_after": named_after,
                "offset_after": replayed.get("named_offset") if named_after else None,
                "cause": (
                    cause_of(str(player.get("name") or ""), raw_text)
                    if named_after and not named_before
                    else ""
                ),
                "anchor_after": str(replayed.get("anchor") or ""),
                "basis_after": str(replayed.get("basis") or ""),
            }
        )
    return rows


def _sentence(raw_text: str, offset: Any, name: str) -> str:
    """The sentence the naming sits in — what a by-eye read needs."""
    if not isinstance(offset, int) or isinstance(offset, bool):
        return ""
    if not (0 <= offset < len(raw_text)):
        return ""
    lo = max(raw_text.rfind(ch, 0, offset) for ch in ".!?\n") + 1
    ends = [raw_text.find(ch, offset) for ch in ".!?\n"]
    found = [end for end in ends if end >= 0]
    hi = min(found) + 1 if found else len(raw_text)
    return raw_text[lo:hi].strip()


def measure(directory: Path) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Every player of every state in ``directory``, replayed.

    The basis counters read EVERY player; the ``anchor`` counter reads only
    the players whose record KEPT a quote. A recorded state is the producer's
    OUTPUT, not its input: a player the unanchored branch emptied has no quote
    left, so replaying it can only say what a quote-less reply gives — its
    ``anchor`` difference would measure the record's own normalisation, not
    this code. Where the record kept the quote, the replay has the inputs and
    an anchor change is attributable.
    """
    docs = docs_in(directory)
    players_total = 0
    no_quote = 0
    named_before_total = 0
    named_after_total = 0
    flips_up: List[Dict[str, Any]] = []
    flips_down = 0
    causes = {cause: 0 for cause in CAUSES}
    basis_to_model = 0
    basis_to_text = 0
    anchor_changes = 0
    rows_by_doc: Dict[str, List[Dict[str, Any]]] = {}
    for doc in docs:
        state = load_state(directory, doc)
        raw_text = state.get("raw_text") or ""
        players = state.get("strategic_read", {}).get("players") or []
        rows = _player_rows(raw_text, players)
        rows_by_doc[doc] = rows
        for row in rows:
            players_total += 1
            before, after = row["basis_before"], row["basis_after"]
            if before == "text" and after == MODEL_KNOWLEDGE_BASIS:
                basis_to_model += 1
            elif before == MODEL_KNOWLEDGE_BASIS and after == "text":
                basis_to_text += 1
            if row["quoted"] and row["anchor_before"] != row["anchor_after"]:
                anchor_changes += 1
            if row["quoted"]:
                continue
            no_quote += 1
            named_before_total += int(row["named_before"])
            named_after_total += int(row["named_after"])
            if row["named_after"] and not row["named_before"]:
                row["sentence"] = _sentence(raw_text, row["offset_after"], row["name"])
                flips_up.append(row)
                if row["cause"] in causes:
                    causes[row["cause"]] += 1
            elif row["named_before"] and not row["named_after"]:
                flips_down += 1
    summary = {
        "docs": docs,
        "players": players_total,
        "no_quote": no_quote,
        "named_before": named_before_total,
        "named_after": named_after_total,
        "flips_up": flips_up,
        "flips_down": flips_down,
        "causes": causes,
        "basis_to_model": basis_to_model,
        "basis_to_text": basis_to_text,
        "anchor_changes": anchor_changes,
    }
    return summary, rows_by_doc


def _cause_line(causes: Dict[str, int]) -> str:
    return " ".join(f"{cause}={causes[cause]}" for cause in CAUSES)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("states", nargs="+", help="cycle states directories")
    parser.add_argument(
        "--panel-file",
        default=None,
        help="the panel's ids, one per line: a label is then the panel position (d<N>)",
    )
    parser.add_argument(
        "--sheet",
        default=None,
        help="gitignored TSV of every flip, with the sentence that caused it",
    )
    args = parser.parse_args(argv)

    directories = [Path(item) for item in args.states]
    try:
        panel, panel_file = resolve_panel(directories[0], args.panel_file)
    except ValueError as exc:
        print(f"panel file refused: {exc}")
        return 2
    sheet_rows: List[str] = []
    loaded = 0
    total_players = 0
    total_flips = 0
    summary_by_dir: List[Tuple[Path, Dict[str, Any]]] = []
    for directory in directories:
        if not directory.is_dir():
            print(f"== {directory}\n(no such directory)")
            summary_by_dir.append((directory, {"error": "missing"}))
            continue
        summary, rows_by_doc = measure(directory)
        loaded += len(summary["docs"])
        total_players += summary["players"]
        total_flips += len(summary["flips_up"])
        summary_by_dir.append((directory, summary))
        labels = doc_labels(summary["docs"], panel)
        print(f"== {directory}")
        for doc in summary["docs"]:
            rows = [row for row in rows_by_doc.get(doc, []) if not row["quoted"]]
            if not rows:
                continue
            flips = [
                row for row in rows if row["named_after"] and not row["named_before"]
            ]
            if not flips:
                continue
            names = ", ".join(
                f"players[{row['index']}] ({row['role'] or '?'}, {row['cause']})"
                for row in flips
            )
            print(f"  {labels.get(doc, doc)}: +{len(flips)} — {names}")
            for row in flips:
                sheet_rows.append(
                    "\t".join(
                        [
                            directory.name,
                            labels.get(doc, doc),
                            str(row["index"]),
                            row["name"],
                            row["role"],
                            row["cause"],
                            str(row["offset_after"]),
                            row["sentence"],
                        ]
                    )
                )
        print(
            f"  states={len(summary['docs'])} players={summary['players']} "
            f"no_quote={summary['no_quote']} "
            f"named record={summary['named_before']} "
            f"replay={summary['named_after']} "
            f"flips +{len(summary['flips_up'])}/-{summary['flips_down']} "
            f"({_cause_line(summary['causes'])}) "
            f"basis text->model={summary['basis_to_model']} "
            f"model->text={summary['basis_to_text']} "
            f"anchor changes={summary['anchor_changes']}"
        )
    print("TOTAL " f"states={loaded} players={total_players} flips_up={total_flips}")
    print(
        render_provenance(
            INSTRUMENT,
            sys.argv[1:] if argv is None else argv,
            directories=directories,
            loaded=loaded,
        )
    )
    print(labels_note(panel_file))
    if args.sheet and sheet_rows:
        sheet_path = Path(args.sheet)
        ensure_gitignored(sheet_path, REPO_ROOT)
        header = "cycle\tdoc\tplayer\tname\trole\tcause\toffset\tsentence\n"
        sheet_path.write_text(header + "\n".join(sheet_rows) + "\n", encoding="utf-8")
        print(f"sheet: {len(sheet_rows)} flip(s) written to the gitignored path")
    if loaded == 0:
        print("no state loaded — a zero over no state is not a measurement")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
