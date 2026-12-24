#!/usr/bin/env python3
"""#4040 (item 282) — the reading of a ``neural_tier_stability_4040`` run.

Free, no LLM call, no network, no JVM: the JSONL of the run is read, and
nothing else. It answers the two questions of the item and writes the list
the hand-read needs.

* **(a)** the label hold rate between two identical draws, per arm pair;
* **(b)** the findings the « none » arm removes — the candidate list for the
  reading, one row per finding that disappears.

The hold rate is counted per chunk, by taxonomy node id: a chunk's label is
the node the reply named. A chunk that carries no finding in a draw counts
as no label there, so "lost" is a finding the other draw does not carry.

**No corpus text reaches the output**: the rows carry the chunk's sha1
prefix, its length, the node id and the node name. The text stays in the
chunk dumps, read by the reader.

Usage::

    python scripts/panel/neural_tier_stability_analysis_4040.py <results.jsonl> \\
        [--drops <drops.json>]

Exit codes: ``0`` the reading happened; ``2`` no line was read (no measure
at all).
"""

import argparse
import csv
import json
import pathlib
import statistics
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from argumentation_analysis.utils.taxonomy_loader import (  # noqa: E402
    get_taxonomy_path,
)

#: The arm pairs the reading compares, in the order the item asks them.
PAIRS = (
    ("default", "default2"),
    ("t0a", "t0b"),
    ("t0n_a", "t0n_b"),
    ("t0a", "t0n_a"),
    ("t0b", "t0n_b"),
)

FAMILY = {}
with open(get_taxonomy_path(), encoding="utf-8-sig", newline="") as handle:
    for row in csv.DictReader(handle):
        FAMILY[str(row.get("PK", "")).strip()] = str(row.get("Famille", "")).strip()


def finding(outcome):
    """The label a chunk carries, or None when it carries none."""
    if outcome["kind"] != "fallacy" or outcome["pk"] is None:
        return None
    return str(outcome["pk"])


def compare(first, second, totals):
    """Compare two arms chunk by chunk."""
    left = {o["chunk"]: finding(o) for o in first["outcomes"]}
    right = {o["chunk"]: finding(o) for o in second["outcomes"]}
    assert left.keys() == right.keys(), (first["doc"], "chunks differ")
    for chunk, a in left.items():
        b = right[chunk]
        if a and b:
            if a == b:
                totals["same"] += 1
            else:
                totals["other node"] += 1
                family_a = FAMILY.get(a.split("|")[0])
                family_b = FAMILY.get(b.split("|")[0])
                if family_a and family_a == family_b:
                    totals["  of which same family"] += 1
        elif a:
            totals["lost"] += 1
        elif b:
            totals["new"] += 1
        else:
            totals["none both"] += 1


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", help="the JSONL of the run")
    parser.add_argument("--drops", default="", help="where to write the list")
    args = parser.parse_args()

    path = pathlib.Path(args.results)
    lines = [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if not lines:
        print(f"no line in {path}", file=sys.stderr)
        raise SystemExit(2)
    by = {(line["doc"], line["arm"]): line for line in lines}
    docs = sorted({line["doc"] for line in lines})
    arms = sorted({line["arm"] for line in lines})
    print("documents", len(docs), "lines", len(lines), "arms", arms)

    for first, second in PAIRS:
        if not any((doc, first) in by for doc in docs) or not any(
            (doc, second) in by for doc in docs
        ):
            continue
        totals = {
            key: 0
            for key in (
                "same",
                "other node",
                "  of which same family",
                "lost",
                "new",
                "none both",
            )
        }
        for doc in docs:
            if (doc, first) not in by or (doc, second) not in by:
                continue
            compare(by[(doc, first)], by[(doc, second)], totals)
        found = totals["same"] + totals["other node"] + totals["lost"]
        changed = totals["other node"] + totals["lost"]
        family_same = totals["same"] + totals["  of which same family"]
        print(f"\n{first} -> {second}: {totals}")
        if found:
            print(
                f"  findings in {first}: {found}; changed or lost: {changed} "
                f"({100 * changed / found:.0f} %) => labels that hold: "
                f"{100 * totals['same'] / found:.0f} of 100"
            )
            print(
                f"  labels that hold on the node or on its family: "
                f"{100 * family_same / found:.0f} of 100"
            )
        else:
            print("  no finding to compare")

    for arm in arms:
        calls = [c for doc in docs for c in by[(doc, arm)]["calls"]]
        ok = [c for c in calls if c["status"] == "ok"]
        cut = [c for c in ok if c["finish"] != ["stop"]]
        tokens = [c["completion_tokens"] for c in ok if c["completion_tokens"]]
        seconds = [c["s"] for c in ok]
        kinds = {}
        for doc in docs:
            for outcome in by[(doc, arm)]["outcomes"]:
                kinds[outcome["kind"]] = kinds.get(outcome["kind"], 0) + 1
        print(
            f"\n{arm}: {len(calls)} calls, {len(calls) - len(ok)} failed, "
            f"{len(cut)} not stopped; completion tokens total {sum(tokens)}, "
            f"median {statistics.median(tokens) if tokens else 0}, "
            f"max {max(tokens) if tokens else 0}; seconds per call "
            f"median {statistics.median(seconds) if seconds else 0:.1f}, "
            f"total {sum(seconds):.0f}; wall sum "
            f"{sum(by[(d, arm)]['wall_s'] for d in docs):.0f}s; "
            f"temperature sent "
            f"{sorted({str(c.get('temperature_sent')) for c in calls})}; "
            f"served {sorted({str(c.get('served')) for c in calls})}; kinds {kinds}"
        )

    drops = []
    for first, second in (("t0a", "t0n_a"), ("t0b", "t0n_b")):
        for doc in docs:
            if (doc, first) not in by or (doc, second) not in by:
                continue
            left = {o["chunk"]: o for o in by[(doc, first)]["outcomes"]}
            right = {o["chunk"]: o for o in by[(doc, second)]["outcomes"]}
            for chunk, outcome in left.items():
                label = finding(outcome)
                if label and not finding(right[chunk]):
                    drops.append(
                        {
                            "pair": f"{first}->{second}",
                            "doc": doc,
                            "chunk": chunk,
                            "chars": outcome["chars"],
                            "label_pk": label,
                            "label_name": outcome["name"],
                            "explanation": outcome.get("explanation"),
                        }
                    )
    if args.drops:
        out = pathlib.Path(args.drops)
        out.write_text(
            json.dumps(drops, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"\nfindings the abstention removes: {len(drops)} -> {out}")
    else:
        print(f"\nfindings the abstention removes: {len(drops)}")
    print(
        "\nwindow (UTC):",
        min(line["ended_utc"] for line in lines),
        "->",
        max(line["ended_utc"] for line in lines),
    )


if __name__ == "__main__":
    main()
