"""The Dung verdict on the central claim: is it in the act? (#3560, item 288)

    python scripts/panel/dung_central_claim_replay.py \\
        argumentation_analysis/evaluation/results/panel_cycles/c28a \\
        --out argumentation_analysis/evaluation/results/panel_cycles/c28a/dung_central_claim.json

Free: no model call, no network, no JVM, no corpus decrypt. It reads the
RECORDED states of one or more cycles and answers, per document:

1. **Which Dung verdicts bear on the central claim.** The central claim is
   the thesis (then the mechanism, then the pillars) the reading seats on a
   unit; the verdict is the primary native Dung framework's grounding of
   that unit — ``retained`` (the graph keeps it, nothing it examines
   opposes it), ``rejected`` (the graph settles against it, and an
   attacking passage is recorded), or ``none`` (the graph does not decide
   that passage — an honest absence, never a verdict).

2. **Whether the recorded acts say it.** The acts are read for a sentence
   that mentions the Dung axis AND carries a run of the claim's own
   passage: the reader must be told about THAT passage, not about the
   graph in general. A run of six words is the project's own window
   (``word_runs``); the four-word window is printed beside it as the
   sensitivity of the measure.

3. **What the code writes.** The pass of
   ``reporting.restitution.dung_claim_verdict`` is replayed on the
   recorded act: the sentence it would write, and whether the act's own
   reading guards let it in.

Labels are the panel's positions (``d0``…``d9``) when the panel file is
readable, opaque ids otherwise; no document identifier, no state-file name,
no passage and no corpus text reaches the report or the console. An output
path git would track is refused (privacy rule 3): the report is written
under the gitignored ``argumentation_analysis/evaluation/results/``. The
report opens with its provenance header (#2353): the resolved paths, the
checkout's HEAD sha and dirty flag, the exact command, the interpreter, the
instrument's own sha256 and the model-call count.

Exit 0 = the replay ran; 1 = it could not run as asked.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from argumentation_analysis.reporting.restitution.dung_claim_verdict import (  # noqa: E402
    apply_dung_claim_sentences,
    dung_claim_verdicts,
)
from argumentation_analysis.reporting.restitution.native_dung import (  # noqa: E402
    select_primary_native,
    sourced_rejection_attacks,
)
from scripts.panel._common import (  # noqa: E402
    doc_labels,
    ensure_gitignored,
    labels_note,
    resolve_panel,
)

#: A sentence that speaks of the Dung axis. The acts spell it several ways
#: (« le graphe de Dung », « le cadre de Dung », « l'argumentation abstraite »).
DUNG_AXIS_RE = re.compile(
    r"dung|graphe d['’]argumentation abstraite|extension accept", re.IGNORECASE
)

_WORD_RE = re.compile(r"[0-9a-zà-öø-ÿ]+")


def _runs(text: str, n: int) -> Set[str]:
    words = _WORD_RE.findall((text or "").lower())
    return {" ".join(words[i : i + n]) for i in range(max(0, len(words) - n + 1))}


def _sentences(text: str) -> List[str]:
    return [
        part.strip()
        for part in re.split(r"(?<=[.!?:;])\s+|\n", text or "")
        if part.strip()
    ]


def _says(text: str, passage: str, n: int) -> bool:
    """A sentence of ``text`` speaks of the Dung axis AND carries ``n``
    consecutive words of ``passage``."""
    if not passage:
        return False
    wanted = _runs(passage, n)
    if not wanted:
        return False
    for sentence in _sentences(text):
        if DUNG_AXIS_RE.search(sentence) and wanted & _runs(sentence, n):
            return True
    return False


def _git(*args: str) -> Optional[str]:
    import subprocess

    try:
        out = subprocess.run(
            ["git", "-C", str(REPO_ROOT), *args],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except Exception:
        return None
    if out.returncode != 0:
        return None
    return out.stdout.strip()


def _head() -> str:
    sha = _git("rev-parse", "HEAD") or "unknown"
    dirty = _git("status", "--porcelain")
    return f"{sha[:12]} dirty={'true' if dirty else 'false'}"


def _instrument_sha() -> str:
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:16]


def _states_of(cycle_dir: Path) -> List[Path]:
    states = cycle_dir / "states"
    if not states.is_dir():
        states = cycle_dir
    return sorted(states.glob("*.json"))


def _attacks_on(state: Any, unit_id: str) -> List[Any]:
    """The attacks the recorded graph holds ON this unit.

    A node nobody attacks is always retained: the verdict is then known
    before the graph is built, and the sentence that carries it states an
    absence the analysis never established. The column that says so is the
    one this count was missing.
    """
    try:
        attacks = sourced_rejection_attacks(state)
    except Exception:  # pragma: no cover - a state the attacks cannot read
        return []
    return list(attacks.get(str(unit_id), ()) or ())


def _graph_attacks(state: Any) -> int:
    """The number of attack edges the primary framework holds at all."""
    frameworks = getattr(state, "dung_frameworks", {}) or {}
    try:
        primary = select_primary_native(frameworks)
    except Exception:  # pragma: no cover - a state the frameworks cannot read
        return 0
    if not primary:
        return 0
    edges = primary.get("attacks") or []
    return len(edges)


def replay(cycle_dir: Path) -> Dict[str, Any]:
    """The measurement for one cycle."""
    files = _states_of(cycle_dir)
    states_dir = cycle_dir / "states" if (cycle_dir / "states").is_dir() else cycle_dir
    panel, panel_file = resolve_panel(states_dir, None)
    labels = doc_labels([path.stem[len("state_full_") :] for path in files], panel)
    rows: List[Dict[str, Any]] = []
    for path in files:
        doc_id = path.stem[len("state_full_") :]
        state = json.loads(path.read_text(encoding="utf-8"))
        ns = SimpleNamespace(**state)
        verdicts = dung_claim_verdicts(ns)
        central = (
            next((v for v in verdicts if "thesis" in v.roles), verdicts[0])
            if verdicts
            else None
        )
        act2 = str(state.get("act2_narrative") or "")
        act3 = str(state.get("act3_conclusion") or "")
        passage = central.passage if central else ""
        said2_6 = _says(act2, passage, 6)
        said3_6 = _says(act3, passage, 6)
        said2_4 = _says(act2, passage, 4)
        said3_4 = _says(act3, passage, 4)
        written = ""
        refused = ""
        if act2:
            after, motif = apply_dung_claim_sentences(act2, ns)
            written = after if after != act2 else ""
            refused = motif
        attacks_on_claim = 0
        graph_attacks = 0
        if central is not None:
            attacks_on_claim = len(_attacks_on(ns, central.unit_id))
            graph_attacks = _graph_attacks(ns)
        rows.append(
            {
                "doc": labels.get(doc_id, "s?"),
                "claims_settled": len(verdicts),
                "central_kind": central.kind if central else "none",
                "central_unit": central.unit_id if central else "",
                "central_roles": list(central.roles) if central else [],
                "passage_recorded": bool(passage),
                "attacks_on_claim": attacks_on_claim,
                "graph_attacks": graph_attacks,
                "act2_says_6": said2_6,
                "act3_says_6": said3_6,
                "act2_says_4": said2_4,
                "act3_says_4": said3_4,
                "act2_length": len(act2),
                "written_after_replay": len(written) > 0,
                "motif": refused,
            }
        )
    settled = [row for row in rows if row["central_kind"] != "none"]
    return {
        "cycle": cycle_dir.name,
        "labels_note": labels_note(panel_file),
        "documents": len(rows),
        "central_claim_settled": len(settled),
        "central_claim_retained": sum(
            1 for r in settled if r["central_kind"] == "retained"
        ),
        "central_claim_rejected": sum(
            1 for r in settled if r["central_kind"] == "rejected"
        ),
        "central_claim_with_attack": sum(
            1 for r in settled if r["attacks_on_claim"] > 0
        ),
        "graph_without_attack": sum(1 for r in settled if r["graph_attacks"] == 0),
        "act2_says_6": sum(1 for r in settled if r["act2_says_6"]),
        "act3_says_6": sum(1 for r in settled if r["act3_says_6"]),
        "act2_says_4": sum(1 for r in settled if r["act2_says_4"]),
        "act3_says_4": sum(1 for r in settled if r["act3_says_4"]),
        "passage_recorded": sum(1 for r in settled if r["passage_recorded"]),
        "written_after_replay": sum(1 for r in rows if r["written_after_replay"]),
        "rows": rows,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cycle_dirs", nargs="+", help="the recorded cycle directories")
    parser.add_argument("--out", default="", help="where the JSON report is written")
    args = parser.parse_args(argv)

    cycles = []
    for raw in args.cycle_dirs:
        path = Path(raw)
        if not path.is_dir():
            print(f"not a directory: {path}", file=sys.stderr)
            return 1
        cycles.append(replay(path))

    report = {
        "provenance": {
            "command": " ".join(["python", str(Path(__file__).name), *args.cycle_dirs]),
            "head": _head(),
            "python": sys.version.split()[0],
            "instrument_sha256": _instrument_sha(),
            "model_calls": 0,
        },
        "cycles": cycles,
    }
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        out = Path(args.out)
        ensure_gitignored(out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
        print(f"written: {out}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
