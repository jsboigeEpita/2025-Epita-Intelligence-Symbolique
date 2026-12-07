#!/usr/bin/env python3
"""#3920 — re-render a non-argumentative document's notice from its RECORDED
state. No model call, no network, no JVM.

The judged text of a non-argumentative document IS this notice
(``pipeline_full_text``, #3375 tranche 3): one producer, two callers — the
reading folder's fiche and the blind judge. This instrument prints that very
string again, from the state the run recorded, so a fix to the notice can be
read on the panel's document without paying for a cycle.

The classification is READ, never assumed: the executor writes it on the
state (#1909), under ``workflow_results[<workflow>].document_classification``,
and the outcome beside it. A state that records none is not rendered — an
instrument must not invent the branch it is measuring, and the other branch
(the acts) is another producer's business.

Labels (#3910): ``d<N>`` is the document's POSITION in the panel file
(``--panel-file``, else the one the cycle's ``cycle.json`` records), ``s<N>``
the sorted state-file order without one. The two orders differ on the current
panel, so a label by file order would name another document. The ``labels:``
line says which order the report follows and from which panel file. A panel
file that cannot be read is refused (exit ``2``), never a silent renumbering.

Output: the report opens with the provenance header (#2353) and the notice
follows, verbatim. ``--out`` writes it where git cannot track it (the notice
quotes the corpus text); without it, the notice is printed on stdout.

Usage::

    python scripts/panel/non_argumentative_notice_render.py <cycle>/states [--out <ignored path>]
    python scripts/panel/non_argumentative_notice_render.py <cycle>/states --panel-file <panel.txt>

Exit codes: ``0`` every non-argumentative state was rendered; ``2`` no state
was loaded, none records the classification, the panel file was refused, or
the output path would be tracked — no measure, never a zero.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, cast

if str(Path(__file__).resolve().parents[2]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.panel import _common  # noqa: E402
from scripts.panel._common import (  # noqa: E402
    OutputRefused,
    ensure_gitignored,
    render_provenance,
)

# The one rule for "which files are states" (#2353), so two instruments over
# one directory never disagree; the document id travels with the record.
from scripts.panel.delp_derivation_census import state_files  # noqa: E402


def _load_named_states(directory: Path) -> List[Tuple[str, Dict[str, Any]]]:
    """``(doc id, record)`` for every readable state of the directory."""
    out: List[Tuple[str, Dict[str, Any]]] = []
    for path in state_files(directory):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"unreadable state {path.name}: {type(exc).__name__}")
            continue
        if isinstance(raw, dict):
            out.append(
                (
                    (
                        path.stem[len("state_full_") :]
                        if path.stem.startswith("state_full_")
                        else path.stem
                    ),
                    raw,
                )
            )
    return out


EXIT_OK, EXIT_NO_MEASURE = 0, 2

#: The value the executor writes (#1909 slice 2). Compared by the production
#: vocabulary, never by prose.
NON_ARGUMENTATIVE = "non_argumentative"


class NoticeRefused(RuntimeError):
    """The state does not record the classification this instrument renders."""


def record_outcome(state: Dict[str, Any]) -> Dict[str, Any]:
    """The classification and the outcome the RECORD carries, or none.

    The signature the campaign stored beside the state holds the same two
    fields (#1909), but this instrument reads the state: on a seat that holds
    the states only, the notice is still reproducible — and what it renders is
    then exactly what the record says, never what the caller believes.
    """
    st = state.get("state") or state
    results = st.get("workflow_results")
    if not isinstance(results, dict):
        return {"classification": None, "outcome": {}}
    for name, result in results.items():
        if not isinstance(result, dict):
            continue
        classification = result.get("document_classification")
        outcome = result.get("analysis_outcome")
        if classification is None and isinstance(outcome, dict):
            # The batch runner's own stop record (#1909): the outcome carries
            # the terminal status when the classification was not surfaced.
            if outcome.get("status") == NON_ARGUMENTATIVE:
                classification = NON_ARGUMENTATIVE
        if classification is not None:
            return {
                "classification": classification,
                "outcome": outcome if isinstance(outcome, dict) else {},
                "workflow": name,
            }
    return {"classification": None, "outcome": {}}


def render_notice(state: Dict[str, Any], doc: str) -> str:
    """The judged text of one record, or a refusal — never another producer."""
    record = record_outcome(state)
    if record["classification"] != NON_ARGUMENTATIVE:
        raise NoticeRefused(
            f"{doc}: the record carries no non-argumentative classification "
            f"(got {record['classification']!r}); nothing to render here"
        )
    # Imported here, not at module load: the renderer pulls the reporting
    # package, and an instrument that only lists states must stay light.
    from scripts.dataset.render_campaign_reading_folder import arm_text_from_state

    signature = {
        "document_classification": record["classification"],
        "opaque_id": doc,
        "outcome": record["outcome"],
    }
    return arm_text_from_state(state, signature)


# ---------------------------------------------------------------------------
# The panel labels (#3910)
#
# The ONE father lives in ``scripts/panel/_common.py``: ``doc_labels`` already
# gives the panel position, and #3930 adds ``resolve_panel`` / ``labels_note``
# (the cycle's own panel as the default). While #3930 is in flight these two
# are inlined below, with the same rule and the same refusals, and the
# father's versions are used as soon as it lands — no second labelling rule.
# ---------------------------------------------------------------------------


def _doc_labels(docs: Sequence[str], panel: Optional[Sequence[str]]) -> Dict[str, str]:
    """``d<N>`` = the panel position; ``s<N>`` = the sorted id order (#3910).

    A document the panel does not list keeps the ``s<N>`` form: an instrument
    never invents a panel position for it.
    """
    return _common.doc_labels(docs, panel)


def _resolve_panel(
    states_dir: Path, explicit: Optional[Path]
) -> Tuple[Optional[List[str]], Optional[Path]]:
    """The explicit panel, else the one the cycle recorded; ``(ids, file)``."""
    # Typed, because ``getattr`` returns ``Any`` and mypy strict refuses an
    # ``Any`` returned as the declared tuple: the father's signature is pinned
    # here rather than left implicit by the dynamic lookup.
    _Resolver = Callable[
        [Path, Optional[Path]],
        Tuple[Optional[List[str]], Optional[Path]],
    ]
    resolver = cast(Optional[_Resolver], getattr(_common, "resolve_panel", None))
    if resolver is not None:  # pragma: no cover - the father once #3930 lands
        return resolver(states_dir, explicit)
    panel_file = explicit
    if panel_file is None:
        # The cycle's own record: ``cycle.json`` beside the states directory.
        for base in (Path(states_dir), Path(states_dir).parent):
            record = base / "cycle.json"
            if not record.is_file():
                continue
            try:
                data = json.loads(record.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            raw = data.get("panel_file") if isinstance(data, dict) else None
            if isinstance(raw, str) and raw.strip():
                candidate = Path(raw.strip())
                panel_file = (
                    candidate
                    if candidate.is_absolute()
                    else _common.REPO_ROOT / candidate
                )
                break
    if panel_file is None:
        return None, None
    if not panel_file.is_file() and explicit is None:
        return None, None
    ids = _common.read_panel(panel_file)
    if not ids:
        raise ValueError(f"{panel_file}: no document id could be read")
    return list(ids), panel_file


def _labels_note(panel_file: Optional[Path]) -> str:
    """One line saying which order the labels follow, and from which panel."""
    # Typed for the same reason as ``_Resolver`` above: ``getattr`` yields
    # ``Any``, and mypy strict refuses that as the declared ``str``.
    _Note = Callable[[Optional[Path]], str]
    note = cast(Optional[_Note], getattr(_common, "labels_note", None))
    if note is not None:  # pragma: no cover - the father once #3930 lands
        return note(panel_file)
    if panel_file is None:
        return "labels: s<N> = state-file order (no panel file; s<N> is not a panel position)"
    try:
        named = panel_file.resolve().relative_to(_common.REPO_ROOT.resolve()).as_posix()
    except ValueError:
        named = str(panel_file)
    return f"labels: d<N> = position in the panel file ({named}); an unlisted document is s<N>"


def _label(doc: str, panel: Optional[Sequence[str]]) -> str:
    """The document's label, from the ONE father (#3910)."""
    return _doc_labels([doc], panel)[doc]


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "states", help="a directory of recorded states (state_full_*.json)"
    )
    parser.add_argument(
        "--panel-file",
        type=Path,
        default=None,
        help="the panel's ids, one per line: a label is then the panel position (d<N>)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="where to write the rendered notices (a gitignored path, or outside the repository)",
    )
    args = parser.parse_args(argv)
    directory = Path(args.states)
    shown = list(sys.argv[1:]) if argv is None else list(argv)

    if not directory.is_dir():
        print(f"not a directory: {directory}")
        return EXIT_NO_MEASURE
    try:
        panel, panel_file = _resolve_panel(directory, args.panel_file)
    except ValueError as exc:
        print(f"panel file refused: {exc}")
        return EXIT_NO_MEASURE
    documents = _load_named_states(directory)
    print(
        render_provenance(
            Path(__file__), shown, directories=[directory], loaded=len(documents)
        )
    )
    print(_labels_note(panel_file))
    if not documents:
        print("no state file loaded - this is not a zero, it is no measure")
        return EXIT_NO_MEASURE

    labels = _doc_labels([doc for doc, _raw in documents], panel)
    rendered: List[Tuple[str, str]] = []
    for doc, raw in documents:
        label = labels[doc]
        try:
            rendered.append((label, render_notice(raw, doc)))
        except NoticeRefused as exc:
            print(f"{label}: skipped — {exc}")
    if not rendered:
        print(
            "no state records a non-argumentative classification - nothing to "
            "re-render, and this is not a zero"
        )
        return EXIT_NO_MEASURE

    report = "\n\n".join(
        f"<!-- notice {label} -->\n\n{text}" for label, text in rendered
    )
    if args.out is not None:
        try:
            ensure_gitignored(args.out)
        except OutputRefused as exc:
            print(f"output refused: {exc}")
            return EXIT_NO_MEASURE
        args.out.parent.mkdir(parents=True, exist_ok=True)
        # The written artifact is a RENDER (#2353 rule 2): it opens with its
        # provenance, as the other panel instruments' reports do. The stdout
        # stream already carries it above.
        header = render_provenance(
            Path(__file__), shown, directories=[directory], loaded=len(documents)
        )
        args.out.write_text(
            f"> {header}\n> {_labels_note(panel_file)}\n\n{report}\n",
            encoding="utf-8",
            newline="\n",
        )
        for label, _text in rendered:
            print(f"{label}: notice rendered ({len(_text)} chars) -> {args.out}")
    else:
        print(report)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
