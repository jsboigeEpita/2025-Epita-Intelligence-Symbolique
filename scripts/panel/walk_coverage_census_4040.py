#!/usr/bin/env python3
"""#4040 (item 295) — what the taxonomy walk's windows cover, read two ways.

Free and offline: recorded panel states, recorded runs of the neural tier,
recorded judge rows. **No model is called**; the texts come from the recorded
states, in memory; only counts, offsets and opaque document ids are printed or
written.

The walk's passages are ``reading_window_status.fallacy_descent``: one window
per taxonomy branch, merged into the spans the walk read.

``chunks``
    The findings of the recorded tier runs (items 273 and 282), chunk by chunk:
    did the walk read any passage of the chunk? The share of the chunks *with a
    finding* that the walk never read is printed beside its control, the share
    of *all* chunks of the same documents the walk never read. The first says
    something only when it differs from the second.

    The chunk plan is the tier's own (the whole document up to the wide window
    of 8000 characters, tiles of ``WHOLE_TEXT_CALL_CAPACITY`` above it), and the
    mapping is proven: a recorded chunk id is the sha1 of the chunk's text, so
    a chunk that does not hash to it stops the census (exit 4).

    The wide-net (``fallacy_widenet``) also places candidate passages; the same
    counts with its passages are printed beside, with their own control.

``quotes``
    The items the judges kept: where each ``document_quote`` sits, and whether
    the walk read there. Severe losses against strengths, per judge and over
    all of them, on documents longer than ``--min-chars``. Beside each share,
    the same share for a passage of the same length placed anywhere in the same
    document (computed, not drawn).

    A quote is located as in the State on #4040: NFKD, lowercased, accents and
    punctuation folded; the whole quote, else its first 60 characters; a quote
    under 12 folded characters is counted apart. The same passage is counted
    once per pass that quotes it.

Usage::

    python scripts/panel/walk_coverage_census_4040.py chunks \\
        --states <results>/panel_cycles/c28a/states \\
        --records <run1.jsonl> <run2.jsonl> [--out <scratch>/census.json]

    python scripts/panel/walk_coverage_census_4040.py quotes \\
        --results-root <results> --tags c28a c28b c28c c28d \\
        --judge l6 --judge g5 --judge mf [--out <scratch>/quotes.json]

Exit codes: ``0`` the census ran; ``2`` no state was loaded (no measure);
``3`` no run record or no judge item was loaded; ``4`` a chunk did not
reproduce its recorded id.
"""

import argparse
import glob
import hashlib
import json
import pathlib
import sys
import unicodedata

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from argumentation_analysis.core import reading_window as rw  # noqa: E402
from scripts.panel import _common as c  # noqa: E402

#: Files of a judge pass directory that are not a judged row.
NOT_A_ROW = frozenset({"META.json", "attempts-state.json"})
#: Below this many folded characters a quote places nothing.
MIN_QUOTE = 12
#: A quote not found whole is looked for by its first characters.
QUOTE_HEAD = 60
#: "Near" a window: within this many characters of the quote.
NEAR = 1000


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
        "chars_read": status.get("chars_read"),
        "spans": spans,
    }


def widenet_spans(state):
    """The passages the wide-net placed."""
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
    """Does any span of ``spans`` meet ``[first, last)``?"""
    return any(c.overlaps(span, (first, last)) for span in spans)


# --------------------------------------------------------------------------
# chunks: the tier's findings, chunk by chunk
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


def load_states(states_dir):
    paths = sorted(glob.glob(str(pathlib.Path(states_dir) / "*.json")))
    docs = []
    for index, path in enumerate(paths):
        state = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
        text = state.get("raw_text") or ""
        docs.append(
            {
                "index": index,
                "text": text,
                "chunks": tier_chunks(text),
                "descent": descent_record(state),
                "widenet": widenet_spans(state),
            }
        )
    return docs


