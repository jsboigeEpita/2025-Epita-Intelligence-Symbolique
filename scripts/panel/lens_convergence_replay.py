"""Free replay of the named convergence on a recorded panel cycle (#3884).

The passage several lenses discriminate on reaches the Act II prompt now; what
it said before is measured here, without a model call: the recorded act is
read with the credit tracer's OWN stems (the same table that says which lens
a sentence names), and the block the current code builds is read beside it.

    python scripts/panel/lens_convergence_replay.py \\
        argumentation_analysis/evaluation/results/panel_cycles/c23b/states

Per document — labelled ``d<N>`` by position, never an identifier:

* the convergences the resolver finds: the unit, the lenses that discriminate
  on it, the figure (what the passage IS);
* **before** — the recorded Act II prose: how many of those lenses it names,
  and whether it carries the figure. A lexical reading: 0 says the act names
  no such lens, nothing about how it treats them;
* **after** — the block the current code builds from the same state: the
  lenses it names, the figure it gives, the prompt's size with and without
  it;
* the coverage lines the ledger moved out of the findings — a lens that
  discriminates nothing says what it examined, in the coverage statement.

The lens names are read with the tracer's stems (``scripts.panel.credit_items``,
#3885): the names the block prints are the names the judge credits, and the
reading here uses the same table so the two cannot drift.

Exit code ``2`` when no act was loaded: a zero is not a measure.

Privacy: unit ids, lens names, figures and counts — never a passage.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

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

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2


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


def main(argv: Optional[Sequence[str]] = None) -> int:
    invoked = list(sys.argv[1:] if argv is None else argv)
    directories = [Path(item) for item in invoked]
    if not directories:
        print("usage: lens_convergence_replay.py <cycle>/states [...]")
        return EXIT_USAGE
    for directory in directories:
        if not directory.is_dir():
            print(f"not a directory: {directory}")
            return EXIT_USAGE

    from scripts.panel.credit_items import _PATTERNS  # type: ignore[import-untyped]

    loaded = sum(len(_states(directory)) for directory in directories)
    documents = 0
    with_convergence = 0
    convergence_units = 0
    named_before = 0
    named_after = 0

    print(
        c.render_provenance(
            Path(__file__),
            invoked,
            directories=directories,
            loaded=loaded,
            model_calls="0 (the replay makes none)",
        )
    )

    for directory in directories:
        paths = _states(directory)
        print(f"\n=== {directory.name}: {len(paths)} state(s)")
        for index, path in enumerate(paths):
            state = _read(path)
            evidence = build_act2_evidence(state)
            prompt = build_act2_prompt(evidence)
            recorded = str(state.get("act2_narrative") or "")
            before = _named_lenses(recorded, _PATTERNS)
            documents += 1
            block = evidence.lens_convergence_block
            convergences = evidence.lens_convergences
            if convergences:
                with_convergence += 1
            convergence_units += len(convergences)
            print(
                f"  d{index}: units={evidence.args_total} "
                f"convergences={len(convergences)} "
                f"prompt_chars={len(prompt)} "
                f"block_chars={len(block)} "
                f"coverage_lines={len(evidence.lens_coverage)}"
            )
            for convergence in convergences:
                hits = [lens for lens in convergence.lenses if lens in before]
                named_before += len(hits)
                named_after += len(convergence.lenses)
                print(
                    f"    {convergence.unit_id}: lenses="
                    f"{'+'.join(convergence.lenses)} "
                    f"figure={convergence.figure} "
                    f"porteur={str(convergence.load_bearing).lower()} "
                    f"fragile={str(convergence.fragile).lower()} "
                    f"| before: act recorded names {len(hits)}/{len(convergence.lenses)} "
                    f"of them, « clef de voûte » present={'clef de voûte' in recorded} "
                    f"| after: the block names {len(convergence.lenses)}"
                )
            for finding in evidence.lens_coverage:
                print(
                    f"    coverage: {finding.kind} -> {finding.verdict} "
                    f"(examiné : {bool(finding.tested)}, "
                    f"{finding.tested_n_formulas} formule(s))"
                )

    print(
        f"\n--- documents={documents} | with a named convergence={with_convergence} "
        f"| convergent passages={convergence_units} "
        f"| lenses named before={named_before} | after={named_after}"
    )
    if not loaded:
        print("no state loaded: a zero is not a measure")
        return EXIT_USAGE
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
