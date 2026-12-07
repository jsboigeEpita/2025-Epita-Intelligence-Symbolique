"""Free replay of the named convergence on a recorded panel cycle (#3884).

The convergence is WRITTEN BY THE CODE now, after the writer: the recorded Act
II prose is replayed, the sentence the current code grafts on it is read, and
what the recording said before is measured beside it — no model call.

    python scripts/panel/lens_convergence_replay.py \\
        argumentation_analysis/evaluation/results/panel_cycles/c23b/states

Per document — labelled by ``_common.doc_labels`` (#3910): ``d<N>`` is the
document's position in the panel file when ``--panel-file`` is given or the
cycle recorded one, ``s<N>`` sorted file order otherwise, and never an
identifier. The ``labels:`` line names the panel file, and one that cannot
be read refuses the run (exit ``2``):

* the convergences the resolver finds: the unit, the lenses that discriminate
  on it, the figure (what the passage IS), the movement the passage belongs to;
* **before** — the recorded Act II prose: how many of those lenses it names.
  A lexical reading with the credit tracer's OWN stems (the table that says
  which lens a sentence names, #3885): 0 says the act names no such lens,
  nothing about how it treats them;
* **after** — the recorded act with the code's sentence grafted on it: where
  the sentence landed (the beat that designates the passage, else the closing
  paragraph), the anchor's size (never its words), the number of lenses it
  names, and the act's readability band before and after — the guards that
  decide admission.

Exit code ``2`` when no act was loaded: a zero is not a measure. Exit ``2``
too when no document carries a recorded act: the replay would then measure
nothing.

Privacy: unit ids, lens names, figures, counts and the anchor's SIZE — never
a passage, never a sentence.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.panel import _common as c  # noqa: E402
from argumentation_analysis.reporting.restitution import (
    lens_convergence as lc,
)  # noqa: E402
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (  # noqa: E402
    build_act2_evidence,
    build_act2_prompt,
)
from argumentation_analysis.reporting.restitution.readability_gate import (  # noqa: E402
    ReadabilityGate,
)

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2

IN_THE_BEAT = "dans le battement de son passage"
IN_THE_CLOSING = "dans le paragraphe de clôture"
ABSENT = "aucune phrase"


def _states(directory: Path) -> List[Path]:
    return sorted(directory.glob("state_full_*.json"))


def _read(path: Path) -> Dict[str, Any]:
    import json

    payload: Dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return payload


def _named_lenses(text: str, patterns: Dict[str, List[Any]]) -> List[str]:
    """The lenses the text names, read with the tracer's own stems."""
    from scripts.panel import _common as panel_common

    normalised = panel_common.normalized(text)[0]
    named: List[str] = []
    for lens, lens_patterns in patterns.items():
        if any(pattern.search(normalised) for pattern in lens_patterns):
            named.append(lens)
    return named


def _movement_title(evidence: Any, unit_id: str) -> str:
    for movement in evidence.movements:
        members = {
            str(getattr(argument, "arg_id", ""))
            for argument in getattr(movement, "arguments", []) or []
        }
        if unit_id in members:
            return str(getattr(movement, "title", "") or getattr(movement, "theme", ""))
    return ""


def _placement(out: str, sentence: str) -> str:
    if not sentence or sentence not in out:
        return ABSENT
    at = out.find(sentence)
    heading = out.find(lc.CONVERGENCE_HEADING)
    if heading >= 0 and at > heading:
        return IN_THE_CLOSING
    return IN_THE_BEAT