def load_records(paths):
    """The recorded runs: per file, the outcomes and the documents each arm ran.

    Two runs may share an arm name (item 273's ``default`` and item 282's
    ``default`` are different draws on different days), so the arm is keyed
    by the file it comes from. A document an arm ran without a finding is
    still in that arm's documents: the control counts its chunks.
    """
    runs = []
    for path in paths:
        rows, arm_docs = [], {}
        label = "%s/%s" % (pathlib.Path(path).parent.name, pathlib.Path(path).stem)
        for line in pathlib.Path(path).read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            if "doc" not in row:
                continue
            arm = "%s/%s" % (label, row.get("arm"))
            arm_docs.setdefault(arm, set()).add(row["doc"])
            for outcome in row.get("outcomes") or []:
                rows.append(
                    {
                        "arm": arm,
                        "doc": row["doc"],
                        "chunk": outcome.get("chunk"),
                        "kind": outcome.get("kind"),
                    }
                )
        runs.append({"path": str(path), "rows": rows, "arm_docs": arm_docs})
    return runs


def _chunk_coverage(doc):
    """Per chunk of a document: did the walk read it, did the wide-net place
    a passage in it."""
    return [
        (
            overlaps(doc["descent"]["spans"], first, last),
            overlaps(doc["widenet"], first, last),
        )
        for first, last in doc["chunks"]
    ]


def _unread(coverage, keys, lens):
    """The share of ``keys`` (doc, chunk) a lens never met."""
    missed = sum(not coverage[doc][position][lens] for doc, position in keys)
    return {
        "chunks": len(keys),
        "never_read": missed,
        "share": missed / len(keys) if keys else None,
    }


def _control_keys(docs, doc_indices):
    """Every chunk of the given documents."""
    return {
        (index, position)
        for index in doc_indices
        for position in range(len(docs[index]["chunks"]))
    }


def chunks_census(docs, runs):
    """The counts of the findings against the walk, with their controls."""
    ids = [
        {
            chunk_id(doc["text"], first, last): position
            for position, (first, last) in enumerate(doc["chunks"])
        }
        for doc in docs
    ]
    mismatches = []
    found = {}
    arm_docs = {}
    for run in runs:
        for arm, ran in run["arm_docs"].items():
            arm_docs.setdefault(arm, set()).update(ran)
            found.setdefault(arm, {"findings": [], "chunks": set()})
        for row in run["rows"]:
            position = ids[row["doc"]].get(row["chunk"])
            if position is None:
                mismatches.append(
                    {"run": run["path"], "doc": row["doc"], "chunk": row["chunk"]}
                )
                continue
            if row["kind"] == "fallacy":
                key = (row["doc"], position)
                found[row["arm"]]["findings"].append(key)
                found[row["arm"]]["chunks"].add(key)

    coverage = [_chunk_coverage(doc) for doc in docs]
    arms = {}
    for arm in sorted(found):
        control = _control_keys(docs, arm_docs[arm])
        findings = found[arm]["findings"]
        arms[arm] = {
            "findings": len(findings),
            "walk_findings_never_read": sum(not coverage[d][p][0] for d, p in findings),
            "walk": _unread(coverage, found[arm]["chunks"], 0),
            "walk_control": _unread(coverage, control, 0),
            "widenet": _unread(coverage, found[arm]["chunks"], 1),
            "widenet_control": _unread(coverage, control, 1),
        }

    all_found = set().union(*(data["chunks"] for data in found.values()), set())
    all_docs = set().union(*arm_docs.values(), set())
    control = _control_keys(docs, all_docs)
    documents = []
    for index in sorted(all_docs):
        doc = docs[index]
        with_finding = {key for key in all_found if key[0] == index}
        documents.append(
            {
                "doc": index,
                "chars": len(doc["text"]),
                "chunks": len(doc["chunks"]),
                "never_read": _unread(coverage, _control_keys(docs, [index]), 0)[
                    "never_read"
                ],
                "with_finding": len(with_finding),
                "with_finding_never_read": _unread(coverage, with_finding, 0)[
                    "never_read"
                ],
                "walk_recorded": doc["descent"]["recorded"],
                "walk_branches": doc["descent"]["branches"],
                "walk_spans": len(doc["descent"]["spans"]),
                "walk_chars_read": doc["descent"]["chars_read"],
            }
        )
    return {
        "arms": arms,
        "distinct": {
            "walk": _unread(coverage, all_found, 0),
            "walk_control": _unread(coverage, control, 0),
            "widenet": _unread(coverage, all_found, 1),
            "widenet_control": _unread(coverage, control, 1),
        },
        "mismatched_chunk_ids": mismatches,
        "documents": documents,
    }


