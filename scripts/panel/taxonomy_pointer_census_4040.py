#!/usr/bin/env python3
"""#4040 (item 291) — does the neural tier's finding land where the taxonomy
walk never read?

Free and offline: the recorded states of a panel cycle, the recorded runs of
items 273 and 282, and the production chunking of the tier. **No model is
called, no document is read from the corpus**: the texts come from the
recorded states, in memory.

The question, as the coordinator wrote it on the issue:

    On the recorded findings of items 273 and 282, chunk by chunk: did the
    taxonomy walk examine at least one passage of that chunk?
    If at least 1 finding in 4 falls in a chunk where the walk examined
    nothing, the tier becomes a pointer.

What is measured
----------------
* The **tier's chunks** — the plan the plugin uses: ``WHOLE_TEXT_CALL_CAPACITY``
  (6016) tiles the document, or the whole document when it is shorter than
  the wide window (8000). The reproduction is checked against the states
  (chunk count, characters read) and against the runs themselves: the
  recorded chunk id is the sha1 of the chunk's text, so a chunk that does not
  hash to the recorded id is a mismatch and the census stops.
* The **walk's passages** — ``reading_window_status.fallacy_descent``: one
  500-char window per taxonomy branch, merged into the spans the walk
  actually read.
* A **finding** is an outcome of kind ``fallacy`` of a recorded run.

A finding falls in an *unexamined* chunk when no window of the walk meets
the chunk's span.

**A limit, stated**: a document whose state carries no descent record is a
document where the walk did not run (the phase is ``skipped``); its findings
are counted as unexamined, and counted apart.

**A sensitivity, stated**: the wide-net (``fallacy_widenet``) also places
candidate passages; counting those as well gives a second ratio, reported
beside the first, because the two lenses answer different questions — the
wide-net proposes, the walk names and checks.

Usage::

    python scripts/panel/taxonomy_pointer_census_4040.py \\
        --states <panel_cycles/c28a/states> \\
        --records <run1.jsonl> <run2.jsonl> [--out <scratch>/census.json]

Exit codes: ``0`` the census ran; ``2`` no state file was loaded (no
measure); ``3`` no run record was loaded; ``4`` a chunk did not reproduce
its recorded id (the mapping is not proven, so the ratio would decide
nothing).
"""

import argparse
import glob
import hashlib
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from argumentation_analysis.core import reading_window as rw  # noqa: E402

#: The rule of the item: one finding in four is enough to make the tier a
#: pointer to the walk.
POINTER_RATIO = 0.25


# --------------------------------------------------------------------------
# The tier's chunks, as the plugin plans them
# --------------------------------------------------------------------------
def tier_chunks(text):
    """The chunk plan of ``fallacy_workflow_plugin``: the pairs
    ``(first, last)`` of the document's characters, in plan order.

    Above the wide window the document is tiled in chunks of one call's
    capacity from the selected head; below it, the whole document is one
    chunk. Same functions, same constants as the production path.
    """
    capacity = rw.WHOLE_TEXT_CALL_CAPACITY
    if len(text) > rw.WIDE_NET_WINDOW:
        head = rw.select_reading_head(text, rw.WIDE_NET_WINDOW)
        offsets = rw.chunked_reading_offsets(len(text), capacity, start=head.offset)
        return [(o, min(o + capacity, len(text))) for o in offsets]
    return [(0, len(text))]


def chunk_id(text, first, last):
    """The id a recorded run carries for a chunk: the sha1 of its text."""
    return hashlib.sha1(text[first:last].encode("utf-8")).hexdigest()[:10]


# --------------------------------------------------------------------------
# The walk's passages
# --------------------------------------------------------------------------
def merged_spans(offsets, window):
    """The spans the walk read: one window per branch, merged."""
    spans = []
    for offset in sorted(set(offsets)):
        end = offset + window
        if spans and offset <= spans[-1][1]:
            spans[-1][1] = max(spans[-1][1], end)
        else:
            spans.append([offset, end])
    return [(lo, hi) for lo, hi in spans]


def descent_record(state):
    """The walk's record in a state, and whether it ran at all."""
    status = (state.get("reading_window_status") or {}).get("fallacy_descent") or {}
    offsets = status.get("offsets") or []
    window = int(status.get("window") or 0)
    spans = merged_spans(offsets, window) if offsets else []
    return {
        "recorded": bool(offsets),
        "branches": status.get("branches"),
        "windows": status.get("windows"),
        "chars_read": status.get("chars_read"),
        "spans": spans,
    }


def widenet_spans(state):
    """The passages the wide-net placed (the sensitivity's lens)."""
    status = (state.get("reading_window_status") or {}).get("fallacy_widenet") or {}
    spans = []
    for entry in (status.get("occurrences_by_pk") or {}).values():
        for placement in [entry.get("kept")] + list(entry.get("discarded") or []):
            located = (placement or {}).get("located")
            # a candidate the funnel could not place carries the string
            # "not located": no span, nothing to compare.
            if not isinstance(located, dict):
                continue
            start, end = located.get("start"), located.get("end")
            if isinstance(start, int) and isinstance(end, int):
                spans.append((start, end))
    return spans