def main(argv: Optional[Sequence[str]] = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    invoked: List[str] = []
    panel_file: Optional[Path] = None
    index = 0
    while index < len(raw):
        item = raw[index]
        if item == "--panel-file" and index + 1 < len(raw):
            panel_file = Path(raw[index + 1])
            index += 2
        else:
            invoked.append(item)
            index += 1
    directories = [Path(item) for item in invoked]
    if not directories:
        print(
            "usage: lens_convergence_replay.py <cycle>/states [...] [--panel-file <panel.txt>]"
        )
        return EXIT_USAGE
    for directory in directories:
        if not directory.is_dir():
            print(f"not a directory: {directory}")
            return EXIT_USAGE

    from scripts.panel.credit_items import _PATTERNS  # type: ignore[import-untyped]

    loaded = sum(len(_states(directory)) for directory in directories)
    try:
        panel, panel_path = c.resolve_panel(directories[0], panel_file)
    except ValueError as exc:
        print(f"panel file refused: {exc}")
        return EXIT_USAGE
    documents = 0
    recorded_documents = 0
    with_convergence = 0
    convergence_units = 0
    written = 0
    unanchored = 0
    refused = 0
    named_before = 0
    named_after = 0
    gate = ReadabilityGate()

    print(
        c.render_provenance(
            Path(__file__),
            invoked,
            directories=directories,
            loaded=loaded,
            model_calls="0 (the replay makes none)",
        )
    )
    print(c.labels_note(panel_path))

    for directory in directories:
        paths = _states(directory)
        docs = [c.doc_of_path(path) for path in paths]
        labels = c.doc_labels(docs, panel)
        print(f"\n=== {directory.name}: {len(paths)} state(s)")
        for path in paths:
            state = _read(path)
            evidence = build_act2_evidence(state)
            prompt = build_act2_prompt(evidence)
            recorded = str(state.get("act2_narrative") or "")
            before = _named_lenses(recorded, _PATTERNS) if recorded else []
            if recorded:
                recorded_documents += 1
            documents += 1
            convergences = evidence.lens_convergences
            if convergences:
                with_convergence += 1
            convergence_units += len(convergences)
            out, motif = lc.apply_convergence_sentences(recorded, evidence, state)
            band_before = gate.check_body(recorded).band if recorded else "-"
            band_after = gate.check_body(out).band if recorded else "-"
            print(
                f"  {labels[c.doc_of_path(path)]}: units={evidence.args_total} "
                f"convergences={len(convergences)} "
                f"prompt_chars={len(prompt)} "
                f"coverage_lines={len(evidence.lens_coverage)} "
                f"act={len(recorded)} chars, band {band_before} -> {band_after}"
            )
            units = state.get("identified_arguments") or {}
            document = str(state.get("raw_text") or "")
            for convergence in convergences:
                hits = [lens for lens in convergence.lenses if lens in before]
                named_before += len(hits)
                named_after += len(convergence.lenses)
                sentence, anchor = lc._sentence_and_anchor(
                    convergence,
                    str(units.get(convergence.unit_id, "")),
                    document,
                )
                where = _placement(out, sentence)
                if where == ABSENT:
                    if sentence:
                        refused += 1
                    else:
                        unanchored += 1
                else:
                    written += 1
                print(
                    f"    {convergence.unit_id}: "
                    f"lenses={len(convergence.lenses)} "
                    f"figure={convergence.figure} "
                    f"porteur={str(convergence.load_bearing).lower()} "
                    f"fragile={str(convergence.fragile).lower()} "
                    f"movement={_movement_title(evidence, convergence.unit_id)!r} "
                    f"| before: act names {len(hits)}/{len(convergence.lenses)} lenses, "
                    f"« clef de voûte »={'clef de voûte' in recorded} "
                    f"| after: anchor={len(anchor)}c/{len(anchor.split())}w "
                    f"placement={where}"
                )
            if motif:
                print(f"    motif: {motif}")
            for finding in evidence.lens_coverage:
                print(
                    f"    coverage: {finding.kind} -> {finding.verdict} "
                    f"(examiné : {bool(finding.tested)}, "
                    f"{finding.tested_n_formulas} formule(s))"
                )

    print(
        f"\n--- documents={documents} | with a recorded act={recorded_documents} "
        f"| with a named convergence={with_convergence} "
        f"| convergent passages={convergence_units} "
        f"| sentences written={written} | without an exact anchor={unanchored} "
        f"| refused by the act={refused} "
        f"| lenses named before={named_before} | after={named_after}"
    )
    if not loaded:
        print("no state loaded: a zero is not a measure")
        return EXIT_USAGE
    if not recorded_documents:
        print("no recorded act: the replay measures nothing")
        return EXIT_USAGE
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
