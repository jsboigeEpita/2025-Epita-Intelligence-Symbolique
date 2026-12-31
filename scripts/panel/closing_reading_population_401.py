#!/usr/bin/env python3
"""Export recorded material for human closing readings, without a model.

This is a reading population, not a classifier or a closure verdict. It keeps
act sentences and all recorded fallacy and counterargument records; no keyword
filter decides which observations matter. The complete acts are also retained,
including headings excluded by the sentence splitter. Source text is included
for grounding. The output is private and must be a new file under results/.

    python -I scripts/panel/closing_reading_population_401.py STATES --out FILE

Use --panel-file to label documents by panel position; otherwise s<N> denotes
sorted state-file order, not panel position. Empty populations are explicit.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts.panel import _common  # noqa: E402
from argumentation_analysis.utils.sentences import act_sentences  # noqa: E402


def population(state: dict[str, Any]) -> dict[str, Any]:
    """Preserve all records and sentence text for a manual reading."""
    acts = {act: act_sentences(str(state.get(act) or "")) for act in _common.ACTS}
    fallacies = state.get("identified_fallacies") or {}
    counters = state.get("counter_arguments") or []
    if not isinstance(fallacies, dict) or not isinstance(counters, list):
        raise ValueError("unexpected recorded finding shape")
    return {
        "source_text": state.get("raw_text") or "",
        "acts": acts,
        "complete_acts": {act: state.get(act) or "" for act in _common.ACTS},
        "fallacies": list(fallacies.values()),
        "counter_arguments": counters,
        "read_first": state.get("read_first") or {},
        "reading_window_status": state.get("reading_window_status") or {},
        "analysis_coverage": state.get("analysis_coverage") or {},
        "dung_frameworks": state.get("dung_frameworks") or {},
        "modal_analysis_results": state.get("modal_analysis_results") or [],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("states", type=Path)
    parser.add_argument("--panel-file", type=Path)
    parser.add_argument(
        "--renders", type=Path, help="directory of recorded judged texts"
    )
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        args.out.resolve().relative_to(_common.RESULTS_ROOT.resolve())
        _common.ensure_gitignored(args.out)
        panel, panel_path = _common.resolve_panel(args.states, args.panel_file)
        docs = _common.docs_in(args.states)
        if not docs:
            raise ValueError("no recorded states: no measure")
        labels = _common.doc_labels(docs, panel)
        data = {
            labels[doc]: population(_common.load_state(args.states, doc))
            for doc in docs
        }
        if args.renders is not None:
            for doc in docs:
                render = (args.renders / f"{doc}.txt").read_text(encoding="utf-8")
                data[labels[doc]]["judged_text"] = render
                data[labels[doc]]["judged_sentences"] = act_sentences(render)
        payload = {
            "purpose": "manual reading population; not a classified count",
            "labels": _common.labels_note(panel_path),
            "documents": data,
        }
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x", encoding="utf-8", newline="\n") as out:
            json.dump(payload, out, ensure_ascii=False, indent=2)
            out.write("\n")
    except (OSError, ValueError, _common.OutputRefused) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    print(f"private reading population: {len(docs)} states; no model calls")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