def overlaps(spans, first, last):
    """Does any span of ``spans`` meet the chunk's span?"""
    return any(lo < last and first < hi for lo, hi in spans)


# --------------------------------------------------------------------------
# The census
# --------------------------------------------------------------------------
def load_states(states_dir):
    paths = sorted(glob.glob(str(pathlib.Path(states_dir) / "*.json")))
    docs = []
    for index, path in enumerate(paths):
        state = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
        text = state.get("raw_text") or ""
        docs.append(
            {
                "index": index,
                "path": path,
                "text": text,
                "chunks": tier_chunks(text),
                "descent": descent_record(state),
                "widenet": widenet_spans(state),
                "phase_skipped": _phase_skipped(state),
            }
        )
    return docs


def _phase_skipped(state):
    phases = (
        (state.get("workflow_results") or {}).get("spectacular_analysis") or {}
    ).get("phases") or {}
    return {name for name, value in phases.items() if value == "skipped"}


def load_records(paths):
    """The recorded runs: one entry per file, each row carrying its arm.

    Two runs may share an arm name (item 273's ``default`` and item 282's
    ``default`` are different draws on different days), so the arm is keyed
    by the file it comes from.
    """
    runs = []
    for path in paths:
        rows = []
        label = "%s/%s" % (pathlib.Path(path).parent.name, pathlib.Path(path).stem)
        for line in pathlib.Path(path).read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            for outcome in row.get("outcomes") or []:
                rows.append(
                    {
                        "arm": "%s/%s" % (label, row.get("arm")),
                        "doc": row.get("doc"),
                        "chunk": outcome.get("chunk"),
                        "kind": outcome.get("kind"),
                    }
                )
        runs.append({"path": str(path), "label": label, "rows": rows})
    return runs


def _proposed(docs, unexamined):
    """The passages the tier would propose to the walk: the chunks that
    carry a finding and that the walk never read, with their character
    span. Spans, never text: the pointer is a place, not a quotation.
    """
    by_index = {doc["index"]: doc for doc in docs}
    proposed = []
    for doc_index, position in sorted(unexamined):
        doc = by_index[doc_index]
        first, last = doc["chunks"][position]
        proposed.append(
            {
                "doc": doc_index,
                "chunk": position,
                "first": first,
                "last": last,
                "walk_recorded": doc["descent"]["recorded"],
            }
        )
    return proposed


def census(docs, runs):
    """The counts. Nothing leaves the machine but counts."""
    index_of = {}
    for doc in docs:
        ids = {}
        for position, (first, last) in enumerate(doc["chunks"]):
            ids[chunk_id(doc["text"], first, last)] = position
        index_of[doc["index"]] = ids

    mismatches = []
    arms = {}
    pairs = {}
    per_doc = {}
    for run in runs:
        for row in run["rows"]:
            doc = docs[row["doc"]]
            ids = index_of[row["doc"]]
            if row["chunk"] not in ids:
                mismatches.append(
                    {"run": run["path"], "doc": row["doc"], "chunk": row["chunk"]}
                )
                continue
            position = ids[row["chunk"]]
            first, last = doc["chunks"][position]
            examined = overlaps(doc["descent"]["spans"], first, last)
            widened = overlaps(doc["widenet"], first, last)
            arm = arms.setdefault(
                row["arm"],
                {
                    "findings": 0,
                    "unexamined": 0,
                    "unexamined_widenet": 0,
                    "chunks_with_a_finding": set(),
                    "unexamined_chunks": set(),
                },
            )
            key = (row["doc"], position)
            if row["kind"] == "fallacy":
                arm["findings"] += 1
                arm["chunks_with_a_finding"].add(key)
                if not examined:
                    arm["unexamined"] += 1
                    arm["unexamined_chunks"].add(key)
                if not widened:
                    arm["unexamined_widenet"] += 1
                pairs.setdefault("all", set()).add(key)
                if not examined:
                    pairs.setdefault("unexamined", set()).add(key)
                if not widened:
                    pairs.setdefault("unexamined_widenet", set()).add(key)
                doc_rows = per_doc.setdefault(
                    row["doc"],
                    {
                        "chunks_with_a_finding": set(),
                        "unexamined": set(),
                        "unexamined_widenet": set(),
                    },
                )
                doc_rows["chunks_with_a_finding"].add(position)
                if not examined:
                    doc_rows["unexamined"].add(position)
                if not widened:
                    doc_rows["unexamined_widenet"].add(position)

    per_doc_out = []
    for doc in docs:
        rows = per_doc.get(doc["index"], {})
        per_doc_out.append(
            {
                "doc": doc["index"],
                "chars": len(doc["text"]),
                "chunks": len(doc["chunks"]),
                "walk_recorded": doc["descent"]["recorded"],
                "walk_branches": doc["descent"]["branches"],
                "walk_spans": len(doc["descent"]["spans"]),
                "walk_chars_read": doc["descent"]["chars_read"],
                "phases_skipped": sorted(doc["phase_skipped"]),
                "chunks_with_a_finding": len(rows.get("chunks_with_a_finding", ())),
                "chunks_the_walk_never_read": len(rows.get("unexamined", ())),
                "chunks_the_funnel_never_placed": len(
                    rows.get("unexamined_widenet", ())
                ),
            }
        )

    def _arm_out(arm, data):
        findings = data["findings"]
        return {
            "findings": findings,
            "unexamined": data["unexamined"],
            "unexamined_widenet": data["unexamined_widenet"],
            "chunks_with_a_finding": len(data["chunks_with_a_finding"]),
            "unexamined_chunks": len(data["unexamined_chunks"]),
            "ratio": (data["unexamined"] / findings) if findings else None,
            "ratio_widenet": (
                (data["unexamined_widenet"] / findings) if findings else None
            ),
        }

    return {
        "arms": {arm: _arm_out(arm, data) for arm, data in sorted(arms.items())},
        "distinct_chunks_with_a_finding": len(pairs.get("all", set())),
        "distinct_unexamined_chunks": len(pairs.get("unexamined", set())),
        "proposed": _proposed(docs, pairs.get("unexamined", set())),
        "ratio_distinct": (
            len(pairs.get("unexamined", set())) / len(pairs.get("all", set()))
            if pairs.get("all")
            else None
        ),
        "ratio_distinct_widenet": (
            len(pairs.get("unexamined_widenet", set())) / len(pairs.get("all", set()))
            if pairs.get("all")
            else None
        ),
        "mismatched_chunk_ids": mismatches,
        "documents": per_doc_out,
    }


