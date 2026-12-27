"""Write the panel's two map forms from recorded states and readings (#4222).

For each document of a judged cycle this reads

- ``<cycle>/judged_text/<doc>.txt``, the report the judges read,
- ``<cycle>/states/state_full_<doc>.json``, the recorded state,
- ``<readings>/<doc>.json``, the recorded reading of the document,

and writes ``<cycle>_<form>/judged_text/<doc>.txt``, a sibling of the cycle.
The map is spliced into the recorded report: nothing is rendered again and no
model is called. The engine writes the long form itself; ``short`` exists here
only. To let a judge pass read the texts, write their manifest with
``scripts/dataset/freeze_judged_text.py``.

    python scripts/panel/map_replay_4222.py <cycle> --readings <dir>
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from argumentation_analysis.reporting.restitution.reference_map import (  # noqa: E402
    render_forms,
)
from scripts.panel import _common as c  # noqa: E402

FORMS = ("long", "short")


def write_map_forms(cycle: Path, readings: Path) -> Tuple[List[str], Dict[str, str]]:
    """Write both forms of every document; return the written and skipped ids."""
    cycle = Path(cycle).resolve()
    reports = sorted((cycle / "judged_text").glob("*.txt"))
    if not reports:
        raise ValueError("the cycle holds no judged text")
    outputs = {
        form: cycle.parent / f"{cycle.name}_{form}" / "judged_text" for form in FORMS
    }
    for out in outputs.values():
        c.ensure_gitignored(out)
        if out.exists():
            raise FileExistsError(f"{out} already exists")
    written: List[str] = []
    skipped: Dict[str, str] = {}
    for report in reports:
        doc = report.stem
        state = c.state_path(cycle / "states", doc)
        reading = Path(readings) / f"{doc}.json"
        if not state.is_file() or not reading.is_file():
            skipped[doc] = "no state" if not state.is_file() else "no reading"
            continue
        try:
            forms = render_forms(
                report.read_text(encoding="utf-8"),
                c.load_state(cycle / "states", doc),
                json.loads(reading.read_text(encoding="utf-8")),
            )
        except ValueError as exc:
            skipped[doc] = str(exc)
            continue
        for form, out in outputs.items():
            out.mkdir(parents=True, exist_ok=True)
            with (out / f"{doc}.txt").open("x", encoding="utf-8", newline="\n") as fh:
                fh.write(forms[form])
        written.append(doc)
    return written, skipped


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cycle", type=Path, help="a judged cycle directory")
    parser.add_argument("--readings", type=Path, required=True)
    args = parser.parse_args(argv)
    written, skipped = write_map_forms(args.cycle, args.readings)
    total = len(written) + len(skipped)
    print(f"written: {len(written)} of {total} documents, {len(FORMS)} forms each")
    for doc, reason in skipped.items():
        print(f"skipped {doc}: {reason}")
    return 0 if written else 1


if __name__ == "__main__":
    raise SystemExit(main())
