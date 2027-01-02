#!/usr/bin/env python3
"""Compare annexes to the pre-#4460 renderer; print aggregate counts only.

Run from the checkout root with isolated Python and a directory of saved state
JSON files: python -I scripts/panel/measure_annex_4460.py <states-directory>.
The state directory may contain sensitive text; no state content is printed.
The baseline commit must be present in the local Git object database.
"""

import collections
import json
import os
import pathlib
import re
import subprocess
import sys
import types
from types import SimpleNamespace

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from argumentation_analysis.reporting.restitution import (
    appendix as current,
)  # noqa: E402
from argumentation_analysis.reporting.restitution import (
    native_dung as native,
)  # noqa: E402
from argumentation_analysis.reporting.restitution.act1_vote_setting import (  # noqa: E402
    ACT1_VOTE_APPENDIX_ENV,
)
from argumentation_analysis.reporting.restitution.state_adapter import (  # noqa: E402
    state_to_appendix_mapping,
)
from argumentation_analysis.utils import taxonomy_loader  # noqa: E402

BASELINE = "0ec0abd7a"
PACKAGE = "argumentation_analysis.reporting.restitution."


def baseline_module(name):
    path = f"argumentation_analysis/reporting/restitution/{name}.py"
    source = subprocess.check_output(
        ["git", "-C", str(ROOT), "show", f"{BASELINE}:{path}"]
    ).decode("utf-8")
    module = types.ModuleType(PACKAGE + "_baseline_" + name)
    module.__package__ = PACKAGE[:-1]
    exec(compile(source, path, "exec"), module.__dict__)
    return module


def compare(states_dir):
    old_native = baseline_module("native_dung")
    old = baseline_module("appendix")
    totals = collections.Counter()
    paths = sorted(pathlib.Path(states_dir).glob("*.json"))
    if not paths:
        raise ValueError("No state JSON files found")
    os.environ[ACT1_VOTE_APPENDIX_ENV] = "on"
    head = subprocess.check_output(
        ["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True
    ).strip()
    dirty = bool(
        subprocess.check_output(
            ["git", "-C", str(ROOT), "status", "--porcelain"], text=True
        ).strip()
    )
    print(
        json.dumps(
            {
                "baseline": BASELINE,
                "head": head,
                "dirty": dirty,
                "state_order": "sorted filenames, not panel order",
                "model_calls": 0,
            }
        )
    )
    for path in paths:
        state = state_to_appendix_mapping(json.loads(path.read_text(encoding="utf-8")))
        sys.modules[PACKAGE + "native_dung"] = old_native
        try:
            before = old.render_appendix(state)
        finally:
            sys.modules[PACKAGE + "native_dung"] = native
        after = current.render_appendix(state)
        view = SimpleNamespace(**state)
        totals["states"] += 1
        totals["writer_arbitration_differences"] += sum(
            old_native.arbitration_note(view, decided_only=mode)
            != native.arbitration_note(view, decided_only=mode)
            for mode in (False, True)
        )
        # Stub definitions identically so pair/outcome associations can be
        # compared without parsing arbitrary parenthesized definitions.
        original_definition = taxonomy_loader.taxonomy_definition
        original_choices = taxonomy_loader.taxonomy_definition_choices
        taxonomy_loader.taxonomy_definition = lambda *args: ""
        taxonomy_loader.taxonomy_definition_choices = lambda *args: []
        try:
            old_note = old_native.arbitration_note(view, appendix=True)
            new_note = native.arbitration_note(view, appendix=True)
        finally:
            taxonomy_loader.taxonomy_definition = original_definition
            taxonomy_loader.taxonomy_definition_choices = original_choices
        headings = [
            line[4:].split(" : lectures : ", 1)[0]
            for line in new_note.splitlines()
            if line.startswith("  • ") and " : lectures : " in line
        ]
        old_pairs = collections.Counter()
        for line in old_note.splitlines():
            if "se contestent sur la même unité" not in line:
                continue
            for heading in headings:
                lead = "  • " + heading + " : "
                if line.startswith(lead):
                    detail = line[len(lead) :].replace(" (définition indisponible)", "")
                    old_pairs[(heading, detail)] += 1
                    break
            else:
                totals["unmatched_old_pair_lines"] += 1
        new_pairs = collections.Counter()
        heading = None
        for line in new_note.splitlines():
            if line.startswith("  • ") and " : lectures : " in line:
                heading = line[4:].split(" : lectures : ", 1)[0]
            elif line.startswith("    - ") and heading is not None:
                new_pairs[(heading, line[6:])] += 1
        totals["pair_association_differences"] += sum((old_pairs - new_pairs).values())
        totals["pair_association_differences"] += sum((new_pairs - old_pairs).values())
        totals["old_pairs"] += sum(old_pairs.values())
        totals["new_pairs"] += sum(new_pairs.values())
        totals["new_passage_headings"] += len(headings)
        totals["old_characters"] += len(before)
        totals["new_characters"] += len(after)
        totals["old_dung_sections"] += len(
            re.findall(r"^#### Annexe Dung\[", before, re.M)
        )
        totals["new_dung_sections"] += len(
            re.findall(r"^#### Annexe Dung\[", after, re.M)
        )
        old_refs = set(re.findall(r"Annexe Dung\[[^\]\n]+\]", before))
        new_refs = set(re.findall(r"Annexe Dung\[[^\]\n]+\]", after))
        totals["missing_dung_refs"] += len(old_refs - new_refs)
        print(
            json.dumps(
                {
                    "state_index": totals["states"],
                    "old_characters": len(before),
                    "new_characters": len(after),
                }
            )
        )
    print(json.dumps({"baseline": BASELINE, "aggregate": dict(totals)}, sort_keys=True))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(
            "usage: python -I scripts/panel/measure_annex_4460.py <states-directory>"
        )
    compare(sys.argv[1])
