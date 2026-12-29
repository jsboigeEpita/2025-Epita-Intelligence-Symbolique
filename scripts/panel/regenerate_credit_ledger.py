"""Regenerate every block of the lens credit ledger with the current reader (#3883).

``credit_items.py`` files one tag at a time. That is the right command after a
judgment. It is not enough after a change of the reader itself, because the
recorded cycles do not all read the same way:

- the passes of c23b, c24 (l6, z2) and c25 were re-verified under #3968: the
  judge's validator had dropped surplus items that the judged text does hold.
  A plain run on the original pass directories loses those items (measured on
  22/12/2026: 93 -> 78 on c23b l6, 108 -> 90 on c24 l6, 98 -> 77 on c25 l6);
- an item is located in the text its judge read. c23b and c25 (l6, z2) were
  judged before #3932 changed the renderer, so their text is rebuilt with the
  renderer of that time, read from git.

``RUNS`` holds that knowledge, one line per block. A tag filed in the ledger
without a line here cannot be regenerated: the witness
``test_regenerate_credit_ledger_3883.py`` goes red.

Free: no model is called. The pass directories and the states are gitignored
and live on the coordinator's seat, so the script runs there only.

    PYTHONPATH=. python scripts/panel/regenerate_credit_ledger.py \
        --ledger argumentation_analysis/evaluation/lens_credit_ledger.json

``--credit-items-rev <rev>`` reads ``credit_items.py`` from a git revision. It
is the control: with the module that wrote the tracked file, the output is the
tracked file, and every move seen without it comes from the reader's change.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import types
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

RESULTS = Path("argumentation_analysis/evaluation/results")
#: Where the passes re-verified under #3968 are kept, one directory per renderer.
REVERIFIED = "judge_reverified_3968"
#: The renderer before #3932, the text c23b and c25 (l6, z2) were judged on.
PRE_3932 = "fe97a41a0^"
RENDERER_PATH = "scripts/dataset/render_campaign_reading_folder.py"
READER_PATH = "scripts/panel/credit_items.py"
PASSES = 6


class Run(NamedTuple):
    """One call of the reader: a tag, the families it files, what they read."""

    tag: str
    families: Tuple[str, ...]
    renderer: str = "main"
    reverified: bool = False
    first_pass: int = 1


#: In the ledger's order: ``lens_convergence.credit_routes`` reads the last tag.
RUNS: Tuple[Run, ...] = (
    Run("c23a", ("l6", "z2")),
    Run("c23b", ("l6", "z2"), renderer="pre3932", reverified=True),
    Run("c24", ("l6", "z2"), reverified=True),
    Run("c24", ("mf",)),
    Run("c25", ("l6", "z2"), renderer="pre3932", reverified=True),
    Run("c25", ("mf",), reverified=True),
    Run("c26", ("l6", "mf")),
    Run("c27a", ("l6", "g5", "mf")),
    Run("c27b", ("l6", "g5", "mf")),
    # g5's first pass on c28 read another rendering than its five others
    # (#4169): the consensus of record leaves it out, and so does the block.
    Run("c28a", ("g5",), first_pass=2),
    Run("c28a", ("l6", "mf")),
    Run("c28b", ("g5",), first_pass=2),
    Run("c28b", ("l6", "mf")),
    Run("c29a", ("l6", "mf")),
    # c29a's states, with the acts and the synthesis written again by the code of
    # 29/12: the last tag is the last text the judges read.
    Run("c29b_b", ("l6", "mf")),
)


def pass_dirs(run: Run, results: Path) -> List[Path]:
    """The pass directories ``run`` reads, from its first pass to the sixth."""
    base = results / REVERIFIED / run.renderer if run.reverified else results
    return [
        base / f"judge_panel_3375_{run.tag}_{family}_p{number}"
        for family in run.families
        for number in range(run.first_pass, PASSES + 1)
    ]


def _module_at(rev: str, path: str, name: str) -> types.ModuleType:
    """The module ``path`` as it stood at ``rev``."""
    source = subprocess.check_output(["git", "show", f"{rev}:{path}"])
    module = types.ModuleType(name)
    module.__file__ = str(Path(path).resolve())
    sys.modules[name] = module
    exec(compile(source, module.__file__, "exec"), module.__dict__)
    return module


def regenerate(
    ledger: Path, results: Path, out_dir: Path, rev: Optional[str] = None
) -> None:
    """File every run of ``RUNS`` into ``ledger``. Raises on the first failure."""
    missing = [p for run in RUNS for p in pass_dirs(run, results) if not p.is_dir()]
    if missing:
        raise FileNotFoundError(
            f"{len(missing)} pass directories are not on this seat; first: {missing[0]}"
        )
    from scripts.dataset import render_campaign_reading_folder as current

    reader: Any
    if rev is None:
        from scripts.panel import credit_items as reader
    else:
        reader = _module_at(rev, READER_PATH, "credit_items_at_rev")
    renderers: Dict[str, Any] = {
        "main": current.arm_text_from_state,
        "pre3932": _module_at(
            PRE_3932, RENDERER_PATH, "renderer_pre_3932"
        ).arm_text_from_state,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        for run in RUNS:
            current.arm_text_from_state = renderers[run.renderer]
            label = f"{run.tag}_{'_'.join(run.families)}"
            code = reader.main(
                [
                    "--states-dir",
                    str(results / "panel_cycles" / run.tag / "states"),
                    "--pass-dir",
                    *map(str, pass_dirs(run, results)),
                    "--out",
                    str(out_dir / f"{label}.jsonl"),
                    "--ledger",
                    str(ledger),
                    "--tag",
                    run.tag,
                ]
            )
            if code:
                raise RuntimeError(f"{label}: credit_items returned {code}")
    finally:
        current.arm_text_from_state = renderers["main"]


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--ledger", type=Path, required=True)
    parser.add_argument("--results", type=Path, default=RESULTS)
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=RESULTS / "credit_regenerated",
        help="per-item jsonl, gitignored: it carries quotes",
    )
    parser.add_argument("--credit-items-rev", default=None)
    args = parser.parse_args(argv)
    regenerate(args.ledger, args.results, args.out_dir, args.credit_items_rev)
    print(f"{len(RUNS)} runs filed into {args.ledger}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
