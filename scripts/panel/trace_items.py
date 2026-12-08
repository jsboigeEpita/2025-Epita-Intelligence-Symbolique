"""Free tracer: where each judge item of a panel cycle stands in the recorded state.

    python scripts/panel/trace_items.py --states-dir <cycle>/states \\
        --consensus-dir <results>/judge_panel_3375_<cycle>_<family>_cons6 [...] \\
        --out <results>/panel_cycles/<cycle>/trace.jsonl

No model call, no network: it reads the judge's stored rows and the pipeline's
recorded states. It is the step that turns a verdict table into defect
classes — each item gets the stage at which the pipeline lost it.

For an **M1** (an observation no line of the analysis carries), the hops are:

  located   the judge's document quote is found in the document
  named     a positioned first-reading move overlaps it
  unit      a unit of the per-argument population overlaps it (selector's rule)
  examined  a unit the per-argument pass examined overlaps it
  finding   a retained fallacy targets one of those units
  reviewed  a coverage-review item overlaps it
  rendered  a six-word run of the passage appears in an act

and the stage is the first hop that fails (``STAGES``). A passage the
coverage review reached counts as found whatever its unit hops say: the review
examines passages outside the per-argument pass.

For an **M2** (a claim of the analysis the document contradicts), the stage
names the acts that carry the pipeline quote.

Each document's population is the one that reproduces its recorded selection
(``_common.resolve_population``). A document whose record no population
reproduces is listed as ``unfaithful``: its ``named_no_unit`` and
``unit_not_examined`` stages describe today's code, not the run.

The jsonl carries quotes and stays under a gitignored path; stdout prints
counts and the ids the judge rows carry.

A trace never replaces a recorded one that names a family it lacks (#3938):
the recorded trace stays, this one goes beside it (``trace.<families>.jsonl``)
and a ``hold:`` line says so — the condition-2 reading's own rule (#3892).
Under ``--refuse-holds``, the cycle runner's mode, that hold exits 3.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.panel import _common as c  # noqa: E402

STAGE_UNLOCATED = "unlocated"
STAGE_NOT_NAMED_NO_UNIT = "not_named_no_unit"
STAGE_NAMED_NO_UNIT = "named_no_unit"
STAGE_UNIT_NOT_EXAMINED = "unit_not_examined"
STAGE_EXAMINED_NO_FINDING = "examined_no_finding"
STAGE_FOUND_NOT_RENDERED = "found_not_rendered"
STAGE_RENDERED_JUDGE_DISAGREES = "rendered_judge_disagrees"
STAGES = (
    STAGE_UNLOCATED,
    STAGE_NOT_NAMED_NO_UNIT,
    STAGE_NAMED_NO_UNIT,
    STAGE_UNIT_NOT_EXAMINED,
    STAGE_EXAMINED_NO_FINDING,
    STAGE_FOUND_NOT_RENDERED,
    STAGE_RENDERED_JUDGE_DISAGREES,
)
M2_STAGE_PREFIX = "m2_in_"
# The cycle runner's wiring, the same code as condition2.EXIT_HELD: a held
# trace stops the cycle instead of finishing green over a narrower record.
EXIT_HELD = 3


def m1_stage(row: Dict[str, Any]) -> str:
    """The first hop an M1 row fails."""
    if not row.get("located"):
        return STAGE_UNLOCATED
    if row["reviewed"] or (row["examined"] and row["finding"]):
        return (
            STAGE_RENDERED_JUDGE_DISAGREES
            if row["rendered"]
            else STAGE_FOUND_NOT_RENDERED
        )
    if row["examined"]:
        return STAGE_EXAMINED_NO_FINDING
    if row["unit"]:
        return STAGE_UNIT_NOT_EXAMINED
    if row["named"]:
        return STAGE_NAMED_NO_UNIT
    return STAGE_NOT_NAMED_NO_UNIT


def trace_item(index: c.DocIndex, item: Dict[str, Any]) -> Dict[str, Any]:
    """The hops and the stage of one judge item."""
    row: Dict[str, Any] = {
        "code": item["code"],
        "support": item.get("support"),
        "central": bool(item.get("on_central_thesis")),
        "note": item.get("note"),
        "document_quote": item.get("document_quote"),
        "pipeline_quote": item.get("pipeline_quote"),
        "zeroshot_quote": item.get("zeroshot_quote"),
    }
    if item["code"] == "M2":
        runs = c.word_runs(item.get("pipeline_quote") or "")
        row["acts"] = sorted(act for act in c.ACTS if runs & index.act_runs[act])
        row["stage"] = M2_STAGE_PREFIX + (
            "+".join(act.split("_")[0] for act in row["acts"]) or "none"
        )
        return row
    span = index.locate(item.get("document_quote"))
    row["located"] = span is not None
    if span is not None:
        hit = c.units_overlapping(index.units, span, index.starts)
        examined = [u.unit_id for u in hit if u.unit_id in index.examined]
        passage_runs = c.word_runs(index.raw[span[0] : span[1]])
        row.update(
            named=any(c.overlaps(move, span) for move in index.moves),
            unit=bool(hit),
            examined=bool(examined),
            finding=any(index.targets.get(unit_id) for unit_id in examined),
            reviewed=any(c.overlaps(item_span, span) for item_span in index.review),
            rendered=sorted(
                act for act in c.ACTS if passage_runs & index.act_runs[act]
            ),
        )
    row["stage"] = m1_stage(row)
    return row


def trace(
    states_dir: Path, consensus_dirs: Sequence[Path]
) -> tuple[List[Dict[str, Any]], Dict[str, c.DocIndex]]:
    """Every M1 / M2 item of the given directories, traced."""
    indexes: Dict[str, c.DocIndex] = {}
    rows: List[Dict[str, Any]] = []
    for family, doc, bucket, item in c.iter_judge_items(consensus_dirs):
        if doc not in indexes:
            indexes[doc] = c.build_doc_index(doc, c.load_state(states_dir, doc))
        row = {"family": family, "doc": doc, "bucket": bucket}
        row.update(trace_item(indexes[doc], item))
        rows.append(row)
    return rows, indexes


def summarise(rows: Sequence[Dict[str, Any]]) -> Dict[tuple, Dict[str, int]]:
    """Stage counts per (family, code, central|other)."""
    by: Dict[tuple, Counter] = defaultdict(Counter)
    for row in rows:
        key = (row["family"], row["code"], "central" if row["central"] else "other")
        by[key][row["stage"]] += 1
    return {key: dict(counter) for key, counter in sorted(by.items())}


def recorded_trace_families(out: Path) -> List[str]:
    """The families a recorded trace's rows name: their consensus directory,
    the ``family`` of each row. A line that does not read as a row names none."""
    if not out.is_file():
        return []
    names = set()
    for line in out.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and isinstance(row.get("family"), str):
            names.add(row["family"])
    return sorted(names)


def _side_name(recorded: Sequence[str], families: Sequence[str]) -> str:
    """The family names that file the trace written beside the record.

    Consensus directories of one cycle share their head (seed and tag):
    ``judge_panel_3375_c25_l6_cons6`` and ``..._z2_cons6`` are ``l6`` and
    ``z2``. The head is what the directories of both traces have in common,
    taken back to its last ``_`` — so a trace of one family is still named by
    that family, and a record of another cycle leaves its tag in the name.
    The full directory names when two of the families would read alike.
    """
    new = sorted(set(families))
    bare = {name: re.sub(r"_cons\d+$", "", name) for name in set(recorded) | set(new)}
    prefix = os.path.commonprefix(list(bare.values()))
    prefix = prefix[: prefix.rfind("_") + 1] if "_" in prefix else ""
    names = [bare[name][len(prefix) :] for name in new]
    if all(names) and len(set(names)) == len(names):
        return "+".join(names)
    return "+".join(new)


def keep_wider_trace(out: Path, families: Sequence[str]) -> Tuple[Path, List[str]]:
    """Where this trace may be written without losing a family (#3938).

    A trace never replaces a recorded one that names a family it lacks: on
    c25, an invocation judging g5 after l6 and z2 rewrote the cycle's trace
    from the invocation's families alone. The recorded trace stays, this one
    goes beside it (``trace.<families>.jsonl``). Returns the path to write
    and the families the record names and this trace lacks.
    """
    recorded = recorded_trace_families(out)
    lacking = sorted(set(recorded) - set(families))
    if not lacking:
        return out, []
    names = _side_name(recorded, families) or "none"
    return out.with_name(f"{out.stem}.{names}{out.suffix}"), lacking


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n\n", 1)[0],
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--states-dir", type=Path, required=True)
    parser.add_argument(
        "--consensus-dir",
        type=Path,
        nargs="+",
        required=True,
        help="consensus (or pass) directories of the judge, one per family",
    )
    parser.add_argument(
        "--out", type=Path, required=True, help="jsonl of the traced rows (gitignored)"
    )
    parser.add_argument(
        "--refuse-holds",
        action="store_true",
        help="exit EXIT_HELD (3) when the recorded trace names a family this "
        "trace lacks: the cycle runner's wiring, so the cycle stops over a "
        "narrower trace. A standalone replay keeps rc 0.",
    )
    args = parser.parse_args(argv)
    c.ensure_gitignored(args.out)

    rows, indexes = trace(args.states_dir, args.consensus_dir)
    families = sorted({row["family"] for row in rows})
    out, lacking = keep_wider_trace(args.out, families)
    c.ensure_gitignored(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in rows),
        encoding="utf-8",
    )
    print(f"items traced: {len(rows)} over {len(indexes)} document(s) -> {out}")
    for key, stages in summarise(rows).items():
        print(" ", key, stages)
    kinds = Counter(index.population_kind for index in indexes.values())
    print("population:", dict(kinds))
    unfaithful = sorted(
        doc
        for doc, index in indexes.items()
        if index.population_kind == c.POPULATION_UNFAITHFUL
    )
    if unfaithful:
        print(
            f"UNFAITHFUL replay on {len(unfaithful)} document(s): {unfaithful} — "
            "their unit stages describe today's code, not the recorded run"
        )
    print("k/N:", {doc: (index.k, index.n) for doc, index in sorted(indexes.items())})
    if lacking:
        print(
            f"hold: the recorded {args.out.name} names families {lacking} this "
            f"trace lacks: it is kept, this trace is written to {out.name}"
        )
        if args.refuse_holds:
            return EXIT_HELD
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
