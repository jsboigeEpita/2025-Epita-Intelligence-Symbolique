"""Census of the confidences a recorded model reply states, read two ways.

#3776 — the parsed one-shot path read a stated confidence with its own rule
(``fallacy_measured_fields`` on ``main`` ``47a77bc1b``: a number stored as
``float(raw)``, anything else ``None``) and lost the detection when the
number left ``[0, 1]`` or was not finite. It now reads through
``read_confidence``, the one reading the descent already used. This is the
census, re-runnable, of how many recorded replies that moves. It counts and
prints no reply text.

Populations, each reported only when the seat holds it:

- the committed cassettes (``tests/fixtures/llm_cassettes``): every one-shot
  reply whose confidence the plugin reads (the parsed path), and every
  recorded ``confirm_fallacy`` call (the descent). The walk prints its own
  recall: how many model contents it saw, and what it made of those naming
  a reply key;
- the stored panel states (``argumentation_analysis/evaluation/results/``,
  gitignored): every located fallacy entry, by the detection path it is
  tagged with.

"Before" is ``main`` itself: the two modules at ``REFERENCE``, executed.
"After" is the branch's imported functions. No rule is copied here, so a
column cannot drift from the code it reports. A detection ``main`` refused
never reached a state, so no state can count that loss: the committed
replies are the only recorded place where it can show.

Usage, from the checkout root::

    python scripts/diagnostics/census_confidence_readings_3776.py
    python scripts/diagnostics/census_confidence_readings_3776.py --self-check

Exit codes: 0 census taken, 2 the census saw no stated confidence at all (a
broken walk reads exactly like an empty population), 1 the self-check failed
or the reference commit is not readable on this seat (a shallow clone).
"""

from __future__ import annotations

import argparse
import ast
import json
import math
import subprocess
import sys
import tempfile
import types
from pathlib import Path
from typing import Any, Callable, Counter, Dict, Iterator, Optional, Tuple

ROOT = Path(__file__).resolve().parents[2]
CASSETTES = ROOT / "tests/fixtures/llm_cassettes"
STATE_GLOB = "argumentation_analysis/evaluation/results/panel_cycles/*/states/*.json"
MODELS = "argumentation_analysis/plugins/identification_models.py"
EXPLORATION = "argumentation_analysis/plugins/exploration_plugin.py"

#: ``main`` when the PR opened — what the census reads as "before".
REFERENCE = "47a77bc1b"

#: Answers that are a verdict and file nothing: the plugin reads no
#: confidence for them (``_one_shot_single_call``, #3584).
ABSTENTIONS = ("none", "aucun", "aucune", "no fallacy")
NOT_MODEL_ROLES = ("user", "system", "tool")

#: The call or the reply states no confidence at all.
ABSENT = object()

MEASURED = "measured"
UNMEASURED = "unmeasured"
REFUSED = "refused by the bounds"
ERROR = "raised"


