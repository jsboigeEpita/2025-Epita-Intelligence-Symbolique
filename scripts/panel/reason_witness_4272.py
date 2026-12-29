"""Synthetic, pre-labelled support-link witness for #4272; no model calls.

Print prompts with ``--prompts``. Save five independent paired draws as JSON:
[{"full": {"A": {"role": "reason", "targets": ["T"]}, ...},
  "twin": {...}}, ...]. Score them with ``--score path.json``. The oracle is
fixed below before inference; this instrument does not attest how draws were made.
"""

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any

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


def parse_reply(raw: str) -> Any:
    """Accept a single JSON object, optionally wrapped in a JSON code fence."""
    text = raw.strip()
    fenced = re.fullmatch(
        r"```(?:json)?\s*\n(.*?)\n```", text, re.DOTALL | re.IGNORECASE
    )
    return json.loads(fenced.group(1) if fenced else text)


def matches(answer: object, twin: bool) -> bool:
    """The preregistered gate evaluates links, not the names of roles."""
    metrics = link_metrics(answer, twin)
    return (
        metrics is not None
        and metrics["links_missed"] == 0
        and metrics["links_invented"] == 0
    )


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
        "roles_correct": sum(
            answer[key]["role"] == value["role"] for key, value in expected.items()
        ),
        "roles_total": len(expected),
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


def unpack_draws(payload: Any) -> tuple[Any, bool | None]:
    """Extract paired outputs and check recorded provenance, not seed adherence."""
    if not isinstance(payload, dict):
        return payload, None
    entries = payload.get("draws")
    if not isinstance(entries, list):
        return None, False
    pairs: list[dict[str, Any]] = []
    ids: list[str] = []
    models: list[str] = []
    seeds: list[int] = []
    valid = (
        payload.get("completed") is True
        and payload.get("endpoint") == "http://192.168.0.47:5002/v1"
        and isinstance(payload.get("head"), str)
        and bool(payload["head"])
        and isinstance(payload.get("requested_model"), str)
        and bool(payload["requested_model"])
        and payload.get("prompt_sha256")
        == {
            arm: hashlib.sha256(prompt(arm == "twin").encode("utf-8")).hexdigest()
            for arm in ("full", "twin")
        }
        and len(entries) == 5
    )
    for entry in entries:
        if not isinstance(entry, dict):
            valid = False
            pairs.append({"full": None, "twin": None})
            continue
        pair = {"full": entry.get("full"), "twin": entry.get("twin")}
        pairs.append(pair)
        seed = entry.get("seed")
        if not isinstance(seed, int) or isinstance(seed, bool):
            valid = False
        else:
            seeds.append(seed)
        calls = entry.get("calls")
        if not isinstance(calls, dict):
            valid = False
            continue
        for arm in ("full", "twin"):
            call = calls.get(arm)
            if not isinstance(call, dict):
                valid = False
                continue
            response_id = call.get("response_id")
            model = call.get("served_model")
            if not isinstance(response_id, str) or not response_id:
                valid = False
            else:
                ids.append(response_id)
            if not isinstance(model, str) or not model:
                valid = False
            else:
                models.append(model)
            if call.get("finish_reason") != "stop":
                valid = False
                pair[arm] = None
            try:
                if parse_reply(call.get("raw", "")) != entry.get(arm):
                    valid = False
            except (TypeError, ValueError):
                valid = False
    valid = valid and len(seeds) == 5 and len(set(seeds)) == 5
    valid = valid and len(ids) == 10 and len(set(ids)) == 10
    valid = valid and len(models) == 10 and len(set(models)) == 1
    return pairs, bool(valid)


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
    payload = json.loads(args.score.read_text(encoding="utf-8"))
    draws, provenance_recorded = unpack_draws(payload)
    passed, gate = score(draws)
    if provenance_recorded is False:
        gate = False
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
                "provenance_recorded": provenance_recorded,
                "truncated_calls": (
                    sum(
                        isinstance(entry, dict)
                        and isinstance(entry.get("calls"), dict)
                        and isinstance(entry["calls"].get(arm), dict)
                        and entry["calls"][arm].get("finish_reason") == "length"
                        for entry in payload.get("draws", [])
                        for arm in ("full", "twin")
                    )
                    if isinstance(payload, dict)
                    and isinstance(payload.get("draws"), list)
                    else None
                ),
                "provenance_note": "Distinct requested seeds and response IDs do not prove that the server honours seeds.",
                "per_draw": per_draw,
            }
        )
    )
    return 0 if gate else 1


if __name__ == "__main__":
    raise SystemExit(main())