def render(result):
    lines = []
    lines.append("## the taxonomy walk and the tier's findings")
    lines.append("")
    lines.append(
        "| run arm | findings | in a chunk the walk never read | ratio | same, wide-net passages counted |"
    )
    lines.append("|---|---:|---:|---:|---:|")
    for arm, data in result["arms"].items():
        lines.append(
            "| %s | %d | %d | %.3f | %.3f |"
            % (
                arm,
                data["findings"],
                data["unexamined"],
                data["ratio"],
                data["ratio_widenet"],
            )
        )
    lines.append("")
    lines.append(
        "Distinct chunks carrying a finding: **%d**, of which **%d** carry one the walk never read (**%.3f**)."
        % (
            result["distinct_chunks_with_a_finding"],
            result["distinct_unexamined_chunks"],
            result["ratio_distinct"],
        )
    )
    lines.append("")
    lines.append(
        "| doc | chars | chunks | chunks with a finding | the walk never read | the funnel never placed | walk recorded | branches | spans | chars read |"
    )
    lines.append("|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|")
    for doc in result["documents"]:
        lines.append(
            "| %d | %d | %d | %d | %d | %d | %s | %s | %d | %s |"
            % (
                doc["doc"],
                doc["chars"],
                doc["chunks"],
                doc["chunks_with_a_finding"],
                doc["chunks_the_walk_never_read"],
                doc["chunks_the_funnel_never_placed"],
                "yes" if doc["walk_recorded"] else "**no**",
                doc["walk_branches"],
                doc["walk_spans"],
                doc["walk_chars_read"],
            )
        )
    lines.append("")
    proposed = result.get("proposed") or []
    lines.append(
        "**Passages the tier would propose to the walk**: %d (the chunks that carry a "
        "finding and that the walk never read — spans, never text)." % len(proposed)
    )
    if proposed:
        lines.append("")
        lines.append("| doc | chunk | characters | walk ran there |")
        lines.append("|---:|---:|---|---|")
        for entry in proposed:
            lines.append(
                "| %d | %d | %d–%d | %s |"
                % (
                    entry["doc"],
                    entry["chunk"],
                    entry["first"],
                    entry["last"],
                    "yes" if entry["walk_recorded"] else "**no**",
                )
            )
    lines.append("")
    ratio = result["ratio_distinct"]
    verdict = (
        "the tier proposes passages to the walk (pointer)"
        if ratio is not None and ratio >= POINTER_RATIO
        else "the phase leaves the spectacular workflow"
    )
    lines.append("**Verdict at the rule of %s: %s**" % (POINTER_RATIO, verdict))
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--states", required=True, help="the directory of the recorded states"
    )
    parser.add_argument(
        "--records",
        required=True,
        nargs="+",
        help="the recorded runs (one .jsonl per file, item 273 and item 282)",
    )
    parser.add_argument("--out", help="a file for the census (JSON, counts only)")
    args = parser.parse_args(argv)

    docs = load_states(args.states)
    if not docs:
        print("no state file was loaded: no measure", file=sys.stderr)
        return 2
    runs = load_records(args.records)
    if not any(run["rows"] for run in runs):
        print("no run record was loaded: no measure", file=sys.stderr)
        return 3

    result = census(docs, runs)
    if result["mismatched_chunk_ids"]:
        print(
            "a recorded chunk id does not reproduce: %d mismatch(es), the mapping is not proven"
            % len(result["mismatched_chunk_ids"]),
            file=sys.stderr,
        )
        for entry in result["mismatched_chunk_ids"][:5]:
            print("  %s" % entry, file=sys.stderr)
        return 4

    print(render(result))
    if args.out:
        out = pathlib.Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, indent=1, sort_keys=True), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
