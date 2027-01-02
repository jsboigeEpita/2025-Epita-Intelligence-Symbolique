#!/usr/bin/env python3
"""Replay the judged page and its fallacy inventory without model calls.

    python -I scripts/panel/measure_fallacy_annex_4441.py <states-directory>

Only counts and sizes are printed; the supplied states may contain sensitive
text. The baseline revision must exist in the local Git object database.
"""

import copy
import json
import pathlib
import re
import subprocess
import sys
import types

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from scripts.dataset import render_campaign_reading_folder as current  # noqa: E402
from argumentation_analysis.reporting.restitution.fallacy_annex import (  # noqa: E402
    _reader_text,
)
from argumentation_analysis.reporting.restitution.reference_map import (  # noqa: E402
    REASON_CAP,
    head_sentences,
    reader_fallacy_reason,
)

BASELINE = "69097f9b1"
MAP_MODULE = "argumentation_analysis.reporting.restitution.reference_map"


def historical_module(name, path):
    source = subprocess.check_output(
        ["git", "-C", str(ROOT), "show", f"{BASELINE}:{path}"]
    ).decode("utf-8")
    module = types.ModuleType(name)
    module.__file__ = str(ROOT / path)
    module.__package__ = name.rpartition(".")[0]
    exec(compile(source, path, "exec"), module.__dict__)
    return module


def marker_coverage(state):
    """Use unique names to check every record's own rendered entry, including duplicates."""
    probe = copy.deepcopy(state)
    findings = probe.get("identified_fallacies") or {}
    records = list(findings.values())
    for item in (probe.get("coverage_review") or {}).get("items") or []:
        found = ((item.get("routed") or {}).get("finding") or {}).get("fallacies") or []
        for finding in found:
            if isinstance(finding, dict) and finding.get("fallacy_type"):
                records.append(finding)
    for index, finding in enumerate(records):
        key = "fallacy_type" if "fallacy_type" in finding else "type"
        finding[key] = f"FINDINGMARKER{index:04d}"
    notes = {}
    blocks = []
    for heading, key in (
        ("Acte I — cadrage", "act1_framing"),
        ("Acte II — récit", "act2_narrative"),
        ("Acte III — conclusion", "act3_conclusion"),
        ("Synthèse narrative", "narrative_synthesis"),
    ):
        value = probe.get(key)
        blocks += [f"### {heading}", ""]
        blocks.append(
            current.anchors_to_notes(value, notes)
            if isinstance(value, str) and value
            else f"*(absent de l'état — {heading.lower()} non produit pour ce document)*"
        )
        blocks.append("")
    acts = "\n".join(blocks)
    card, annex = current.argument_map_and_fallacy_annex(probe, acts)
    entries = reasons = 0
    for index, finding in enumerate(records):
        marker = f"FINDINGMARKER{index:04d}"
        lines = [line for line in annex.splitlines() if f"**{marker}**" in line]
        if len(lines) != 1:
            continue
        entries += 1
        reason = head_sentences(
            reader_fallacy_reason(
                finding.get("justification") or finding.get("explanation")
            ),
            REASON_CAP,
        )
        if not reason:
            continue
        if "raison présentée dans la carte" in lines[0]:
            map_lines = [line for line in card.splitlines() if f"— {marker} (" in line]
            reasons += len(map_lines) == 1 and reason in map_lines[0]
        else:
            reasons += _reader_text(reason) in lines[0]
    return len(records), entries, reasons


def internal_id_count(text):
    """Count the internal identifier forms forbidden on the measured surfaces."""
    return len(re.findall(r"\b(?:arg|reading|warned)_\w+\b", text, re.I))


def rendered_page_and_map(state):
    """Capture the exact card produced for the judged page, without changing its budget."""
    cards = []
    original = current.argument_map_and_fallacy_annex

    def capture(*args, **kwargs):
        card, annex = original(*args, **kwargs)
        cards.append(card)
        return card, annex

    try:
        current.argument_map_and_fallacy_annex = capture
        page = current.pipeline_full_text(state, None, "", {})
    finally:
        current.argument_map_and_fallacy_annex = original
    return page, "\n".join(cards)


def main(directory):
    paths = sorted(pathlib.Path(directory).glob("*.json"))
    if not paths:
        print("no states loaded", file=sys.stderr)
        return 2
    old_map = historical_module(
        MAP_MODULE, "argumentation_analysis/reporting/restitution/reference_map.py"
    )
    old_reader = historical_module(
        "scripts.dataset._baseline_reader_4441",
        "scripts/dataset/render_campaign_reading_folder.py",
    )
    print(
        f"baseline {BASELINE}; states {len(paths)}; no model calls; labels sorted file order"
    )
    totals = [0, 0, 0, 0, 0, 0, 0, 0]
    for number, path in enumerate(paths):
        state = json.loads(path.read_text(encoding="utf-8"))
        state = state.get("state") or state
        saved = sys.modules.get(MAP_MODULE)
        try:
            sys.modules[MAP_MODULE] = old_map
            before = old_reader.pipeline_full_text(state, None, "", {})
        finally:
            if saved is not None:
                sys.modules[MAP_MODULE] = saved
            else:
                del sys.modules[MAP_MODULE]
        after, card = rendered_page_and_map(state)
        expected, seen, reasons = marker_coverage(state)
        fold = after.partition(
            "<summary>Sophismes relevés, passage par passage</summary>"
        )[2].partition("</details>")[0]
        ids = internal_id_count(fold)
        negative = fold.count(
            "Une autre lecture de ce passage n'a retenu aucun procédé."
        )
        map_ids = internal_id_count(card)
        row = [len(before), len(after), expected, seen, reasons, ids, negative, map_ids]
        totals = [a + b for a, b in zip(totals, row)]
        print(
            f"s{number} before={row[0]} after={row[1]} records={expected} unique_entries={seen} "
            f"reasons_or_refs={reasons} internal_ids={ids} zero_outcomes={negative} map_ids={map_ids}"
        )
    print(
        f"total before={totals[0]} after={totals[1]} records={totals[2]} unique_entries={totals[3]} "
        f"reasons_or_refs={totals[4]} internal_ids={totals[5]} zero_outcomes={totals[6]} map_ids={totals[7]}"
    )
    return (
        0 if totals[2] == totals[3] == totals[4] and totals[5] == totals[7] == 0 else 3
    )


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: measure_fallacy_annex_4441.py <states-directory>")
    raise SystemExit(main(sys.argv[1]))
