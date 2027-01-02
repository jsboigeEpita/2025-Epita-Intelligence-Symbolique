"""Pipeline wiring — turn a spectacular ``UnifiedAnalysisState`` into a readable
restitution report (Epic #1134 / R6-final #1140).

This is the *missing render path* the coordinator's audit surfaced (R433): the
spectacular workflow produces a rich shared-state — the 3 act generators
(``act1_framing`` / ``act2_narrative`` / ``act3_conclusion`` phases) populate
``state.act1_framing`` / ``state.act2_narrative`` / ``state.act3_conclusion`` —
but nothing was assembling those acts into the readable 3-act Markdown. The old
``render_markdown`` dump (``UnifiedReportTemplate``) is dead code on the
spectacular path; the run just returned a ``state_snapshot`` dict (the very
"très difficile à lire" artifact the owner flagged). This module closes that
gap: it is the single place where a completed spectacular state becomes the
readable report.

Design (anti-pendule, file-disjoint lane per dispatch R433):
  - ``build_restitution_acts(state, source_id)`` — the 1-liner mapping
    state→``RestitutionActs`` (the contract the renderer consumes). Reads the 3
    act strings off the state via ``getattr``; never imports the state class
    (stays decoupled, same idiom as ``state_adapter``). #3200: Act I's coverage
    passage is re-derived here from the FINAL ``analysis_coverage`` — this is
    the assembly point, after every phase has written its figures.
  - ``render_spectacular_restitution(state, source_id, output_path=None)`` —
    assemble ``RestitutionActs`` + the folded appendix (``state_to_appendix_mapping``)
    + render via ``render_restitution_report``. Optionally write the Markdown to
    disk; the caller picks the (gitignored for real corpora) path. The renderer
    never writes to disk itself — privacy HARD stays at the caller boundary.
  - Missing acts are *named* by the renderer (fail-loud, #1019/#369), so calling
    this on a non-spectacular state (act strings empty) yields an honest
    "acte indisponible" report rather than a crash or silent omission.

Provenance note (superseded — #1608): this module used to record that the act
invoke-callables returned a per-act ``degraded`` dict which the state-writers
dropped, and that carrying it would require touching ``state_writers.py`` /
``shared_state.py`` "out of this lane's scope". That work has since been done:
``shared_state`` carries ``restitution_acts_degraded`` and the act state-writers
persist the motifs into it. The note is kept, corrected, because the reasoning it
recorded was the actual defect — the structured motifs were declared in seven
places and read in none, and the narrative-carries-the-honesty argument is what
made that look acceptable. ``_read_act_degraded`` below is the hop that finally
gives those motifs a reader.

Privacy HARD: ``source_id`` must be opaque (``doc_A``, never a speaker name /
title / date). The appendix layer strips ``raw_text`` defensively regardless.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Mapping, Optional

from argumentation_analysis.reporting.restitution.read_first_section import (
    read_first_section,
)

from .acts import RestitutionActs
from .renderer import RenderedReport, render_restitution_report
from .state_adapter import state_to_appendix_mapping

from .act1_framing_plugin import strip_coverage_passage
from .dung_reader import citable_appendix_refs, demote_uncitable_dung_refs

# #3560 (item 108) — the annex's content: the formal findings the act
# refused. The evidence is rebuilt from the FULL state (the same one the act
# was built on), never from the appendix mapping, so the annex cannot list a
# finding the act never refused.
from .act3_conclusion_plugin import build_act3_evidence
from .act3_render_contract import RefusedFinding, annex_findings_of
from .reading_record import (
    build_reading_record,
    format_coverage_ledger,
    format_reading_ledger,
)

logger = logging.getLogger(__name__)

# The opaque-id attribute the source_id is derived from when the caller does not
# pass one explicitly. Falls back to an honest "corpus_anonyme".
_SOURCE_ID_FALLBACK = "corpus_anonyme"


def _derive_source_id(state: Any, source_id: Optional[str]) -> str:
    """Resolve an opaque source id, preferring the explicit arg then metadata.

    Never invents a real name — privacy HARD. An absent id degrades to the
    honest fallback (the report header still names the corpus opaquely).
    """
    if source_id:
        return str(source_id)
    metadata = getattr(state, "source_metadata", None)
    if isinstance(metadata, dict):
        for key in ("corpus_id", "source_id", "doc_id"):
            val = metadata.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
    return _SOURCE_ID_FALLBACK


def _read_foundational_failure(state: Any) -> Optional[str]:
    """Read the normalized failed foundation from the workflow registry (#1913)."""
    if isinstance(state, dict):
        workflows = state.get("workflow_results")
    else:
        workflows = getattr(state, "workflow_results", None)
    if not isinstance(workflows, dict):
        return None

    for workflow_result in workflows.values():
        if not isinstance(workflow_result, dict):
            continue
        outcome = workflow_result.get("analysis_outcome")
        if not isinstance(outcome, dict) or outcome.get("status") != "failed":
            continue
        phase = str(outcome.get("phase") or "extract")
        reason = str(outcome.get("reason") or "cause inconnue")
        return f"Échec de l'extraction fondatrice ({phase}) — {reason}"
    return None


# #2046 — pipeline self-diagnosis motifs leave the reader blockquote for the
# appendix (per-act readability self-checks; the historical deterministic
# repair note persisted by pre-#2035 states). Twin of
# ``appendix._FABRICATION_NOTE_KEYS`` — file-disjoint by design (importing the
# appendix from the wiring module would close a renderer→appendix cycle); the
# accord between the two halves is pinned by test, like every twin here.
_FABRICATION_NOTE_KEYS = frozenset(
    {
        "act1_framing_gate",
        "act2_narrative_gate",
        "act3_conclusion_gate",
        "act3_scope_note_appended",
        # #3310 — the bound withdrawal repairs the prose, it does not tell the
        # reader anything about the run (twin of the appendix set, #2046).
        "act1_bound_restatement",
        "act2_bound_restatement",
        "act3_bound_restatement",
        "act1_unrelated_script_withdrawal",
        "act2_unrelated_script_withdrawal",
        "act3_unrelated_script_withdrawal",
        # #3335 — twin of the appendix set: the woven verdict restatement is a
        # prose repair (#3182 shape), not a fact about the run.
        "act3_verdict_restatement",
        # #3343 — the bounded writer retry repairs the prose; it tells the
        # reader nothing about the run, so it is archived with this family.
        "act2_superlative_retry",
        "act2_dung_ref_placement",
        "act3_superlative_retry",
        "act3_virtue_localisation_retry",
        # #3367 — same family: the letter retry is a prose repair, never a
        # fact about the run (twin of the appendix set, #2046).
        "act2_designation_letter_retry",
        # #4082 — same family: a letter left in the prose was replaced by the
        # first words of its passage (counts only, never a quote).
        "act2_designation_letter_named",
        "act3_designation_letter_named",
        # #3560 — twin of the appendix set: the render-contract count line is
        # the reader's (it rides the act), the motif that says the pipeline
        # added it is archived, never rendered.
        "act2_render_contract",
        # #3560 ask 3 — twin of the appendix set, Act III's count line.
        "act3_render_contract",
        # #4115 — twin of the appendix set: a withdrawn sentence is recorded
        # there; ``act3_claim_blocked_all`` alone still reaches the reader.
        "act3_claim_blocked",
        # #3884 — twin of the appendix set: the convergence sentence rides the
        # act, the motif that says the code grafted it (counts, never a
        # passage) is archived.
        "act2_lens_convergence",
        # #3902 — twin of the appendix set: the quote-fidelity motif (#3389)
        # records a prose repair (labels and counts, never a span); it is
        # archived, never rendered. One entry per act.
        "act1_quote_fidelity",
        "act2_quote_fidelity",
        "act3_quote_fidelity",
    }
)


def _read_act_degraded(state: Any) -> Dict[str, str]:
    """Flatten ``state.restitution_acts_degraded`` into ``RestitutionActs.degraded``.

    This is the last hop of the #1608 chain. The two ends already agreed on the
    *key* — the state writers file motifs under ``act1_framing`` /
    ``act2_narrative`` / ``act3_conclusion``, which is exactly what
    ``RestitutionActs.act_key`` returns — but not on the *value*: the state holds
    ``{motif_key -> text}`` (every motif preserved; #1608 deliberately refused to
    throw them away behind a ``bool()``), while the renderer prints a single line
    per act. The join happens here, at the boundary, so neither end has to
    compromise its own shape.

    Motifs are joined sorted by motif key: a rendered report must not depend on
    the order in which a plugin happened to insert them.

    #2046: the join must not stack each motif's final period with the
    separator (« .; ») — one period is dropped per motif and the joined line
    carries the terminal one. And the pipeline's self-diagnosis motifs (the
    ``_FABRICATION_NOTE_KEYS`` family) stop reaching the reader here — the
    appendix archives them (``appendix._fabrication_notes_section``), the
    readable facts stay in the blockquote.

    Anti-pendule: an act with no motif stays absent from the mapping — nothing is
    degraded by default. An unexpected shape is *reported*, not silently dropped:
    losing a degradation motif in silence is the exact failure this chain exists
    to remove.
    """
    if isinstance(state, dict):
        raw = state.get("restitution_acts_degraded")
    else:
        raw = getattr(state, "restitution_acts_degraded", None)
    if not isinstance(raw, dict):
        return {}

    valid_keys = {RestitutionActs.act_key(n) for n in (1, 2, 3)}
    flattened: Dict[str, str] = {}
    for key, motifs in raw.items():
        if key not in valid_keys:
            logger.warning(
                "Ignoring degradation motifs filed under unknown act key %r "
                "(fail-loud): expected one of %s",
                key,
                sorted(valid_keys),
            )
            continue
        if not isinstance(motifs, dict):
            logger.warning(
                "Degradation motifs for %r have an unexpected shape %s "
                "(fail-loud): expected a {motif_key: text} mapping",
                key,
                type(motifs).__name__,
            )
            continue
        parts = []
        for k in sorted(motifs):
            if k in _FABRICATION_NOTE_KEYS:
                continue
            motif = str(motifs[k]).strip()
            if motif:
                parts.append(motif[:-1] if motif.endswith(".") else motif)
        text = "; ".join(parts)
        if text:
            flattened[key] = text + "." if not text.endswith((".", "!", "?")) else text
    return flattened


def build_restitution_acts(
    state: Any, source_id: Optional[str] = None
) -> RestitutionActs:
    """Build a ``RestitutionActs`` from a completed spectacular shared-state.

    Reads the three act strings (populated by the ``act1_framing`` /
    ``act2_narrative`` / ``act3_conclusion`` phases) via ``getattr`` with empty
    defaults — works on a dataclass, a dict, or any object exposing the named
    attributes. Missing/empty acts are left empty so the renderer reports them
    honestly ("acte indisponible"), never fabricated (anti-pendule #1019/#369).

    Degradation motifs persisted by the act state writers (#1608) are read here
    too — see ``_read_act_degraded``. The renderer prints a degradation note for
    a missing act too: when the motif is present it *cedes the floor* to it, so
    the precise reason an act is missing reaches the reader instead of a
    hard-coded (and, for Acte III, false) cause (#1617).
    """

    def _read(key: str) -> str:
        if isinstance(state, dict):
            val = state.get(key, "")
        else:
            val = getattr(state, key, "")
        return val if isinstance(val, str) else ""

    degraded = _read_act_degraded(state)
    foundational_failure = _read_foundational_failure(state)
    if foundational_failure:
        for act_number in (1, 2, 3):
            degraded.setdefault(
                RestitutionActs.act_key(act_number), foundational_failure
            )

    act1 = _read("act1_framing")
    # #4121: a recorded act still carries the reading figures Act I closed on.
    # They are printed in the appendix, from the finished state.
    act1, act2, act3 = (
        strip_coverage_passage(act)
        for act in (act1, _read("act2_narrative"), _read("act3_conclusion"))
    )

    return RestitutionActs(
        act1_framing=act1,
        act2_narrative=act2,
        act3_conclusion=act3,
        source_id=_derive_source_id(state, source_id),
        degraded=degraded,
        read_first=read_first_section(state),
    )


def _refused_findings(state: Any, act3: str) -> Optional[List[RefusedFinding]]:
    """The formal findings the act does not print whole — the annex's content
    (#3560, #4115).

    Rebuilt from the FULL state (the one the act was built on), never from
    the appendix mapping: the annex must list what the act left out, and the
    act's own evidence is the only authority on that. The contract strips
    and re-applies itself, so the reading is the producer's.

    ``None`` when the evidence cannot be read: an annex that cannot be
    computed is not an empty annex, and the difference is logged rather than
    passed over.
    """
    if not act3 or not act3.strip():
        return []
    try:
        evidence = build_act3_evidence(state)
    except Exception as exc:  # pragma: no cover — the evidence is optional
        logger.warning("refused findings not computed (no annex): %s", exc)
        return None
    return annex_findings_of(act3, evidence)


def render_spectacular_restitution(
    state: Any,
    source_id: Optional[str] = None,
    *,
    output_path: Optional[str] = None,
    include_full_state_json: bool = False,
    reference_reading: Optional[Mapping[str, Any]] = None,
) -> RenderedReport:
    """Render the readable 3-act restitution report from a spectacular state.

    Assembles ``RestitutionActs`` (from the 3 act strings) + the folded
    dimensional appendix (provenance) and renders via the restitution renderer.
    The gate-lisibilité verdict is returned on ``RenderedReport.verdict`` so the
    caller can branch on readability.

    Args:
        state: a completed ``UnifiedAnalysisState`` (or any object exposing the
            act + spec-§2 keys).
        source_id: opaque corpus id (``doc_A``). If omitted, derived from
            ``state.source_metadata`` (opaque keys only) or the honest fallback.
        output_path: if given, the rendered Markdown is written there (the
            caller picks a gitignored path for real corpora). The renderer never
            writes to disk; this keeps the privacy boundary at the caller.
        include_full_state_json: opt-in full-state appendix (gitignored path
            only). Forwarded to the appendix layer.

    Returns:
        The rendered report (Markdown + gate verdict).
    """
    acts = build_restitution_acts(state, source_id=source_id)
    appendix_state = state_to_appendix_mapping(state)
    # #3394 cycle 2 — an act may cite a Dung annex ref the appendix state
    # will NOT print (the acts read the raw state; the annex reads this
    # mapping — a render path that strips the frameworks leaves the anchors
    # with no target). The refs gate here, on the mapping actually rendered:
    # a citable-everywhere text is returned byte-identical.
    _citable_dung = citable_appendix_refs(appendix_state)
    acts = RestitutionActs(
        act1_framing=demote_uncitable_dung_refs(acts.act1_framing, _citable_dung),
        act2_narrative=demote_uncitable_dung_refs(acts.act2_narrative, _citable_dung),
        act3_conclusion=demote_uncitable_dung_refs(acts.act3_conclusion, _citable_dung),
        source_id=acts.source_id,
        degraded=acts.degraded,
        read_first=acts.read_first,
    )
    from .fallacy_annex import render_fallacy_annex
    from .reference_map import Candidate

    raw_state = state if isinstance(state, dict) else vars(state)
    movements: list[dict[str, Any]] = []
    unplaced: dict[str, Any] = {}
    selected: set[Candidate] = set()
    map_builder = None
    if reference_reading is not None:
        import copy
        from .reference_map import fill_with_selection, join, map_budget

        reading = copy.deepcopy(dict(reference_reading))
        movements, _, _, unplaced = join(raw_state, reading)

        def map_builder(budget: int) -> str:
            # The engine heading has one fewer character than the panel heading.
            part, _, _, chosen = fill_with_selection(
                reading, movements, unplaced, map_budget(budget + 1)
            )
            selected.update(chosen)
            if render_fallacy_annex(raw_state, movements, unplaced, selected):
                part += "Les sophismes enregistrés figurent dans l'annexe repliée.\n\n"
            return part.replace(
                "### Le document, mouvement par mouvement",
                "## Le document, mouvement par mouvement",
                1,
            )

    report = render_restitution_report(
        acts,
        state=appendix_state,
        include_full_state_json=include_full_state_json,
        map_builder=map_builder,
        fallacy_annex_builder=lambda: render_fallacy_annex(
            raw_state, movements, unplaced, selected
        ),
        # #3560 (item 108): the annex closes the document with what the act
        # does not print whole. Read from the full state, on the act as it is
        # rendered.
        refused_findings=_refused_findings(state, acts.act3_conclusion),
        # #4115: the reading record needs the full state too — the appendix
        # mapping does not carry the tables it resolves.
        reading_ledger=(
            format_reading_ledger(build_reading_record(state))
            + format_coverage_ledger(state)
        ),
    )

    if output_path:
        try:
            out_dir = os.path.dirname(os.path.abspath(output_path))
            if out_dir and not os.path.isdir(out_dir):
                os.makedirs(out_dir, exist_ok=True)
            with open(output_path, "w", encoding="utf-8") as fh:
                fh.write(report.markdown)
            logger.info(
                "Restitution report written to %s (gate=%s, %d chars)",
                output_path,
                report.verdict.band,
                len(report.markdown),
            )
        except OSError as exc:
            logger.warning(
                "Could not write restitution report to %s (fail-loud): %s",
                output_path,
                exc,
            )

    return report
