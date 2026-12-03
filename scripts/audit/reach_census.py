"""Offline, aggregate-only census of student contributions (#3549).

The Act III prompt column is measured for every project that has a projector
in the pipeline's own Act III evidence (seven). A project without one says so
rather than printing a zero the instrument could never turn non-zero.
"""

from __future__ import annotations

import argparse
import datetime
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Union

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (  # noqa: E402
    build_act3_evidence,
    build_act3_prompt,
)


def _finding_rendered(capability: str) -> Callable[[Any, str], bool]:
    """A structured finding of this capability whose statement the prompt carries."""

    def _holds(evidence: Any, prompt: str) -> bool:
        return any(
            finding.capability == capability
            and bool(finding.statement)
            and finding.statement in prompt
            for finding in evidence.structured_findings
        )

    return _holds


def _weak_point_rendered(source: str) -> Callable[[Any, str], bool]:
    """A weakness of this source whose label the prompt carries. The source
    keeps the axes apart: a Dung rejection is not a fallacy detection."""

    def _holds(evidence: Any, prompt: str) -> bool:
        return any(
            wp.source == source and bool(wp.label) and wp.label in prompt
            for wp in evidence.weak_points
        )

    return _holds


def _debate_rendered(evidence: Any, prompt: str) -> bool:
    return any(
        ex.point
        and ex.rebuttal
        and f"position « {ex.point} » / réplique « {ex.rebuttal} »" in prompt
        for ex in evidence.debate_exchanges
    )


def _governance_rendered(evidence: Any, prompt: str) -> bool:
    verdict = evidence.governance_verdict
    return (
        verdict is not None
        and bool(verdict.method)
        and f"« {verdict.method} »" in prompt
    )


def _counter_rendered(evidence: Any, prompt: str) -> bool:
    return any(
        cs.snippet and cs.snippet in prompt for cs in evidence.counter_strategies
    )


def _quality_rendered(evidence: Any, prompt: str) -> bool:
    return any(
        s.virtue and f"{s.virtue} : score" in prompt for s in evidence.quality_strengths
    )


# One proof for every project: a string the project's OWN state field fed into
# the Act III evidence is rendered in the Act III prompt. Each predicate is
# checked against the pipeline's real render, never a typed prompt.
PROJECTORS: dict[str, Callable[[Any, str], bool]] = {
    "1.4.1-JTMS": _finding_rendered("belief_maintenance"),
    "1_2_7_argumentation_dialogique": _debate_rendered,
    "2.1.6_multiagent_governance_prototype": _governance_rendered,
    "2.3.2-detection-sophismes": _weak_point_rendered("fallacy"),
    "2.3.3-generation-contre-argument": _counter_rendered,
    "2.3.5_argument_quality": _quality_rendered,
    "abs_arg_dung": _weak_point_rendered("dung"),
}
NO_PROJECTOR = "no Act III projector"

# Fields and vocabulary are observational proxies, not proof of attribution.
PROJECTS = {
    "1.4.1-JTMS": (
        (
            "jtms_retraction_chain",
            "jtms_beliefs",
            "atms_contexts",
            "jtms_counterfactual_withdrawals",
        ),
        r"r[ée]tractation|\bjtms\b|\batms\b",
    ),
    "1_2_7_argumentation_dialogique": (("debate_transcripts",), r"d[ée]bat|dialogue"),
    "2.1.6_multiagent_governance_prototype": (
        ("governance_decisions",),
        r"gouvernance|coalition|manipulab",
    ),
    "2.3.2-detection-sophismes": (("identified_fallacies",), r"sophisme|fallac"),
    "2.3.3-generation-contre-argument": (
        ("counter_arguments",),
        r"contre.argument|r[ée]futation",
    ),
    "2.3.5_argument_quality": (("argument_quality_scores",), r"qualit[ée]|vertu"),
    "2.3.6_local_llm": (("local_llm_results",), r"mod[èe]le local|llm local"),
    "3.1.5_Interface_Mobile": None,
    "abs_arg_dung": (("dung_frameworks",), r"\bdung\b|extension argumentative"),
    "Arg_Semantic_Index": (
        ("semantic_priority_spans", "semantic_index_refs"),
        r"index s[ée]mantique",
    ),
    "speech-to-text": None,
    "CaseAI": None,
}
ACTS = ("act1_framing", "act2_narrative", "act3_conclusion", "narrative_synthesis")


def _load_json(path: Path, label: str) -> Any:
    """Read one recorded input. The label names it by rank, never by file
    name: a state file's name is a document identifier, and this script's
    diagnostics end up on GitHub-indexed surfaces."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        sys.stderr.write(
            f"error: {label} is unreadable or not valid JSON ({type(exc).__name__})\n"
        )
        raise SystemExit(2)


def _recorded_rank(path: Path) -> tuple[int, Union[int, str]]:
    """Read in the RECORDED order, not the lexical one: past nine states a
    lexical sort reads state_full_10 before state_full_2, and the rank a
    diagnostic prints would name the wrong input."""
    suffix = path.stem[len("state_full_") :]
    return (0, int(suffix)) if suffix.isdigit() else (1, suffix)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cycle-dir", type=Path, required=True)
    args = parser.parse_args()
    paths = sorted(
        (args.cycle_dir / "states").glob("state_full_*.json"), key=_recorded_rank
    )
    if not paths:
        parser.error("no state files found")
    # Every input is read before any line is printed: a census that skipped an
    # unreadable state would print N-1 of N, which reads as a result.
    states = []
    for index, path in enumerate(paths):
        state = _load_json(path, f"state file #{index}")
        if not isinstance(state, dict):
            sys.stderr.write(f"error: state file #{index} is not a JSON object\n")
            raise SystemExit(2)
        states.append(state)
    cycle = _load_json(args.cycle_dir / "cycle.json", "cycle file")
    if not isinstance(cycle, dict):
        sys.stderr.write("error: cycle file is not a JSON object\n")
        raise SystemExit(2)
    print("# reach census — how far each student contribution reaches the render")
    reached: dict[str, int] = {project: 0 for project in PROJECTORS}
    for state in states:
        evidence = build_act3_evidence(SimpleNamespace(**state))
        prompt = build_act3_prompt(evidence)
        for project, projector in PROJECTORS.items():
            reached[project] += bool(projector(evidence, prompt))
    print("# command: python scripts/audit/reach_census.py --cycle-dir <cycle-dir>")
    print(
        f"# cycle head: {cycle.get('head', 'unknown')}; date: {datetime.date.today().isoformat()}"
    )
    print("| project | fields filled | Act III prompt | named in acts | regex |")
    print("|---|---|---|---|---|")
    for project, spec in PROJECTS.items():
        if spec is None:
            label = "not ported" if project == "CaseAI" else "n/a (channel)"
            print(f"| {project} | {label} | {label} | {label} | — |")
            continue
        fields, pattern = spec
        filled = sum(any(state.get(field) for field in fields) for state in states)
        named = sum(
            bool(
                re.search(
                    pattern, " ".join(str(state.get(act) or "") for act in ACTS), re.I
                )
            )
            for state in states
        )
        # Markdown tables split on pipes even inside inline code.
        display_pattern = pattern.replace("|", r"\|")
        prompt_projector = PROJECTORS.get(project)
        prompt_count = (
            f"{reached[project]} of {len(states)}"
            if prompt_projector is not None
            else NO_PROJECTOR
        )
        print(
            f"| {project} | {filled} of {len(states)} | {prompt_count} | {named} of {len(states)} | `{display_pattern}` |"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
