"""Free replay of the central claims stated by the speaker's flagged passages.

    python scripts/panel/carrying_fallacies_replay.py <cycle>/states \
        [--panel-file <panel.txt>]

No model call, no network, no JVM. ``read_carrying_fallacies`` runs on every
recorded state; both act prompts are assembled once unarmed and once armed so
the last two columns are the size, in characters, that #4079's setting adds.

A document is labelled ``d<N>`` by its position in the panel file
(``--panel-file``, else the one the cycle recorded) or ``s<N>`` in sorted state
file order without one. Exit ``2`` when nothing was loaded or the panel file
cannot be read. Counts and labels only: never a document passage.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.panel import _common as c  # noqa: E402

EXIT_OK = 0
EXIT_NO_STATE = 2


def _acts() -> Any:
    from argumentation_analysis.reporting.restitution import act2_narrative_plugin as a2
    from argumentation_analysis.reporting.restitution import (
        act3_conclusion_plugin as a3,
    )

    return a2, a3


def _prompts(state: Dict[str, Any], arm: str) -> Dict[str, int]:
    """The two prompt lengths under one arm, read from the production builders."""
    a2, a3 = _acts()
    ns = SimpleNamespace(**state)
    ns.carrying_fallacies_armed = arm
    return {
        "act2": len(a2.build_act2_prompt(a2.build_act2_evidence(ns))),
        "act3": len(a3.build_act3_prompt(a3.build_act3_evidence(ns))),
    }


def document_line(label: str, state: Dict[str, Any]) -> Dict[str, Any]:
    """One document's counts and the armed prompts' growth; no document text."""
    from argumentation_analysis.reporting.restitution.carrying_fallacies import (
        read_carrying_fallacies,
    )

    reading = read_carrying_fallacies(SimpleNamespace(**state))
    roles = {
        role: sum(
            1
            for unit in reading.flagged_units
            if any(claim.role == role for claim in unit.claims)
        )
        for role in ("thesis", "mechanism", "pillar")
    }
    off = _prompts(state, "off")
    on = _prompts(state, "on")
    return {
        "label": label,
        "status": reading.status,
        "absence": reading.reading_absence,
        "flagged": len(reading.flagged_units),
        "stating": reading.units_stating_claims,
        "roles": roles,
        "unlocated": len(reading.unlocated_claims),
        "added": {act: on[act] - off[act] for act in off},
    }


def render(lines: List[Dict[str, Any]]) -> None:
    """The table: per document, then the panel's totals."""
    print(
        "doc | status | flagged units | stating a claim | thesis | mechanism "
        "| pillar | unlocated claims | act II +chars | act III +chars"
    )
    for line in lines:
        status = line["status"]
        if line["absence"] is not None:
            status += f":{line['absence']}"
        roles = line["roles"]
        print(
            f"{line['label']} | {status} | {line['flagged']} | {line['stating']} | "
            f"{roles['thesis']} | {roles['mechanism']} | {roles['pillar']} | "
            f"{line['unlocated']} | {line['added']['act2']} | {line['added']['act3']}"
        )
    print(
        "TOTAL | "
        f"flagged={sum(line['flagged'] for line in lines)} | "
        f"stating={sum(line['stating'] for line in lines)} | "
        f"unlocated={sum(line['unlocated'] for line in lines)} | "
        f"act II +chars={sum(line['added']['act2'] for line in lines)} | "
        f"act III +chars={sum(line['added']['act3'] for line in lines)}"
    )


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n\n", 1)[0],
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("states_dir", type=Path)
    parser.add_argument(
        "--panel-file",
        type=Path,
        default=None,
        help="the panel's ids, one per line: a label is then the panel position (d<N>)",
    )
    args = parser.parse_args(argv)
    invoked = list(sys.argv[1:] if argv is None else argv)

    try:
        panel, panel_path = c.resolve_panel(args.states_dir, args.panel_file)
    except ValueError as exc:
        print(f"panel file refused: {exc}")
        return EXIT_NO_STATE
    docs = panel or c.docs_in(args.states_dir)
    labels = c.doc_labels(docs, panel)
    lines: List[Dict[str, Any]] = []
    for doc in docs:
        if not c.state_path(args.states_dir, doc).exists():
            print(f"{labels[doc]}: no recorded state — skipped")
            continue
        state = c.load_state(args.states_dir, doc)
        lines.append(document_line(labels[doc], state))

    print(
        c.render_provenance(
            Path(__file__),
            invoked,
            directories=[args.states_dir],
            loaded=len(lines),
        )
    )
    print(c.labels_note(panel_path))
    if not lines:
        print("no state loaded: a zero is not a measure")
        return EXIT_NO_STATE
    render(lines)
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
