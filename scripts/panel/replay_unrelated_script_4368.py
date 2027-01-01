"""Replay script withdrawal on recorded state prose; print aggregates only.

Run isolated when states came from an archive:
    python -I scripts/panel/replay_unrelated_script_4368.py <states-directory>
No model is called and input files are never modified.
"""

import argparse
import json
import sys
from pathlib import Path

# Isolated mode excludes the checkout; add only this trusted script's root.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from argumentation_analysis.reporting.restitution.unrelated_script import (  # noqa: E402
    unrelated_script_sentences,
    withdraw_unrelated_script_sentences,
)

FIELDS = ("act1_framing", "act2_narrative", "act3_conclusion", "narrative_synthesis")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("states", type=Path)
    files = sorted(parser.parse_args().states.glob("state_full_*.json"))
    if not files:
        raise ValueError("No recorded states found")
    before = after = withdrawn = missing = affected = 0
    for path in files:
        state = json.loads(path.read_text(encoding="utf-8"))
        document = state.get("raw_text")
        if not isinstance(document, str) or not document.strip():
            missing += 1
            continue
        state_hits = 0
        for field in FIELDS:
            body = state.get(field, "")
            if not isinstance(body, str):
                raise ValueError(f"Expected text in {field}")
            state_hits += len(unrelated_script_sentences(body, document))
            clean, count = withdraw_unrelated_script_sentences(body, document)
            withdrawn += count
            after += len(unrelated_script_sentences(clean, document))
        before += state_hits
        affected += bool(state_hits)
    print(
        f"states={len(files)} missing_document={missing} affected_states={affected} "
        f"flagged_sentences={before} withdrawn={withdrawn} remaining={after}"
    )
    return 1 if missing or after else 0


if __name__ == "__main__":
    raise SystemExit(main())