def _cell(entry):
    if entry["share"] is None:
        return "-"
    return "%d/%d (%.3f)" % (entry["never_read"], entry["chunks"], entry["share"])


def render_chunks(result):
    lines = [
        "## the walk and the tier's findings, chunk by chunk",
        "",
        "Chunks the walk never read: among the chunks with a finding, and among all "
        "chunks of the same documents (the control).",
        "",
        "| run arm | findings | chunks with a finding, never read | all chunks, never read "
        "| wide-net: with a finding | wide-net: all chunks |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for arm, data in result["arms"].items():
        lines.append(
            "| %s | %d | %s | %s | %s | %s |"
            % (
                arm,
                data["findings"],
                _cell(data["walk"]),
                _cell(data["walk_control"]),
                _cell(data["widenet"]),
                _cell(data["widenet_control"]),
            )
        )
    distinct = result["distinct"]
    lines += [
        "",
        "Distinct chunks over all arms: with a finding, never read %s; all chunks, "
        "never read %s." % (_cell(distinct["walk"]), _cell(distinct["walk_control"])),
        "",
        "| doc | chars | chunks | never read | with a finding | of which never read "
        "| walk recorded | branches | spans | chars read |",
        "|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|",
    ]
    for doc in result["documents"]:
        lines.append(
            "| %d | %d | %d | %d | %d | %d | %s | %s | %d | %s |"
            % (
                doc["doc"],
                doc["chars"],
                doc["chunks"],
                doc["never_read"],
                doc["with_finding"],
                doc["with_finding_never_read"],
                "yes" if doc["walk_recorded"] else "**no**",
                doc["walk_branches"],
                doc["walk_spans"],
                doc["walk_chars_read"],
            )
        )
    return "\n".join(lines)


# --------------------------------------------------------------------------
# quotes: the judged items, against the walk
# --------------------------------------------------------------------------
def folded(text):
    """NFKD, lowercased, combining marks dropped, everything else not
    alphanumeric folded to one space; with the raw index of each character."""
    out, positions = [], []
    previous = " "
    for index, raw in enumerate(text):
        for ch in unicodedata.normalize("NFKD", raw).lower():
            if unicodedata.combining(ch):
                continue
            ch = ch if ch.isalnum() else " "
            if ch == " " and previous == " ":
                continue
            out.append(ch)
            positions.append(index)
            previous = ch
    return "".join(out), positions


def locate_quote(norm, positions, quote):
    """The raw span ``[first, last)`` of a folded quote, or ``None``. The span
    has the quote's length even when only its head was found."""
    start = norm.find(quote)
    if start < 0:
        start = norm.find(quote[:QUOTE_HEAD])
        if start < 0:
            return None
    end = positions[min(len(positions) - 1, start + len(quote) - 1)]
    return positions[start], end + 1


def chance_of_reading(spans, length, size):
    """The share of the placements of a ``size``-long passage in a
    ``length``-long document that meet a span."""
    last_start = max(length - size, 0)
    covered, reached = 0, -1
    for lo, hi in sorted(spans):
        first, final = max(0, lo - size + 1), min(last_start, hi - 1)
        first = max(first, reached + 1)
        if final >= first:
            covered += final - first + 1
            reached = final
    return covered / (last_start + 1)


def item_class(item):
    """``M/severe``, ``M/moderate``… or ``S``."""
    code = str(item.get("code") or "?")
    if code.startswith("S"):
        return "S"
    severity = str(item.get("severity"))
    if "sev" in severity or "grave" in severity:
        severity = "severe"
    return "%s/%s" % (code[:1], severity)


def pass_dirs(results_root, tag, judge):
    prefix = f"judge_panel_3375_{tag}_{judge}_p"
    return sorted(
        path
        for path in pathlib.Path(results_root).glob(prefix + "*")
        if path.is_dir() and path.name[len(prefix) :].isdigit()
    )


def judged_rows(directory):
    """``(doc, row)`` for each judged row of a pass; ``row`` is ``None`` when
    the file does not parse."""
    for path in sorted(directory.glob("*.json")):
        if path.name in NOT_A_ROW:
            continue
        try:
            row = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            yield path.stem, None
            continue
        if isinstance(row, dict) and isinstance(row.get("kept"), list):
            yield row.get("opaque_id"), row


def _tally():
    return {
        "items": 0,
        "located": 0,
        "read": 0,
        "near": 0,
        "no_quote": 0,
        "not_located": 0,
        "chance": 0.0,
    }


def _add(tallies, key, field, value=1):
    for judge in (key[0], "all"):
        entry = tallies.setdefault((judge, key[1]), _tally())
        entry[field] += value


def quotes_census(results_root, tags, judges, min_chars):
    """The kept items of each cycle's judge passes against that cycle's walk."""
    tallies = {}
    documents = {"states": 0, "long": 0, "walk_recorded": 0}
    chars = {"total": 0, "read": 0}
    passes = {}
    unreadable = 0
    for tag in tags:
        states_dir = pathlib.Path(results_root) / "panel_cycles" / tag / "states"
        docs = {}
        for doc in c.docs_in(states_dir):
            state = c.load_state(states_dir, doc)
            text = state.get("raw_text") or ""
            documents["states"] += 1
            if len(text) <= min_chars:
                continue
            record = descent_record(state)
            spans = record["spans"]
            documents["long"] += 1
            documents["walk_recorded"] += int(record["recorded"])
            chars["total"] += len(text)
            chars["read"] += sum(
                max(0, min(hi, len(text)) - max(lo, 0)) for lo, hi in spans
            )
            docs[doc] = (len(text), spans, folded(text))
        for judge in judges:
            directories = pass_dirs(results_root, tag, judge)
            passes[f"{tag}/{judge}"] = len(directories)
            for directory in directories:
                for doc, row in judged_rows(directory):
                    if row is None:
                        unreadable += 1
                        continue
                    if doc not in docs:
                        continue
                    length, spans, (norm, positions) = docs[doc]
                    for item in row["kept"]:
                        key = (judge, item_class(item))
                        _add(tallies, key, "items")
                        quote = folded(item.get("document_quote") or "")[0].strip()
                        if len(quote) < MIN_QUOTE:
                            _add(tallies, key, "no_quote")
                            continue
                        span = locate_quote(norm, positions, quote)
                        if span is None:
                            _add(tallies, key, "not_located")
                            continue
                        first, last = span
                        _add(tallies, key, "located")
                        _add(tallies, key, "read", int(overlaps(spans, first, last)))
                        near = overlaps(spans, max(0, first - NEAR), last + NEAR)
                        _add(tallies, key, "near", int(near))
                        _add(
                            tallies,
                            key,
                            "chance",
                            chance_of_reading(spans, length, last - first),
                        )
    rows = []
    order = ["all"] + list(judges)
    for judge, klass in sorted(tallies, key=lambda k: (order.index(k[0]), k[1])):
        entry = tallies[(judge, klass)]
        located = entry["located"]
        rows.append(
            dict(
                entry,
                judge=judge,
                item_class=klass,
                chance=entry["chance"] / located if located else None,
                share=entry["read"] / located if located else None,
            )
        )
    return {
        "tags": list(tags),
        "min_chars": min_chars,
        "documents": documents,
        "chars": dict(
            chars, share=chars["read"] / chars["total"] if chars["total"] else None
        ),
        "passes": passes,
        "unreadable_rows": unreadable,
        "rows": rows,
    }


def render_quotes(result):
    documents, chars = result["documents"], result["chars"]
    lines = [
        "## the judged quotes and the walk's windows",
        "",
        "Documents over %d characters: %d of %d states, walk recorded on %d."
        % (
            result["min_chars"],
            documents["long"],
            documents["states"],
            documents["walk_recorded"],
        ),
        "Characters of those documents the walk read: %s."
        % (
            "%d/%d (%.3f)" % (chars["read"], chars["total"], chars["share"])
            if chars["share"] is not None
            else "-"
        ),
        "Judge passes read: %s; unreadable rows: %d."
        % (
            ", ".join(f"{key} {count}" for key, count in result["passes"].items()),
            result["unreadable_rows"],
        ),
        "",
        "| judge | class | items | located | in a read window | share | same share, "
        "placed at random | within %d chars | no quote | not located |" % NEAR,
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in result["rows"]:
        share = "-" if row["share"] is None else "%.3f" % row["share"]
        chance = "-" if row["chance"] is None else "%.3f" % row["chance"]
        lines.append(
            "| %s | %s | %d | %d | %d | %s | %s | %d | %d | %d |"
            % (
                row["judge"],
                row["item_class"],
                row["items"],
                row["located"],
                row["read"],
                share,
                chance,
                row["near"],
                row["no_quote"],
                row["not_located"],
            )
        )
    lines += ["", "The same passage is counted once per pass that quotes it."]
    return "\n".join(lines)


# --------------------------------------------------------------------------
def _parser():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    modes = parser.add_subparsers(dest="mode", required=True)
    chunks = modes.add_parser("chunks", help="the tier's findings, chunk by chunk")
    chunks.add_argument(
        "--states", required=True, help="the directory of the recorded states"
    )
    chunks.add_argument(
        "--records",
        required=True,
        nargs="+",
        help="the recorded runs (one .jsonl per file, item 273 and item 282)",
    )
    quotes = modes.add_parser("quotes", help="the judged quotes against the walk")
    quotes.add_argument("--results-root", required=True, help="evaluation/results")
    quotes.add_argument("--tags", required=True, nargs="+", help="cycle tags")
    quotes.add_argument(
        "--judge", action="append", required=True, help="judge family, repeatable"
    )
    quotes.add_argument(
        "--min-chars", type=int, default=20000, help="documents longer than this"
    )
    for mode in (chunks, quotes):
        mode.add_argument("--out", help="a file for the census (JSON, counts only)")
    return parser


def _refuse(message, code):
    print(message, file=sys.stderr)
    return code


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    args = _parser().parse_args(argv)

    if args.mode == "chunks":
        docs = load_states(args.states)
        if not docs:
            return _refuse("no state file was loaded: no measure", 2)
        runs = load_records(args.records)
        if not any(run["rows"] for run in runs):
            return _refuse("no run record was loaded: no measure", 3)
        result = chunks_census(docs, runs)
        mismatches = result["mismatched_chunk_ids"]
        if mismatches:
            for entry in mismatches[:5]:
                print("  %s" % entry, file=sys.stderr)
            return _refuse(
                "a recorded chunk id does not reproduce: %d mismatch(es), the mapping "
                "is not proven" % len(mismatches),
                4,
            )
        directories, loaded = [args.states], len(docs)
        body = render_chunks(result)
    else:
        result = quotes_census(args.results_root, args.tags, args.judge, args.min_chars)
        if not result["documents"]["states"]:
            return _refuse("no state file was loaded: no measure", 2)
        if not result["rows"]:
            return _refuse("no judged item was loaded: no measure", 3)
        directories = [
            pathlib.Path(args.results_root) / "panel_cycles" / tag / "states"
            for tag in args.tags
        ]
        loaded = result["documents"]["states"]
        body = render_quotes(result)

    header = c.render_provenance(
        pathlib.Path(__file__), argv, directories=directories, loaded=loaded
    )
    print(header + "\n\n" + body)
    if args.out:
        out = pathlib.Path(args.out)
        c.ensure_gitignored(out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, indent=1, sort_keys=True), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
