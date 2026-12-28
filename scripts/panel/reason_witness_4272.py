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
    "N": "The library currently closes at noon on Saturdays.",
    "A": "Several staff members have volunteered to work on Saturday afternoons.",
    "L": "Admittedly, opening longer would increase electricity costs.",
    "I": "For example, an extended schedule could run from two to five.",
    "C": "In a town survey, 800 of 1,000 respondents requested afternoon access.",
    "B": "This indicates that many residents want the library open on Saturday afternoons.",
    "T": "For these reasons, the library should open on Saturday afternoons.",
    "R": "In other words, the library should remain open later on Saturdays.",
    "X": "Residents should write to their councillors about the proposal.",
}

QUESTION = (
    "For each statement, which other statements use it directly as a reason? "
    "A target loses one stated reason if the source is false; it need not become "
    "false itself. Do not infer indirect links. Classify each source as claim, "
    "reason, background, limitation, illustration, restatement, or call_to_action. Return only a JSON "
    "object keyed by every statement ID, each value having role and targets "
    "(an array of IDs; empty when none)."
)

# The intended direct links are fixed before inference. The natural wording
# can admit alternative readings, which the subsequent review must examine;
# omitting A is the only change in the twin.
ORACLE = {
    "N": {"role": "background", "targets": []},
    "T": {"role": "claim", "targets": []},
    "A": {"role": "reason", "targets": ["T"]},
    "B": {"role": "reason", "targets": ["T"]},
    "C": {"role": "reason", "targets": ["B"]},
    "L": {"role": "limitation", "targets": []},
    "I": {"role": "illustration", "targets": []},
    "R": {"role": "restatement", "targets": []},
    "X": {"role": "call_to_action", "targets": []},
}


def prompt(twin: bool) -> str:
    lines = []
    for key, text in STATEMENTS.items():
        if twin and key == "A":
            continue
        lines.append(f"{key}: {text}")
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


def link_metrics(answer: object, twin: bool) -> dict[str, int] | None:
    """Count links and non-reasons separately; malformed replies are unmeasurable."""
    expected = {
        key: value for key, value in ORACLE.items() if not (twin and key == "A")
    }
    if not isinstance(answer, dict) or set(answer) != set(expected):
        return None
    found: set[tuple[str, str]] = set()
    for key, actual in answer.items():
        if not isinstance(actual, dict) or set(actual) != {"role", "targets"}:
            return None
        targets = actual["targets"]
        if not isinstance(actual["role"], str) or not isinstance(targets, list):
            return None
        if not all(isinstance(target, str) for target in targets):
            return None
        if len(targets) != len(set(targets)):
            return None
        found.update((key, target) for target in targets)
    wanted = {
        (key, target) for key, value in expected.items() for target in value["targets"]
    }
    non_reasons = [
        key
        for key, value in expected.items()
        if value["role"] not in {"reason", "claim"}
    ]
    return {
        "links_found": len(found & wanted),
        "links_expected": len(wanted),
        "links_invented": len(found - wanted),
        "links_missed": len(wanted - found),
        "non_reasons_correct": sum(
            answer[key]["role"] == expected[key]["role"] and not answer[key]["targets"]
            for key in non_reasons
        ),
        "non_reasons_total": len(non_reasons),
        "non_reason_links_invented": sum(
            source in non_reasons for source, _ in found - wanted
        ),
    }


def score(draws: object) -> tuple[int, bool]:
    if not isinstance(draws, list):
        return 0, False
    passed = sum(
        isinstance(draw, dict)
        and set(draw) == {"full", "twin"}
        and matches(draw["full"], False)
        and matches(draw["twin"], True)
        for draw in draws
    )
    return passed, len(draws) == 5 and passed == 5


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
    per_draw: list[dict[str, dict[str, int] | None]] = []
    if isinstance(draws, list):
        for draw in draws:
            if not isinstance(draw, dict) or set(draw) != {"full", "twin"}:
                per_draw.append({"full": None, "twin": None})
            else:
                per_draw.append(
                    {
                        "full": link_metrics(draw["full"], False),
                        "twin": link_metrics(draw["twin"], True),
                    }
                )
    print(
        json.dumps(
            {
                "draw_count": len(draws) if isinstance(draws, list) else None,
                "paired_draws_passed": passed,
                "gate_passed": gate,
                "per_draw": per_draw,
            }
        )
    )
    return 0 if gate else 1


if __name__ == "__main__":
    raise SystemExit(main())