def _reference(commit: str, path: str) -> Dict[str, Any]:
    """One module as ``commit`` holds it, executed — the rule itself."""
    shown = subprocess.run(
        ["git", "show", f"{commit}:{path}"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if shown.returncode != 0:
        raise RuntimeError(
            f"{commit[:9]}:{path} is not readable on this seat, so no 'before' "
            "can be read (a shallow clone holds the tip only): "
            f"{shown.stderr.strip()[:120]}"
        )
    name = f"_census_3776_{commit[:9]}_{Path(path).stem}"
    module = types.ModuleType(name)
    sys.modules[name] = module  # pydantic resolves annotations through it
    exec(compile(shown.stdout, f"{commit[:9]}:{path}", "exec"), module.__dict__)
    return module.__dict__


def _tools() -> types.SimpleNamespace:
    """The branch's real reading (imported) and ``main``'s (executed)."""
    sys.path.insert(0, str(ROOT))
    from argumentation_analysis.plugins import exploration_plugin
    from argumentation_analysis.plugins.identification_models import (
        CONFIDENCE_LEVELS,
        confidence_note_reason,
        read_confidence,
    )

    models = _reference(REFERENCE, MODELS)
    return types.SimpleNamespace(
        levels=CONFIDENCE_LEVELS,
        read_confidence=read_confidence,
        note_reason=confidence_note_reason,
        descent=exploration_plugin._confidence_score,
        main_fields=models["fallacy_measured_fields"],
        main_model=models["IdentifiedFallacy"],
        main_descent=_reference(REFERENCE, EXPLORATION)["_confidence_score"],
    )


def shape(raw: object, levels: Dict[str, float]) -> str:
    """What the model stated, by class — whatever either version reads."""
    if raw is ABSENT or raw is None:
        return "absent"
    if isinstance(raw, bool):
        return "boolean"
    if isinstance(raw, (int, float)):
        try:
            value = float(raw)
        except OverflowError:
            return "other"
    elif isinstance(raw, str):
        if raw.strip().lower() in levels:
            return "level name"
        try:
            float(raw.strip().replace(",", "."))
        except ValueError:
            return "other string"
        return "numeric string"
    else:
        return "other"
    if math.isnan(value) or math.isinf(value):
        return "NaN or infinity"
    return "number in [0, 1]" if 0.0 <= value <= 1.0 else "number outside [0, 1]"


def _class(value: object) -> str:
    return MEASURED if value is not None else UNMEASURED


def parsed_before(tools: types.SimpleNamespace, raw: object) -> str:
    """What ``main`` made of a stated confidence on the parsed one-shot path.
    The constructor's bounds decide: a refusal is what lost the detection —
    the plugin's ``except`` swallows it and the reply falls to the name
    fallback, which keeps neither the model's explanation nor its PK."""
    try:
        value, _quote = tools.main_fields({"confidence": raw})
    except OverflowError:  # main's clause let this one past the plugin's except
        return ERROR
    try:
        # the three fields the plugin always passes, with the reply's values
        tools.main_model(
            fallacy_type="x", taxonomy_pk="", explanation="", confidence=value
        )
    except ValueError:  # pydantic's refusal
        return REFUSED
    return _class(value)


def descent_outcome(score: Callable, raw: object) -> Tuple[Any, ...]:
    """``(value, note)`` as a descent answers, ``("raised",)`` otherwise."""
    try:
        return score(raw)
    except OverflowError:
        return ("raised",)


def descent_class(score: Callable, raw: object) -> str:
    outcome = descent_outcome(score, raw)
    return ERROR if outcome[0] == "raised" else _class(outcome[0])


def one_shot_reply(text: str) -> Optional[Dict[str, Any]]:
    """The object the one-shot plugin reads a confidence from: its slice
    (code fences removed, first ``{`` to last ``}``) parses to a dict that
    names a fallacy and does not abstain. None for every other reply."""
    if "```json" in text:
        text = text.split("```json")[1].split("```")[0]
    elif "```" in text:
        text = text.split("```")[1].split("```")[0]
    start, end = text.find("{"), text.rfind("}") + 1
    if start < 0 or end <= start:
        return None
    try:
        parsed = json.loads(text[start:end])
    except ValueError:
        return None
    if not isinstance(parsed, dict):
        return None
    name = str(parsed.get("fallacy_name", "") or "").strip().lower()
    return parsed if name and name not in ABSTENTIONS else None


def confirm_confidence(node: Dict[str, Any]) -> Tuple[bool, object]:
    """``(True, stated)`` for a recorded ``confirm_fallacy`` call, under
    Semantic Kernel's ``<plugin>-<function>`` name or the bare one."""
    function = node.get("function") if isinstance(node.get("function"), dict) else node
    if not isinstance(function, dict):
        return False, None
    name = str(function.get("name") or "")
    if name != "confirm_fallacy" and not name.endswith("-confirm_fallacy"):
        return False, None
    arguments = function.get("arguments")
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except ValueError:
            return False, None
    if not isinstance(arguments, dict):
        return False, None
    return True, arguments.get("confidence", ABSENT)


def _walk(node: Any) -> Iterator[Any]:
    yield node
    if isinstance(node, dict):
        for value in node.values():
            yield from _walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from _walk(value)


def _print_table(counter: Counter, title: str) -> None:
    print(title)
    for key, count in sorted(
        counter.items(), key=lambda item: (-item[1], str(item[0]))
    ):
        parts = key if isinstance(key, tuple) else (key,)
        print(f"  {count:7d}  " + "  ".join(f"{part:<30}" for part in parts).rstrip())
    if not counter:
        print("  (none)")


def census_cassettes(root: Path, tools: types.SimpleNamespace) -> Dict[str, Counter]:
    """``contents`` (the recall: every model content seen), ``calls`` (by
    recorded name), ``replies`` and ``confirms`` (each crossing what was
    stated, ``main``'s reading and the branch's)."""
    contents: Counter = Counter()
    calls: Counter = Counter()
    replies: Counter = Counter()
    confirms: Counter = Counter()
    for path in sorted(root.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            contents["unreadable file"] += 1
            continue
        for node in _walk(data.get("value") if isinstance(data, dict) else None):
            if not isinstance(node, dict):
                continue
            if isinstance(node.get("name"), str) and "arguments" in node:
                calls[node["name"]] += 1
            found, stated = confirm_confidence(node)
            if found:
                # a call without the argument meets the signature's default
                stated = "" if stated is ABSENT else stated
                confirms[
                    (
                        shape(stated, tools.levels),
                        descent_class(tools.main_descent, stated),
                        descent_class(tools.descent, stated),
                    )
                ] += 1
            content = node.get("content")
            if not isinstance(content, str) or node.get("role") in NOT_MODEL_ROLES:
                continue
            contents["model contents seen"] += 1
            if "fallacy_name" not in content:
                contents["carry no reply key"] += 1
                continue
            reply = one_shot_reply(content)
            if reply is None:
                contents["name a reply key, no confidence read"] += 1
                continue
            contents["one-shot reply: confidence read"] += 1
            raw = reply.get("confidence", ABSENT)
            value, _reason = tools.read_confidence(raw)
            replies[
                (
                    shape(raw, tools.levels),
                    parsed_before(tools, raw),
                    _class(value),
                )
            ] += 1
    return {
        "contents": contents,
        "calls": calls,
        "replies": replies,
        "confirms": confirms,
    }


def _quoted_input(note: str) -> Optional[object]:
    """The rejected input a producer's note names, when it names one."""
    for opener in (
        "confidence illisible dans la reponse du modele : ",
        "unreadable confidence ",
    ):
        if note.startswith(opener):
            literal = note[len(opener) :].rstrip(", not measured").strip()
            try:
                return ast.literal_eval(literal)
            except (SyntaxError, ValueError):
                return None
    return None


def _site(entry: Dict[str, Any]) -> str:
    """The detection path(s) a stored entry is tagged with."""
    paths = entry.get("detection_paths")
    if not isinstance(paths, list) or not paths:
        return "no path tag"
    return " + ".join(sorted({str(path) for path in paths}))


def census_states(
    pattern: str, tools: types.SimpleNamespace, root: Path = ROOT
) -> Tuple[Counter, Counter]:
    """``(entries by path, stored value and note class; state files by cycle
    folder)``."""
    entries: Counter = Counter()
    cycles: Counter = Counter()
    for path in sorted(root.glob(pattern)):
        cycles[path.parent.parent.name] += 1
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            entries[("unreadable file", "", "")] += 1
            continue
        fallacies = data.get("identified_fallacies") if isinstance(data, dict) else None
        if isinstance(fallacies, dict):
            listed = list(fallacies.values())
        elif isinstance(fallacies, list):
            listed = fallacies
        else:
            continue
        for entry in listed:
            if not isinstance(entry, dict):
                continue
            site = _site(entry)
            if "confidence" in entry:
                entries[
                    (site, "stored value", shape(entry["confidence"], tools.levels))
                ] += 1
                continue
            note = str(entry.get("confidence_note") or "")
            quoted = _quoted_input(note)
            reads = (
                "reads as a number after"
                if quoted is not None and tools.read_confidence(quoted)[0] is not None
                else "input not recorded"
            )
            entries[
                (site, "no stored value", f"note {tools.note_reason(note)}; {reads}")
            ] += 1
    return entries, cycles


def _self_check(tools: types.SimpleNamespace) -> int:
    """One control per class: both readings are the real code, and the walk
    sees every shape a recorded reply can take."""
    failures = 0

    def expect(got: object, wanted: object, what: str) -> None:
        nonlocal failures
        if got != wanted:
            failures += 1
            print(f"SELF-CHECK FAILED: {what}: got {got!r}, wanted {wanted!r}")

    # (stated, class, main on the parsed path, the branch on it, main on the
    # descent, the branch on it). An absent key is each wire's own nothing:
    # the reply's absent key reads None, the call's default reads "".
    cases = [
        (0.8, "number in [0, 1]", MEASURED, MEASURED, MEASURED, MEASURED),
        (1.5, "number outside [0, 1]", REFUSED, MEASURED, MEASURED, MEASURED),
        (-0.2, "number outside [0, 1]", REFUSED, MEASURED, MEASURED, MEASURED),
        (float("nan"), "NaN or infinity", REFUSED, UNMEASURED, UNMEASURED, UNMEASURED),
        (float("inf"), "NaN or infinity", REFUSED, UNMEASURED, UNMEASURED, UNMEASURED),
        ("0,8", "numeric string", UNMEASURED, MEASURED, MEASURED, MEASURED),
        ("high", "level name", UNMEASURED, MEASURED, MEASURED, MEASURED),
        ("fort", "other string", UNMEASURED, UNMEASURED, UNMEASURED, UNMEASURED),
        (True, "boolean", UNMEASURED, UNMEASURED, UNMEASURED, UNMEASURED),
        (ABSENT, "absent", UNMEASURED, UNMEASURED, UNMEASURED, UNMEASURED),
        (10**400, "other", ERROR, UNMEASURED, ERROR, UNMEASURED),
    ]
    for raw, kind, before, after, call_before, call_after in cases:
        expect(shape(raw, tools.levels), kind, f"the class of {raw!r}")
        expect(parsed_before(tools, raw), before, f"main's parsed reading of {raw!r}")
        value, _reason = tools.read_confidence(None if raw is ABSENT else raw)
        expect(_class(value), after, f"the branch's parsed reading of {raw!r}")
        call_raw = "" if raw is ABSENT else raw
        expect(
            descent_class(tools.main_descent, call_raw),
            call_before,
            f"main's descent reading of {raw!r}",
        )
        expect(
            descent_class(tools.descent, call_raw),
            call_after,
            f"the branch's descent reading of {raw!r}",
        )
        main_pair = descent_outcome(tools.main_descent, call_raw)
        branch_pair = descent_outcome(tools.descent, call_raw)
        if call_before == ERROR:
            # the one input the descent reads differently: an integer no float
            # holds. main lets it raise, the branch notes it and measures None.
            expect(
                branch_pair[1].startswith("unreadable confidence"),
                True,
                f"the note the branch writes for {raw!r}",
            )
        else:
            expect(branch_pair, main_pair, f"the descent keeps its reading of {raw!r}")

    reply = '{"fallacy_name": "x", "confidence": 1.5}'
    for text in (
        reply,
        f"```json\n{reply}\n```",
        f"```\n{reply}\n```",
        f"[{reply}]",  # the slice reads the one object of a single-object array
    ):
        expect(one_shot_reply(text), json.loads(reply), "a reply is read")
    for text in (
        "no braces at all",
        f"[{reply}, {reply}]",  # two objects: the slice is not JSON
        '{"fallacy_name": "none", "confidence": 0.0}',
        '{"fallacy_name": "Aucun", "confidence": 0.0}',
        '{"explanation": "no key"}',
    ):
        expect(one_shot_reply(text), None, "no confidence is read")

    recorded = {
        "id": "c1",
        "name": "Exploration-confirm_fallacy",
        "arguments": '{"confidence": "high"}',
    }
    expect(confirm_confidence(recorded), (True, "high"), "a recorded confirm call")
    expect(
        confirm_confidence(
            {"function": {"name": "confirm_fallacy", "arguments": "{}"}}
        ),
        (True, ABSENT),
        "a confirm call without the argument",
    )
    expect(
        confirm_confidence({"name": "Exploration-explore_branch", "arguments": "{}"})[
            0
        ],
        False,
        "another function is not a confirm",
    )
    expect(
        _quoted_input("confidence illisible dans la reponse du modele : '0,8'"),
        "0,8",
        "a note's quoted input",
    )
    expect(
        tools.note_reason("unreadable confidence 'x !', not measured"),
        "illisible",
        "a class",
    )
    counted = _walk_control(tools)
    for name, wanted in _WALK_CONTROL.items():
        expect(
            dict(counted[name]), wanted, f"the walk over the synthetic cassette: {name}"
        )
    entries, cycles = _state_control(tools)
    expect(dict(entries), _STATE_CONTROL, "the walk over the synthetic state")
    expect(dict(cycles), {"cycle_x": 3}, "the state files by cycle folder")
    print(f"self-check: {failures} failure(s)")
    return 1 if failures else 0


#: What the walk must count in a synthetic state: the dict and the list form
#: of ``identified_fallacies``, a stored value, each note class, the one note
#: that quotes an input the branch now reads, and an unreadable file.
_STATE_CONTROL = {
    ("fallacy_one_shot", "stored value", "number in [0, 1]"): 1,
    ("no path tag", "stored value", "number in [0, 1]"): 1,  # the list form
    (
        "fallacy_descent + fallacy_per_argument",
        "no stored value",
        "note omise; input not recorded",
    ): 1,
    ("no path tag", "no stored value", "note illisible; reads as a number after"): 1,
    (
        "no path tag",
        "no stored value",
        "note raison non fournie; input not recorded",
    ): 1,
    ("unreadable file", "", ""): 1,
}


def _state_control(tools: types.SimpleNamespace) -> Tuple[Counter, Counter]:
    """The walk over a synthetic cycle, in a throwaway folder."""
    measured = {"type": "a", "confidence": 0.8, "detection_paths": ["fallacy_one_shot"]}
    files = {
        "a.json": {
            "identified_fallacies": {
                "f1": measured,
                "f2": {
                    "type": "b",
                    "confidence_note": "confidence absente de la reponse du modele",
                    "detection_paths": ["fallacy_per_argument", "fallacy_descent"],
                },
                "f3": {
                    "type": "c",
                    "confidence_note": "unreadable confidence '0,8', not measured",
                    "detection_paths": [],
                },
                "f4": {"type": "d"},
            }
        },
        "b.json": {"identified_fallacies": [dict(measured, detection_paths=None)]},
    }
    with tempfile.TemporaryDirectory() as scratch:
        folder = Path(scratch) / "cycle_x" / "states"
        folder.mkdir(parents=True)
        for name, state in files.items():
            (folder / name).write_text(json.dumps(state), "utf-8")
        (folder / "c.json").write_text("not json", "utf-8")
        return census_states("*/states/*.json", tools, Path(scratch))


#: What the walk must count in the synthetic cassette — every population once,
#: and nothing for what is not a model reply or not a confirm call.
_WALK_CONTROL = {
    "contents": {
        "model contents seen": 2,
        "one-shot reply: confidence read": 1,
        "name a reply key, no confidence read": 1,
    },
    "calls": {"Exploration-confirm_fallacy": 1},
    "replies": {("number outside [0, 1]", REFUSED, MEASURED): 1},
    "confirms": {("level name", MEASURED, MEASURED): 1},
}


def _walk_control(tools: types.SimpleNamespace) -> Dict[str, Counter]:
    """The walk over a synthetic cassette, in a throwaway folder: a chat
    completion holding a fenced one-shot reply (and the same text under a
    user role, which no count may include), a kernel message holding an
    array answer and a recorded confirm call, and a manifest without
    ``value``."""
    reply = {"fallacy_name": "x", "confidence": 1.5}
    completion = {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": f"```json\n{json.dumps(reply)}\n```",
                    "function_call": None,
                    "tool_calls": None,
                }
            }
        ],
        "echo": {"role": "user", "content": json.dumps(reply)},
    }
    kernel_message = {
        "role": "assistant",
        "content": json.dumps([reply, reply]),
        "function_calls": [
            {
                "id": "c1",
                "name": "Exploration-confirm_fallacy",
                "arguments": '{"confidence": "high"}',
            }
        ],
        "metadata": {},
    }
    with tempfile.TemporaryDirectory() as folder:
        for index, value in enumerate((completion, kernel_message)):
            cassette = {"key": f"k{index}", "value": value}
            (Path(folder) / f"{index}.json").write_text(json.dumps(cassette), "utf-8")
        (Path(folder) / "manifest.json").write_text('{"schema": 1}', "utf-8")
        return census_cassettes(Path(folder), tools)


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--self-check", action="store_true")
    args = parser.parse_args(argv)

    try:
        tools = _tools()
    except RuntimeError as error:
        print(f"NO REFERENCE: {error}")
        return 1
    if args.self_check:
        return _self_check(tools)

    total = 0
    if CASSETTES.is_dir():
        census = census_cassettes(CASSETTES, tools)
        print(f"cassettes: {len(list(CASSETTES.glob('*.json')))} file(s)")
        _print_table(census["contents"], "model contents: what the walk made of them")
        print(f"recorded tool calls: {sum(census['calls'].values())}")
        for name, count in sorted(
            census["calls"].items(), key=lambda item: (-item[1], item[0])
        ):
            print(f"  {count:7d}  {name}")
        _print_table(
            census["replies"],
            "one-shot replies (parsed path): stated, main, branch",
        )
        moved = sum(
            count
            for (_, before, after), count in census["replies"].items()
            if before != after
        )
        print(
            f"one-shot replies whose reading moves: {moved} of {sum(census['replies'].values())}"
        )
        _print_table(
            census["confirms"], "confirm_fallacy calls (descent): stated, main, branch"
        )
        moved = sum(
            count
            for (_, before, after), count in census["confirms"].items()
            if before != after
        )
        print(
            f"confirm calls whose reading moves: {moved} of {sum(census['confirms'].values())}"
        )
        total += sum(census["replies"].values()) + sum(census["confirms"].values())
    else:
        print(f"cassettes: absent on this seat ({CASSETTES})")

    state_files = sorted(ROOT.glob(STATE_GLOB))
    if state_files:
        entries, cycles = census_states(STATE_GLOB, tools)
        print(
            f"stored states: {len(state_files)} file(s) in {len(cycles)} cycle folder(s)"
        )
        _print_table(entries, "located fallacy entries: path, stored, class or note")
        moved = sum(
            count
            for (_, _, how), count in entries.items()
            if how.endswith("reads as a number after")
        )
        print(f"stored entries that read differently after: {moved}")
        total += sum(entries.values())
    else:
        print("stored states: absent on this seat")

    if total == 0:
        print("NO STATED CONFIDENCE SEEN: the walk read nothing, which is not a census")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
