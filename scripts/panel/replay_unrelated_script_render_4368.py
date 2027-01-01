"""Check a recorded panel's full judged renders after script withdrawal.

Run isolated when inputs come from archives::

    python -I scripts/panel/replay_unrelated_script_render_4368.py \
        <assembled-cycle> <signature-dir> [<signature-dir> ...]

Only aggregate counts are printed. A recorded-render mismatch makes the replay
inconclusive and returns a nonzero exit; no inputs are modified or models called.
"""

import argparse
import copy
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.panel.act_replay_fidelity import judge_render  # noqa: E402
from argumentation_analysis.reporting.restitution.unrelated_script import (  # noqa: E402
    unrelated_script_sentences,
    withdraw_unrelated_script_sentences,
)

FIELDS = ("act1_framing", "act2_narrative", "act3_conclusion", "narrative_synthesis")


def measure(base: Path, signatures: List[Path]) -> Dict[str, int]:
    paths = sorted((base / "states").glob("state_full_*.json"))
    if not paths:
        raise ValueError("No recorded states found")
    counts = dict(
        states=0, matched_original=0, changed=0, before=0, after=0, withdrawn=0
    )
    for path in paths:
        suffix = path.name.removeprefix("state_full_")
        candidates = [p / ("signature_" + suffix) for p in signatures]
        candidates = [p for p in candidates if p.exists()]
        if len(candidates) != 1:
            raise ValueError("Expected exactly one signature for each state")
        state: Dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        signature = json.loads(candidates[0].read_text(encoding="utf-8"))
        document = state.get("raw_text")
        if not isinstance(document, str) or not document.strip():
            raise ValueError("A source document is missing")
        original = judge_render(state, signature)
        recorded = (base / "judged_text" / suffix.replace(".json", ".txt")).read_text(
            encoding="utf-8"
        )
        counts["states"] += 1
        counts["matched_original"] += original == recorded
        counts["before"] += len(unrelated_script_sentences(original, document))
        replay = copy.deepcopy(state)
        for field in FIELDS:
            value = replay.get(field, "")
            if not isinstance(value, str):
                raise ValueError("Expected text in " + field)
            replay[field], removed = withdraw_unrelated_script_sentences(
                value, document
            )
            counts["withdrawn"] += removed
        rendered = judge_render(replay, signature)
        counts["changed"] += rendered != original
        counts["after"] += len(unrelated_script_sentences(rendered, document))
    return counts


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("cycle", type=Path)
    parser.add_argument("signatures", type=Path, nargs="+")
    args = parser.parse_args()
    counts = measure(args.cycle, args.signatures)
    print(" ".join(f"{key}={value}" for key, value in counts.items()))
    return int(counts["matched_original"] != counts["states"] or counts["after"] != 0)


if __name__ == "__main__":
    raise SystemExit(main())
