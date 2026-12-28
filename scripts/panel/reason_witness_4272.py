"""Synthetic, pre-labelled support-link witness for #4272; no model calls.

Print prompts with ``--prompts``. Save five independent paired draws as JSON:
[{"full": {"A": {"role": "reason", "targets": ["T"]}, ...},
  "twin": {...}}, ...]. Score them with ``--score path.json``. The oracle is
fixed below before inference; this instrument does not attest how draws were made.
"""

import argparse
import json
from pathlib import Path

STATEMENTS = {
    "N": "Last Monday the town council met in the old library.",
    "T": "The council should extend the library's Saturday opening hours.",
    "A": "The library already has enough staff available to cover those hours.",
    "B": "Many residents want to use the library on Saturday afternoons.",
    "C": "In a survey, 80 percent of residents requested Saturday afternoon access.",
    "L": "However, the extension would increase electricity costs.",
    "X": "Residents should write to their councillors about the proposal.",
}

QUESTION = (
    "For each statement, which other statements use it directly as a reason? "
    "A target loses one stated reason if the source is false; it need not become "
    "false itself. Do not infer indirect links. Classify each source as claim, "
    "reason, background, limitation, or call_to_action. Return only a JSON "
    "object keyed by every statement ID, each value having role and targets "
    "(an array of IDs; empty when none)."
)

# Explicit connectives make the author's intended links distinguishable from
# plausible but unstated associations. A's omission is the only twin change.
CONNECTIVES = {
    "A": "This is one reason for T.",
    "B": "This is a reason for T.",
    "C": "This survey is a reason for B.",
}

ORACLE = {
    "N": {"role": "background", "targets": []},
    "T": {"role": "claim", "targets": []},
    "A": {"role": "reason", "targets": ["T"]},
    "B": {"role": "reason", "targets": ["T"]},
    "C": {"role": "reason", "targets": ["B"]},
    "L": {"role": "limitation", "targets": []},
    "X": {"role": "call_to_action", "targets": []},
}


def prompt(twin: bool) -> str:
    lines = []
    for key, text in STATEMENTS.items():
        if twin and key == "A":
            continue
        suffix = " " + CONNECTIVES[key] if key in CONNECTIVES else ""
        lines.append(f"{key}: {text}{suffix}")
    return "\n".join(lines) + "\n\n" + QUESTION


def matches(answer: object, twin: bool) -> bool:
    expected = {
        key: value for key, value in ORACLE.items() if not (twin and key == "A")
    }
    if not isinstance(answer, dict) or set(answer) != set(expected):
        return False
    for key, value in expected.items():
        actual = answer[key]
        if not isinstance(actual, dict) or set(actual) != {"role", "targets"}:
            return False
        targets = actual["targets"]
        if not isinstance(targets, list) or not all(
            isinstance(t, str) for t in targets
        ):
            return False
        if len(targets) != len(set(targets)):
            return False
        if actual["role"] != value["role"] or set(targets) != set(value["targets"]):
            return False
    return True


def score(draws: object) -> tuple[int, bool]:
    if not isinstance(draws, list) or len(draws) != 5:
        return 0, False
    passed = sum(
        isinstance(draw, dict)
        and set(draw) == {"full", "twin"}
        and matches(draw["full"], False)
        and matches(draw["twin"], True)
        for draw in draws
    )
    return passed, passed == 5


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--prompts", action="store_true")
    group.add_argument("--score", type=Path)
    args = parser.parse_args()
    if args.prompts:
        print(
            json.dumps(
                {"full": prompt(False), "twin": prompt(True)},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    draws = json.loads(args.score.read_text(encoding="utf-8"))
    passed, gate = score(draws)
    print(json.dumps({"paired_draws_passed": passed, "gate_passed": gate}))
    return 0 if gate else 1


if __name__ == "__main__":
    raise SystemExit(main())
