"""The dimensional appendix — provenance, folded, never the report body (spec §6).

The restitution report's *body* is the 3-act narrative. The dimensional data
that used to be the whole report (phase tables, per-fallacy entries, formal
solver outputs — the "très difficile à lire" artifact) is relegated here, behind
a collapsed ``<details>`` block, for traceability only. It is no longer what the
reader meets first.

Privacy HARD: the appendix includes short recorded passages for contests and
votes as well as counts and verdicts. Treat rendered reports as corpus-derived
content and keep them off GitHub-indexed surfaces. Full state JSON is opt-in
(``include_full_state_json=True``); ``raw_text`` and ``*snippet*`` keys are
stripped defensively, but that stripping does not remove all derived passages.
"""

from __future__ import annotations

import html
import json
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from argumentation_analysis.core.modal_axis import (  # #4301
    modal_axis_asked,
    modal_results_readable,
)
from argumentation_analysis.plugins.identification_models import (
    confidence_note_reason,
    unreadable_reply_fields,  # #3789
)

from .fr_accord import accord

# Keys that carry corpus plaintext (directly or via derived fields). Stripped
# defensively from any state dict before it is rendered into the appendix, even
# when the caller asked for the full JSON. CLAUDE.md dataset-privacy rule.
_LEAK_KEYS = (
    "raw_text",
    "full_text",
    "raw_text_segment",
    "raw_text_snippet",
    "full_text_segment",
    "text",
    "content",  # last two: only stripped when
    # explicitly nested under a fallacy/argument that echoes corpus text; see
    # _strip below which only removes top-level + these echo fields by name.
)


# #1624 — the appendix attests *availability*; the conducted prose is built from
# a DIFFERENT reading list (``build_act{1,2,3}_evidence``). A row saying only
# "disponible" therefore reads as "this backed the conclusion", which is the
# inverse of the truth for the rows the prose never opens: the report looks
# better informed than it is. Each rendered dimension declares here whether the
# prose reads its state key, and by which act.
#
# Five kinds, giving the three states of #1624 once composed with the value
# column (absent / present-and-mobilised / present-not-mobilised):
#
# * ``prose`` — the conclusion reads this key when it carries something.
# * ``separating`` — the lens reaches the writers only when its result tells one
#   passage of the document from another (#4322). Measured on ten recorded
#   states: Dung in five of the nine that hold it, the bipolar lens in seven,
#   FOL, ASPIC+ and belief revision in none. The cell states the condition; it
#   does not promise that this run met it.
# * ``checks`` — our own controls read the key (the verdict band, the scope
#   note, the choice of the passages that are cited) and no writer receives it
#   (#4322): a verdict that separates nothing in the text is not told.
# * ``failure_only`` — the key reaches the prose through ONE branch, the one that
#   reports the axis as lost. A run where the axis works is mute in the
#   conclusion; a run where it degrades gains a sentence. Attesting that as plain
#   "mobilisée" would read exactly backwards.
# * ``none`` — attested by the appendix, never read by the prose.
#
# Anti-pendule: this literal is NOT imported from the act plugins, and they do
# not import it. The file-disjoint wiring is deliberate (``state_adapter.py``
# l.6-8) and mutualising a constant would recreate the coupling the adapter
# exists to avoid. The accord between this declaration and what the prose
# actually reads is carried by ``test_two_reading_surfaces_1624.py``, which
# checks it against an AST sweep of the three act modules — same shape as the
# #1619 corrective.
_MOBILISATION: Dict[str, Tuple[Tuple[str, ...], str, str]] = {
    # dimension              state key(s)                        kind         site
    "arguments_extraits": (("identified_arguments",), "prose", "actes I–III"),
    "sophismes_localises": (("identified_fallacies",), "prose", "actes II–III"),
    "contre_arguments": (("counter_arguments",), "prose", "actes II–III"),
    "scores_qualite": (("argument_quality_scores",), "prose", "actes II–III"),
    "axe_fol": (("fol_analysis_results",), "separating", "acte III"),
    "axe_pl": (("propositional_analysis_results",), "checks", ""),
    "axe_modale": (("modal_analysis_results",), "checks", ""),
    "axe_dung": (("dung_frameworks",), "separating", "actes II–III"),
    "axe_aspic": (("aspic_results",), "separating", "acte III"),
    "axe_bipolaire": (("bipolar_results",), "separating", "acte III"),
    "axe_revision": (("belief_revision_results",), "separating", "acte III"),
    # #4420 — the semantic lens (Arg_Semantic_Index) steers the selection
    # (#3548); what the conclusion reads of it are the corpus matches (Acte
    # I). Its own outcome — ran, or skipped with the provider's refusal — is
    # not read by the prose, so the annexe attests it alone: a lens that was
    # refused is named, as the modal lens is named when it could not run.
    # #4419 — the spans are attested too: a state written before the outcome
    # was kept holds the spans and nothing else about the lens, and they are
    # the evidence that it ran.
    "axe_semantique": (
        ("semantic_index_status", "semantic_priority_spans"),
        "none",
        "",
    ),
    "deliberation": (("debate_transcripts",), "prose", "actes II–III"),
    "gouvernance": (("governance_decisions",), "checks", ""),
    # #1676 — stakes & stakeholders reach the Acte I framing (the genre/arena
    # derivation in ``act1_framing_plugin`` reads both containers) and have a
    # live writer (``invoke_callables._invoke_stakes_extractor``, measured
    # populated on real runs, #1604 R751). The annexe attests the axis by
    # cardinality; the names themselves stay in the state (privacy).
    "enjeux": (("stakes_and_stakeholders",), "prose", "acte I"),
    "arg_structuree": (("structured_arg_status",), "failure_only", "acte III"),
    "synthese_narrative": (("narrative_synthesis", "final_conclusion"), "none", ""),
    # #3545 (item 109) — the formal synthesis is no longer read as nothing: Acte
    # III joins the DeLP derivation RECORDED in the report's phase results to
    # the FOL formulas, per rule line (``delp_derivation``). The row is
    # mobilised for that STRUCTURED field only; the report's summary prose stays
    # unread, as ``synthese_narrative`` remains.
    "synthese_formelle": (
        ("formal_synthesis_reports",),
        "prose",
        "acte III, si une dérivation défaisable est transmise, pas le résumé",
    ),
    # The four checks the deep synthesis runs on its own text. #1911 handed
    # them to both acts; #4322 took them out: they grade our page and say
    # nothing about the document. The convergences the acts still weigh come
    # from the axes above, not from this bag.
    "synthese_globale": (("workflow_results",), "none", ""),
}

_MOBILISATION_LABEL = {
    "prose": "mobilisée ({site})",
    "separating": (
        "mobilisée ({site}) seulement si son résultat distingue un passage du texte"
    ),
    "checks": (
        "**non racontée** — lue par nos contrôles ou pour choisir les passages cités"
    ),
    "failure_only": "mobilisée par l'{site} seulement si l'axe échoue",
    "none": "**non mobilisée** — attestée ici, jamais lue par la conclusion",
}


def _dimension_held(state: Mapping[str, Any], key: str) -> bool:
    """#4301 — does this dimension hold anything a reader may open?

    For the modal axis the answer comes from the ONE shared predicate: an entry
    whose base holds no modal operator was never asked a modal question, so the
    axis is as absent as an empty key — never « mobilisée ».
    """
    value = state.get(key)
    if key == "modal_analysis_results":
        return bool(modal_results_readable(value))
    return bool(value)


def _mobilisation_notes(state: Mapping[str, Any]) -> Dict[str, str]:
    """Per-dimension mobilisation cell for the appendix table (#1624).

    Returns one entry per key of :data:`_MOBILISATION`. A dimension carrying
    nothing gets ``"—"``: mobilisation of an absent axis is not a fact about the
    report, and asserting either way there would be the same over-claim this
    column exists to remove.

    Kept out of :func:`_provenance_counts` on purpose — that function's return
    shape is consumed by callers and tests that want the value alone.
    """
    notes: Dict[str, str] = {}
    for dimension, (keys, kind, site) in _MOBILISATION.items():
        present = any(_dimension_held(state, key) for key in keys)
        if not present:
            notes[dimension] = "—"
            continue
        if dimension == "axe_revision":
            from .act3_conclusion_plugin import _fallacy_pair_retraction

            entries = state.get("belief_revision_results") or []
            if all(
                isinstance(entry, dict) and _fallacy_pair_retraction(entry)
                for entry in entries
            ):
                notes[dimension] = "**non mobilisée** — résultat dérivé de la détection"
                continue
        notes[dimension] = _MOBILISATION_LABEL[kind].format(site=site)
    return notes


def _strip_leak_keys(state: Mapping[str, Any]) -> Dict[str, Any]:
    """Return a copy of ``state`` with leak-capable top-level keys removed."""
    out: Dict[str, Any] = {}
    for k, v in state.items():
        if k in _LEAK_KEYS:
            continue
        out[k] = v
    return out


def _strip_nested_leak_keys(value: Any) -> Any:
    """Remove source-bearing fields at every depth in the experimental vote."""
    if isinstance(value, dict):
        return {
            key: _strip_nested_leak_keys(item)
            for key, item in value.items()
            if key not in _LEAK_KEYS and "snippet" not in str(key).lower()
        }
    if isinstance(value, list):
        return [_strip_nested_leak_keys(item) for item in value]
    return value


def _safe_len(value: Any) -> int:
    """Length of a collection-ish value, 0-safe."""
    try:
        return len(value)
    except TypeError:
        return 0


def _stakes_summary(stakes: Any) -> str:
    """#1676 — cardinality of the stakes & stakeholders axis, never its content.

    ``stakes_and_stakeholders`` carries ``{stakes: [...], stakeholders: [...],
    rhetorical_register, discursive_arena}`` (the schema ``stakes_extractor``
    writes). The annexe attests the axis by how many enjeux and parties
    prenantes were identified — the names are nominative and stay in the state.
    """
    if not isinstance(stakes, Mapping) or not stakes:
        return "indisponible"
    n_stakes = _safe_len(stakes.get("stakes"))
    n_holders = _safe_len(stakes.get("stakeholders"))
    enjeux = f"{n_stakes} enjeu" if n_stakes == 1 else f"{n_stakes} enjeux"
    parties = (
        f"{n_holders} partie prenante"
        if n_holders == 1
        else f"{n_holders} parties prenantes"
    )
    return f"{enjeux}, {parties}"


def _fol_verdict_of(result: Any) -> Optional[bool]:
    """Strict FOL verdict, or ``None`` when unverified (#1019) — the reader
    :func:`_fol_axis_status` applies inline, named once so the axis sections
    (#1914 criterion 6) read the same shape the same way."""
    if not isinstance(result, dict):
        return None
    consistent = result.get("consistent")
    return consistent if isinstance(consistent, bool) else None


def _fol_axis_status(fol: Any) -> Any:
    """Coarse FOL-axis status for the appendix, aligned with Acte II's reader.

    #1290: the pipeline stores ``fol_analysis_results`` as a *list* of per-theory
    dicts (``{"consistent": bool|None, "message": str, ...}``) — the exact shape
    Acte II's narrative reads (act2_narrative_plugin.py). The appendix previously
    only recognised a ``Mapping`` and labelled every list "indisponible", so a
    genuinely *decided* FOL axis (corpus_A: 2 consistent, corpus_B: 1 inconsistent)
    contradicted the prose that cited it. Read the list shape too, and report a
    tri-state honest status (decided / unavailable / indisponible) rather than a
    false-negative. ``bool(consistent)`` is NOT used — ``None`` (degraded) must not
    collapse to ``False`` (#1019/#1278).

    #1635: the legacy ``Mapping`` branch is gone. Its only producers were test
    fixtures — no production writer ever put a dict in ``fol_analysis_results``
    (the external-solver writers' dict writes were dead code, and now land as
    canonical list entries). A dict reaching this reader is a producer bug, and
    "indisponible" is the honest answer rather than a plausible-looking verdict
    for a shape nothing writes.

    #4207 — a theory our translation found inconsistent is counted under
    ``incompatibles``, not ``inconsistantes``, and states no cause: it says our
    translated statements cannot all hold together, not that the text
    contradicts itself. The method note tells it once.
    """
    if isinstance(fol, list) and fol:
        decided = [
            r
            for r in fol
            if isinstance(r, dict) and r.get("consistent") in (True, False)
        ]
        degraded = [
            r for r in fol if isinstance(r, dict) and r.get("consistent") is None
        ]
        if decided:
            consistent = sum(1 for r in decided if r.get("consistent") is True)
            incompatible = sum(1 for r in decided if r.get("consistent") is False)
            status: Dict[str, Any] = {
                "verdict": "décidé",
                "consistantes": consistent,
                # #4207 — a theory our translation could not all satisfy
                # together is counted as ``incompatibles``, never as
                # ``inconsistantes``, and carries no ``causes``: the appendix
                # must not print a verdict about the text that the record does
                # not hold. The incompatibility is told once, in the method
                # note.
                "incompatibles": incompatible,
                "verifiees": len(decided),
            }
            # #1276 (po-2023 R487): when a corpus mixes decided + degraded
            # theories (e.g. corpus_B/C: 1 consistent + 1 parse-fail), the
            # degraded entry must be SURFACED, not silently dropped — otherwise
            # ``verifiees: 1`` reads as full coverage while a second theory in
            # fact degraded. The degraded entries stay OUT of the
            # consistent/incompatible counts (they are not decided — never
            # collapse None→False, #1019/#1278) but are counted explicitly so
            # the annex matches the prose's tri-state honesty (#1292).
            if degraded:
                status["degradees"] = len(degraded)
            return status
        # No decided entry — honestly degraded/unavailable, not "indisponible"
        # (which reads as "the axis never ran"). It ran but could not decide.
        return "indisponible (aucun verdict décidé — dégradé)"
    return "indisponible"


def _modal_verdict_of(result: Any) -> Optional[bool]:
    """Strict modal verdict, or ``None`` when unverified (#1019) — the strict
    form of the shape :func:`_modal_axis_status` reads (``valid``).

    #4301: an entry whose base holds no modal operator carries no verdict at
    all, whatever ``valid`` says — the lens was never asked a modal question.
    """
    if not isinstance(result, dict) or not modal_axis_asked(result):
        return None
    valid = result.get("valid")
    return valid if isinstance(valid, bool) else None


def _semantic_axis_status(status: Any, spans: Any = None) -> Any:
    """The semantic lens's own outcome (#4420).

    The lens refused every embedding on the visit of row 409: the phase was
    logged a success and no page said so. The annex names it as the modal
    lens is named when it could not run — with one French sentence per
    cause, from the closed list the lens declares (never the provider's
    message, which can carry an address or a key).

    A state written before ``semantic_index_status`` existed says nothing
    about the lens: the spans are then the evidence. Some spans, the lens
    ran — « disponible »; none, ``None`` and the row is not written at all:
    « indisponible » there would be false on every recorded state (the ten
    of the last cycle all ran the lens).
    """
    if isinstance(status, Mapping) and status:
        if status.get("status") == "ran":
            return "disponible"
        if status.get("status") == "skipped":
            from argumentation_analysis.core.skip_causes import (
                skip_cause_sentence,
            )

            return f"indisponible ({skip_cause_sentence(status.get('cause'))})"
        return "indisponible"
    if isinstance(spans, (list, tuple)) and len(spans) > 0:
        return "disponible"
    return None


def _modal_axis_status(modal: Any) -> Any:
    """Coarse Modal-axis status, mirroring :func:`_fol_axis_status`.

    #1276 (po-2023 R487): the appendix reduced the modal axis to a bare
    "disponible"/"indisponible" presence flag, so a genuinely *decided* modal
    axis (``valid=True`` via SPASS — capstone 3/3) was under-reported as merely
    "available", hiding formal work actually done while ``axe_fol`` surfaced its
    verdict richly. Surface the real tri-state verdict instead. ``valid`` is
    tri-state (True/False/None) — never collapse None→False (#1019/#1279).
    ``valid=True`` = consistante (aligned with Acte II's reader).

    #1635: the external-solver *Mapping* branch (``external_valid`` /
    ``external_degraded``) is gone — its only producers were test fixtures, and
    the external modal-solver writer now appends the same canonical list entries
    every other reader consumes.
    """
    # #4301 — the population is the one a reader may speak of: a verdict over
    # a base with no modal operator leaves the axis as empty as if nothing had
    # been filed, so no consistency is told from it. An honest unavailability
    # (the lens ran and could not answer, #1279) is still read as degraded.
    modal = modal_results_readable(modal)
    if isinstance(modal, list) and modal:
        decided = [r for r in modal if r.get("valid") in (True, False)]
        degraded = [r for r in modal if r.get("valid") is None]
        if decided:
            status: Dict[str, Any] = {
                "verdict": "décidé",
                "consistantes": sum(1 for r in decided if r.get("valid") is True),
                "incompatibles": sum(1 for r in decided if r.get("valid") is False),
                "verifiees": len(decided),
            }
            if degraded:
                status["degradees"] = len(degraded)
            return status
        return "indisponible (aucun verdict décidé — dégradé)"
    return "indisponible"


def _pl_verdict_of(result: Any) -> Optional[bool]:
    """Strict PL satisfiability verdict, or ``None`` when unverified (#1019).

    Canonical key is ``satisfiable`` (#1151 Finding C), with ``consistent`` as
    the legacy fallback. ``None`` (unverified) is never collapsed to ``False``.
    """
    if not isinstance(result, dict):
        return None
    sat = result.get("satisfiable")
    if sat is None:
        sat = result.get("consistent")
    return sat if isinstance(sat, bool) else None


def _pl_axis_status(pl: Any) -> Any:
    """Coarse PL-axis status, mirroring :func:`_fol_axis_status`.

    #1276 (po-2023 R487): same under-reporting as the modal axis — a decided PL
    axis (PySAT) was flattened to "disponible". Surface the satisfiability
    verdict tri-state instead. ``satisfiable``/``consistent`` is tri-state;
    ``None`` (unverified) is never collapsed to ``False`` (#1019).

    #4207 — an unsatisfiable translation set is counted under ``incompatibles``,
    not ``insatisfiables``, and states no cause: it says our translated
    statements cannot all hold together, not that the text contradicts itself.
    The method note tells it once.
    """
    if isinstance(pl, Mapping):
        v = _pl_verdict_of(pl)
        if v is True or v is False:
            return {"verdict": "décidé", "satisfiable": v}
        return "disponible" if pl else "indisponible"
    if isinstance(pl, list) and pl:
        decided = [r for r in pl if _pl_verdict_of(r) in (True, False)]
        degraded = [r for r in pl if isinstance(r, dict) and _pl_verdict_of(r) is None]
        if decided:
            status: Dict[str, Any] = {
                "verdict": "décidé",
                "satisfiables": sum(1 for r in decided if _pl_verdict_of(r) is True),
                "incompatibles": sum(1 for r in decided if _pl_verdict_of(r) is False),
                "verifiees": len(decided),
            }
            if degraded:
                status["degradees"] = len(degraded)
            return status
        return "indisponible (aucun verdict décidé — dégradé)"
    return "indisponible"


def _provenance_counts(state: Mapping[str, Any]) -> Dict[str, Any]:
    """Honest provenance summary: counts + verdict flags, no corpus content.

    Mirrors the spec §2 block→state-key table at the *aggregate* level. Each
    entry reports a non-triviality signal (how many arguments, fallacies, etc.
    the pipeline actually produced) so a reader can gauge what backs the
    narrative without reading the raw state.
    """
    counts: Dict[str, Any] = {}

    def _g(key: str, default: Any = None) -> Any:
        return state.get(key, default)

    from argumentation_analysis.core.passage_groups import passage_groups
    from .lens_convergence import unit_passages

    arguments = _g("identified_arguments", {})
    units = [str(key) for key in arguments] if isinstance(arguments, Mapping) else []
    distinct = _g("distinct_passages")
    counts["arguments_extraits"] = (
        distinct
        if isinstance(distinct, int) and distinct >= 0
        else len(passage_groups(units, unit_passages(state)))
    )
    counts["sophismes_localises"] = _safe_len(_g("identified_fallacies", {}))
    counts["contre_arguments"] = _safe_len(_g("counter_arguments", []))
    counts["scores_qualite"] = _safe_len(_g("argument_quality_scores", {}))

    # formal axes — report presence + a coarse status, not the raw belief sets
    counts["axe_fol"] = _fol_axis_status(_g("fol_analysis_results"))
    counts["axe_pl"] = _pl_axis_status(_g("propositional_analysis_results"))
    counts["axe_modale"] = _modal_axis_status(_g("modal_analysis_results"))
    counts["axe_dung"] = "disponible" if _g("dung_frameworks") else "indisponible"
    counts["axe_aspic"] = "disponible" if _g("aspic_results") else "indisponible"
    counts["axe_bipolaire"] = "disponible" if _g("bipolar_results") else "indisponible"
    # #1646 — belief revision reaches the Acte III prose (the minimal-retraction
    # insight is named by _belief_revision_finding), so the coverage table
    # attests it like the other structured-argumentation axes.
    counts["axe_revision"] = (
        "disponible" if _g("belief_revision_results") else "indisponible"
    )
    # #4420 — the semantic lens's own outcome, with the cause of a refusal.
    # The visit of row 409 refused every embedding: the phase was logged a
    # success and the annexe said nothing about the lens. A state that holds
    # no trace of the lens (no outcome, no span) gets no row.
    semantic = _semantic_axis_status(
        _g("semantic_index_status"), _g("semantic_priority_spans")
    )
    if semantic is not None:
        counts["axe_semantique"] = semantic

    # #1624 item 3 — two axes the Actes II and III genuinely mobilise and that
    # this table did not name at all. A coverage table that omits the
    # deliberation and the governance vote understates precisely the material
    # the conclusion leans on hardest.
    counts["deliberation"] = _safe_len(_g("debate_transcripts", []))
    counts["gouvernance"] = _safe_len(_g("governance_decisions", []))

    # #1676 — the stakes & stakeholders axis is mobilised by the Acte I framing
    # (``act1_framing_plugin`` derives the genre/arena from both containers) and
    # has a live writer, so the coverage table attests it — by cardinality only.
    # Privacy HARD: the stakes/stakeholders names are nominative (real labels
    # when the working state is deanonymized) — never rendered here.
    counts["enjeux"] = _stakes_summary(_g("stakes_and_stakeholders"))

    # Structured-argumentation honesty (FP-17 #1236). ASPIC+/ABA/SETAF/weighted/
    # bipolar have no text→structured translator wired (translation-gap FP-4
    # #1201), so an empty extension list is NOT "evaluated, empty" — it is
    # "never genuinely fed structured input". Surface that per-capability status
    # explicitly so the bare ``axe_aspic = disponible`` above is not misread as
    # a real structured-arg analysis of the source (#1019: no silent []).
    sa_status = _g("structured_arg_status")
    if isinstance(sa_status, Mapping) and sa_status:
        parts = []
        for cap, info in sa_status.items():
            st = info.get("status", "?") if isinstance(info, Mapping) else "?"
            label = (
                "absent (aucun traducteur structuré)"
                if st == "absent_no_translator"
                else str(st)
            )
            parts.append(f"{cap}={label}")
        counts["arg_structuree"] = "; ".join(parts)
    else:
        counts["arg_structuree"] = "indisponible"

    # #1620 — two-lane resolver. The two voies file the *same* thing under two
    # keys: the pipeline writers put the narrative synthesis in
    # ``narrative_synthesis``, while on the conversational voie the PM is told
    # (``pm/prompts.py`` l.95) to call ``set_final_conclusion`` with its
    # synthèse, which lands in ``final_conclusion``. Reading only the first key
    # reported "absente" for every conversational run that *did* synthesise —
    # and a report that looks quieter reads as a healthier report, which biases
    # any pipeline-vs-conversational comparison in favour of the louder voie.
    #
    # Anti-pendule: this resolves at the *reader*, deliberately. The two state
    # fields keep their own histories and are NOT merged — a state migration
    # would be a much larger gesture for the same observable fix.
    #
    # This resolver is only live because ``state_adapter._STATE_KEYS`` carries
    # ``final_conclusion``. ``state`` here is the *projection*, not the state:
    # resolving a key the projection drops is inert in production while passing
    # any unit test built on a raw dict — which is exactly how the first cut of
    # this fix shipped green and dead. Both hops are pinned separately in
    # ``test_synthesis_two_lane_1620.py``.
    counts["synthese_narrative"] = (
        "présente"
        if (_g("narrative_synthesis") or _g("final_conclusion"))
        else "absente"
    )
    counts["synthese_formelle"] = (
        "présente" if _g("formal_synthesis_reports") else "absente"
    )
    # #1911 — the structured channel attests by its ledger, not by the bag:
    # the row is "présente" when the deep synthesis left its value gates
    # (the generic workflow_results bag itself is always populated and would
    # make the column vacuous).
    workflow = _g("workflow_results")
    counts["synthese_globale"] = (
        "présente"
        if isinstance(workflow, dict) and workflow.get("deep_synthesis_value_gates")
        else "absente"
    )
    return counts


def _confidence_provenance_section(state: Mapping[str, Any]) -> List[str]:
    """#3054 (#1914 criterion 6) — confidence provenance, counts only.

    A subsection beside the dimensional table: how many located fallacies
    carry a measured confidence, how many carry none, by reason class
    (``confidence_note_reason``). Absent entirely when every confidence is
    measured or no fallacy was located — the subsection exists only when
    there is a provenance to report. Counts only, never the notes
    themselves (a note quotes the model's rejected input, which is model
    output): a reason class is a name for the note, not the note. No
    fabricated number — a None stays None and is never rendered as 0
    (#1019, #3029). The acts stay free of any sentence about the
    confidences: this folded block is the surface the #1914 contract names
    (anti-pendulum, coordinator R1092).
    """
    fallacies = state.get("identified_fallacies")
    if not isinstance(fallacies, Mapping) or not fallacies:
        return []
    entries = [e for e in fallacies.values() if isinstance(e, Mapping)]
    unmeasured = [e for e in entries if e.get("confidence") is None]
    if not unmeasured:
        return []
    by_reason: Dict[str, int] = {}
    for e in unmeasured:
        reason = confidence_note_reason(str(e.get("confidence_note") or ""))
        by_reason[reason] = by_reason.get(reason, 0) + 1
    detail = ", ".join(f"{r} : {n}" for r, n in sorted(by_reason.items()))
    return [
        "### Confiances des sophismes localisés (provenance)",
        "",
        f"- mesurées : {len(entries) - len(unmeasured)}/{len(entries)}",
        f"- non mesurées : {len(unmeasured)} ({detail})",
        "",
    ]


def _unreadable_reply_fields_section(state: Mapping[str, Any]) -> List[str]:
    """#3789 — reply fields that were not text, counts only.

    The same folded block as the confidence one, for the other reply fields:
    how many located fallacies carry a field the model stated in a type the
    contract does not ask for (the explanation, the PK), by field and by type
    received. A detection is not lost on the type of one field since #3789 —
    the field empties and the note travels — so the reader has to be told why
    a field reads empty, instead of taking it for an omission.

    Absent entirely when no fallacy carries one. Counts only, never the
    values: the type names are ours, and the value the model stated is model
    output. The notes are read through ``unreadable_reply_fields``, the same
    gate the state writer uses, so nothing that is not a name is counted.
    """
    fallacies = state.get("identified_fallacies")
    if not isinstance(fallacies, Mapping) or not fallacies:
        return []
    entries = [e for e in fallacies.values() if isinstance(e, Mapping)]
    by_field: Dict[str, Dict[str, int]] = {}
    concerned = 0
    for e in entries:
        notes = unreadable_reply_fields(e.get("unreadable_fields"))
        if not notes:
            continue
        concerned += 1
        for field, received in notes.items():
            counts = by_field.setdefault(field, {})
            counts[received] = counts.get(received, 0) + 1
    if not by_field:
        return []
    per_field = ", ".join(
        f"{field} : {sum(counts.values())} ("
        + ", ".join(f"{t} : {n}" for t, n in sorted(counts.items()))
        + ")"
        for field, counts in sorted(by_field.items())
    )
    return [
        "### Champs de réponse non textuels (provenance)",
        "",
        f"- sophismes concernés : {concerned}/{len(entries)}",
        f"- par champ (type reçu) : {per_field}",
        "",
    ]


def _dung_machinery_section(
    state: Mapping[str, Any], *, include_full: bool
) -> List[str]:
    """#1908 — the Dung machinery, relocated from the body to the appendix.

    One subsection per native ``verification_*`` framework (semantics stay
    distinct — no default label when the writer supplied another semantics).
    Default (counts-only) mode carries opaque IDs, counts and attack edges;
    raw non-canonical argument entries (measured on corpus B: English
    position texts stored as framework arguments) appear only in the opt-in
    full mode, like every other corpus-derived payload here.

    Reuses the shared ``native_dung`` decoders — a third decoder in the
    appendix would be a third way to misread an extension shape (#1912).
    """
    from .dung_reader import UNAVAILABLE_STATUS, appendix_ref, backend_provenance
    from .formal_derivation import is_machine_shaped
    from .native_dung import (
        decode_accepted_members,
        extension_lists,
        native_semantics_label,
    )

    frameworks = state.get("dung_frameworks") or {}
    if not isinstance(frameworks, dict):
        return []
    natives = [
        fw
        for fw in frameworks.values()
        if isinstance(fw, dict)
        and str(fw.get("name", "") or "").startswith("verification_")
    ]
    if not natives:
        return []

    lines = [
        "",
        "### Machinerie Dung (référencée par la narration)",
        "",
        f"{backend_provenance()}.",
        "",
    ]

    def distinct_extensions(
        fw: Dict[str, Any],
    ) -> Optional[Tuple[Tuple[str, ...], ...]]:
        """Retain separately recorded extensions, not just their union."""
        value = fw.get("extensions")
        if isinstance(value, dict):
            if "extensions" in value:
                value = value.get("extensions")
            else:
                by_semantics = extension_lists(fw) or {}
                sem = native_semantics_label(fw)
                value = by_semantics.get(sem) if set(value) == {sem} else None
        if not isinstance(value, list) or not value:
            return None
        if not all(isinstance(item, list) for item in value):
            return None
        if not all(isinstance(member, str) for item in value for member in item):
            return None
        extensions = tuple(sorted({tuple(sorted(set(item))) for item in value}))
        return extensions if len(extensions) > 1 else None

    # Group only when the answer AND the graph and its provenance agree. A
    # shared answer on different graphs must not silently erase either graph.
    groups: Dict[Tuple[Any, ...], List[Dict[str, Any]]] = {}
    for fw in natives:
        sem = native_semantics_label(fw) or "dung"
        unavailable = sem.strip().lower() == UNAVAILABLE_STATUS
        decoded = None if unavailable else decode_accepted_members(fw.get("extensions"))
        key = (
            unavailable,
            None if decoded is None else tuple(sorted(str(x) for x in decoded)),
            distinct_extensions(fw),
            json.dumps(fw.get("arguments"), sort_keys=True, default=str),
            json.dumps(fw.get("attacks"), sort_keys=True, default=str),
            json.dumps(fw.get("population_total"), sort_keys=True, default=str),
            json.dumps(fw.get("dropped_unresolved"), sort_keys=True, default=str),
        )
        groups.setdefault(key, []).append(fw)

    arguments = state.get("identified_arguments") or {}
    arguments = arguments if isinstance(arguments, dict) else {}
    recorded_ids: Dict[str, int] = {}
    for fw in natives:
        fw_arguments = fw.get("arguments")
        for item in fw_arguments if isinstance(fw_arguments, list) else []:
            recorded_ids.setdefault(str(item), len(recorded_ids) + 1)
        fw_edges = fw.get("attacks")
        for edge in fw_edges if isinstance(fw_edges, list) else []:
            if isinstance(edge, (list, tuple)):
                for item in edge[:2]:
                    recorded_ids.setdefault(str(item), len(recorded_ids) + 1)
        for item in sorted(
            decode_accepted_members(fw.get("extensions")) or [], key=str
        ):
            recorded_ids.setdefault(str(item), len(recorded_ids) + 1)

    def argument_words(identifier: Any) -> str:
        from .cited_units import truncate_at_boundary

        raw = arguments.get(str(identifier))
        text = raw.get("text") if isinstance(raw, dict) else raw
        if isinstance(text, str) and text.strip():
            return (
                f"« {html.escape(truncate_at_boundary(' '.join(text.split()), 120))} »"
            )
        number = recorded_ids.get(str(identifier))
        return (
            f"passage {number} (texte non retrouvé)"
            if number
            else "passage non retrouvé"
        )

    def passage_ref(identifier: Any) -> str:
        number = recorded_ids.get(str(identifier))
        if not number:
            return "passage non retrouvé"
        raw = arguments.get(str(identifier))
        text = raw.get("text") if isinstance(raw, dict) else raw
        suffix = (
            "" if isinstance(text, str) and text.strip() else " (texte non retrouvé)"
        )
        return f"passage {number}{suffix}"

    if recorded_ids:
        lines.extend(["**Passages des graphes**", ""])
        for identifier, number in recorded_ids.items():
            lines.append(f"- passage {number} : {argument_words(identifier)}")
        lines.append("")

    graph_numbers: Dict[Tuple[str, str], int] = {}
    for fw in natives:
        graph = (
            json.dumps(fw.get("arguments"), sort_keys=True, default=str),
            json.dumps(fw.get("attacks"), sort_keys=True, default=str),
        )
        if graph in graph_numbers:
            continue
        graph_numbers[graph] = len(graph_numbers) + 1
        edges = fw.get("attacks")
        if isinstance(edges, list) and edges:
            descriptions = [
                f"{passage_ref(edge[0])} → {passage_ref(edge[1])}"
                for edge in edges
                if isinstance(edge, (list, tuple)) and len(edge) >= 2
            ]
            if descriptions:
                lines.append(
                    f"- arêtes d'attaque : graphe {graph_numbers[graph]} — "
                    + "; ".join(descriptions)
                )
    lines.append("")

    for group in groups.values():
        fw = group[0]
        graph = (
            json.dumps(fw.get("arguments"), sort_keys=True, default=str),
            json.dumps(fw.get("attacks"), sort_keys=True, default=str),
        )
        sem = native_semantics_label(fw) or "dung"
        # #3050 (R1093): the compare-mode degraded entry files the STATUS in
        # the semantics slot; appendix_ref folds it to "" (nothing was
        # computed, nothing to cite). The heading names the status instead of
        # rendering an empty "#### " title, and no admission line may read —
        # no argument is "absent" from an extension that was never computed.
        unavailable = sem.strip().lower() == UNAVAILABLE_STATUS
        fw_args = fw.get("arguments") or []
        fw_args = fw_args if isinstance(fw_args, list) else []
        fw_attacks = fw.get("attacks") or []
        fw_attacks = fw_attacks if isinstance(fw_attacks, list) else []
        accepted = (
            None if unavailable else decode_accepted_members(fw.get("extensions"))
        )
        refs = list(
            dict.fromkeys(
                ref
                for member in group
                if (ref := appendix_ref(native_semantics_label(member) or "dung"))
            )
        )
        lines.append(
            f"#### {', '.join(refs)}"
            if refs
            else "#### Cadre de Dung non évalué (aucune sémantique calculée)"
        )
        lines.append("")
        lines.append(f"- graphe {graph_numbers[graph]}")
        # #3014 body item 2: name the cap when it bites — the frame's 40-node
        # budget cap can hold 40 of 94 units, and the entry carries the
        # pre-cap total (``population_total``) for exactly this line. Without
        # it the reader cannot tell a 40-unit corpus from a 94-unit one.
        total = fw.get("population_total")
        if isinstance(total, int) and total > len(fw_args):
            lines.append(
                f"- graphe : {len(fw_args)} arguments retenus sur {total} "
                f"unités identifiées (plafond de budget), {len(fw_attacks)} "
                "relations d'attaque"
            )
        else:
            lines.append(
                f"- graphe : {len(fw_args)} arguments, {len(fw_attacks)} relations "
                "d'attaque"
            )
        # #3014 follow-up: a caller name the label→id join could not resolve
        # is counted on the entry — a non-zero count reaches the reader here;
        # zero stays silent (the payload's census default, not report noise).
        dropped = fw.get("dropped_unresolved")
        if isinstance(dropped, int) and dropped > 0:
            lines.append(
                f"- noms d'arguments non résolus, écartés du graphe : {dropped}"
            )
        alternatives = distinct_extensions(fw)
        if alternatives and not unavailable:
            members_used = sorted({member for alt in alternatives for member in alt})
            labels = {member: recorded_ids[member] for member in members_used}
            lines.append("- plusieurs extensions distinctes ont été calculées :")
            for alternative in alternatives:
                members = ", ".join(str(labels[m]) for m in alternative) or "aucun"
                lines.append(f"  - passages {members}")
        elif accepted:
            if set(map(str, fw_args)) == set(map(str, accepted)):
                lines.append(f"- les {len(accepted)} arguments du graphe sont acceptés")
                if not fw_attacks:
                    lines.append(
                        "- Rien n'attaque quoi que ce soit ici : rien n'est rejeté."
                    )
            else:
                members = ", ".join(passage_ref(m) for m in sorted(accepted))
                lines.append(f"- arguments acceptés : {members}")
        elif unavailable:
            # The honest status line (same reader language as Act II) — not
            # the #1912 « non décodable » line, which would claim a form was
            # read when the reasoner never ran (#3050).
            lines.append(
                "- sémantique : aucune sémantique n'a été calculée (cadre de "
                "Dung indisponible) — aucun argument n'a de verdict "
                "d'admission (#3050)"
            )
        elif accepted is None:
            if (
                all(
                    native_semantics_label(member) in {"admissible", "conflict_free"}
                    for member in group
                )
                and fw.get("attacks") == []
                and isinstance(fw.get("arguments"), list)
                and all(isinstance(arg, str) for arg in fw["arguments"])
            ):
                lines.append(
                    "- graphe sans attaque : tout ensemble de ses arguments est "
                    "sans conflit et admissible ; résultat enregistré non décodable."
                )
            else:
                lines.append(
                    "- extension acceptée : forme non décodable — aucun rejet déductible"
                )
        else:
            lines.append("- extension acceptée : vide (aucun argument accepté)")
        # Absence from the extension is meaningful only if it was decoded.
        if accepted is not None:
            rejected = [str(a) for a in fw_args if str(a) not in accepted]
            # #2882: the canonical line reads the ONE shared admission rule —
            # the previous inline predicate (R1 bare) admits underscore-joined
            # sentence transcriptions (invisible here only because Dung atoms
            # keep their spaces: 0/717 real atoms passed it — measured on the
            # campaign dumps).
            canonical = [a for a in rejected if is_machine_shaped(a)]
            raw = [a for a in rejected if a not in canonical]
        else:
            canonical = []
            raw = []
        if canonical:
            lines.append(
                (
                    "- absents de toutes les extensions : "
                    if alternatives
                    else "- absents de l'extension : "
                )
                + ", ".join(passage_ref(item) for item in sorted(canonical))
            )
        if raw:
            if include_full:
                for entry in raw:
                    lines.append(f"  - entrée brute : {entry[:120]}")
            else:
                lines.append(
                    f"- {accord(len(raw), 'entrée non canonique', 'entrées non canoniques')} "
                    "(textes bruts — affichées uniquement en mode complet)"
                )
        lines.append("")
    return lines


# #1914 criterion 6 — the formal axes' tested content, where the issue's
# Appendix contract asks for it ("move exact solver formulas/derivations,
# taxonomy IDs and confidence provenance here"). Same shape as the Dung
# machinery section: one subsection per axis that ran, one stable opaque
# anchor, counts by default, the corpus-derived payload only in the opt-in
# full mode. Measured on the 90 real campaign state dumps (2026-09-29): 996
# stored « formulas » strings, of which 809 are 41–723-char transcriptions
# (median 118) and 220 carry sentence punctuation — ~93 % prose, not formulas.
# Listing them by default would print corpus prose into every report and
# falsify the block's founding line below (« pas de contenu de corpus »).
_FORMAL_AXES = (
    ("FOL", "fol_analysis_results"),
    ("PL", "propositional_analysis_results"),
    ("modale", "modal_analysis_results"),
)
_FORMAL_VERDICT_READERS = {
    "FOL": _fol_verdict_of,
    "PL": _pl_verdict_of,
    "modale": _modal_verdict_of,
}
_FORMAL_STATUS_READERS = {
    "FOL": _fol_axis_status,
    "PL": _pl_axis_status,
    "modale": _modal_axis_status,
}


def _formal_derivation_section(
    state: Mapping[str, Any], *, include_full: bool
) -> List[str]:
    """#1914 criterion 6 — one citable subsection per formal axis that ran.

    The anchors are the axis twins of ``#### Annexe Dung[label]``: they make
    the axis derivation material resolvable from the acts, which is what the
    criterion's acceptance pins (``TestAppendixExactTarget`` extended to these
    families). What each subsection *carries* follows the module's privacy
    split — the verdict and the tested-content counts by default, the verbatim
    formula strings only when the caller opted into the full payload.
    """
    from .formal_derivation import (
        _TOTAL_FORMULA_CAP,
        formal_axis_ref,
        is_machine_shaped,
        scan_tested_content,
    )

    present = [
        (family, key) for family, key in _FORMAL_AXES if _dimension_held(state, key)
    ]
    if not present:
        return []

    lines = [
        "",
        "### Dérivations formelles (matière de traçabilité)",
        "",
        "Une sous-section par axe qui a tourné, sous ancre stable : verdict, et "
        "ce que l'axe a réellement testé. Les formules verbatim sont matière "
        "dérivée du corpus — comptées ici, listées uniquement en mode complet.",
        "",
    ]
    for family, key in present:
        records = state.get(key)
        real, placeholders = scan_tested_content(
            records, _FORMAL_VERDICT_READERS[family]
        )
        lines.append(f"#### {formal_axis_ref(family)}")
        lines.append("")
        status = _FORMAL_STATUS_READERS[family](records)
        if isinstance(status, Mapping) and "verdict" in status:
            verdict = _reader_table_value(status["verdict"])
            details = _reader_table_value(
                {k: v for k, v in status.items() if k != "verdict"}
            )
            lines.append(
                f"- verdict : {verdict}" + (f" ; {details}" if details else "")
            )
        else:
            lines.append(f"- verdict : {_reader_table_value(status)}")
        tested = f"- formules testées : {accord(len(real), 'formule', 'formules')}"
        if placeholders:
            tested += (
                f" (+{accord(placeholders, 'entrée non formulaire', 'entrées non formulaires')} "
                "— statut ou texte collé, jamais une dérivation)"
            )
        lines.append(tested)
        # #2882 — the machine-shaped subset is citable by default: bounded
        # (same cap as the full mode), de-duplicated, with the count of what
        # stayed out. The next-more-permissive rule (R4) measured +688
        # admissions beyond R1 of which 322 prose-shaped — the fold keeps
        # those for the opt-in full mode only.
        admitted = [f.strip() for f in real if is_machine_shaped(f)]
        if admitted and not include_full:
            unique_admitted = sorted(set(admitted))
            citable = f"- formules machine citables : {', '.join(unique_admitted[:_TOTAL_FORMULA_CAP])}"
            if len(unique_admitted) > _TOTAL_FORMULA_CAP:
                citable += f" (+{accord(len(unique_admitted) - _TOTAL_FORMULA_CAP, 'autre formule', 'autres formules')})"
            excluded = len(real) - len(admitted)
            if excluded:
                citable += (
                    f" — {accord(excluded, 'formule écartée', 'formules écartées')} "
                    "(prose transcrite — mode complet uniquement)"
                )
            lines.append(citable)
        if include_full and real:
            for formula in real[:_TOTAL_FORMULA_CAP]:
                lines.append(f"  - {formula.strip()[:200]}")
            extra = len(real) - _TOTAL_FORMULA_CAP
            if extra > 0:
                lines.append(
                    f"  - (+{accord(extra, 'autre formule', 'autres formules')})"
                )
        lines.append("")
    return lines


# #2046 — pipeline self-diagnosis motifs (the per-act readability self-checks,
# the historical deterministic-repair note) belong to provenance, not to the
# reader blockquote. The reader-side drop lives in ``pipeline_adapter`` with
# the SAME key set: twin constants, file-disjoint by design (importing the
# wiring module from here would close a renderer→appendix cycle) — the accord
# between the two halves is pinned by test, like every twin in this package.
_FABRICATION_NOTE_KEYS = frozenset(
    {
        "act1_framing_gate",
        "act2_narrative_gate",
        "act3_conclusion_gate",
        "act3_scope_note_appended",
        # #3310 — the bound withdrawal is a repair of the prose (#3134's rule,
        # applied), not a fact about the run: it is archived here and stays out
        # of the reader blockquote, as #2046 decided for this whole family.
        "act1_bound_restatement",
        "act2_bound_restatement",
        "act3_bound_restatement",
        "act1_unrelated_script_withdrawal",
        "act2_unrelated_script_withdrawal",
        "act3_unrelated_script_withdrawal",
        # #3335 — same family: the woven virtue-verdict restatement is removed
        # from the prose and the pipeline's sentence carries the base. The
        # event is archived, never rendered as a repair note to the reader.
        "act3_verdict_restatement",
        # #3343 — the bounded writer retry is a repair attempt of the prose,
        # not a fact about the run: the reader receives the retained draft and
        # needs no note telling them a draft was retried (#2032).
        "act2_superlative_retry",
        "act2_dung_ref_placement",
        "act3_superlative_retry",
        "act3_virtue_localisation_retry",
        # #3367 — same family: the letter retry repairs the prose, the reader
        # receives the retained draft and needs no note about it.
        "act2_designation_letter_retry",
        # #4082 — same family: a letter left in the prose was replaced by the
        # first words of its passage (counts only, never a quote).
        "act2_designation_letter_named",
        "act3_designation_letter_named",
        # #3560 — the render-contract count line is appended by the producer;
        # the count reaches the reader IN the act (the count is the contract),
        # and the motif that says the pipeline added it is archived here.
        "act2_render_contract",
        # #3560 ask 3 — same family, Act III: the count line rides the act,
        # the motif that says the pipeline added it is archived here.
        "act3_render_contract",
        # #4115 — same family: a sentence without a result behind it is
        # withdrawn from the act, and the act says nothing of it. An act that
        # lost everything keeps ``act3_claim_blocked_all`` in front of the
        # reader.
        "act3_claim_blocked",
        # #3884 — same family: the convergence sentence is the reader's (the
        # code grafted it in the act); its motif, counts only, is archived.
        "act2_lens_convergence",
        # #3902 — same family: the quote-fidelity motif (#3389) says the
        # pipeline rewrote spans the document does not carry (labels and
        # counts, never a span); the reader sees the paraphrase, the note is
        # archived here. One entry per act.
        "act1_quote_fidelity",
        "act2_quote_fidelity",
        "act3_quote_fidelity",
    }
)


def _fabrication_notes_section(state: Mapping[str, Any]) -> List[str]:
    """Render the self-diagnosis motifs as folded provenance (#2046)."""
    rstd = state.get("restitution_acts_degraded")
    notes: List[str] = []
    if isinstance(rstd, dict):
        for act_key in sorted(rstd):
            motifs = rstd[act_key]
            if not isinstance(motifs, dict):
                continue
            for motif_key in sorted(motifs):
                if motif_key not in _FABRICATION_NOTE_KEYS:
                    continue
                text = str(motifs[motif_key]).strip()
                if text:
                    text = re.sub(r"\s*\(#\d{3,4}\)", "", text)
                    notes.append(f"- [{act_key} / {motif_key}] {text}")
    if not notes:
        return []
    return [
        "",
        "### Notes de fabrication (autocontrôles et réparations)",
        "",
        "Notes internes du pipeline sur la fabrication du rapport — archivées "
        "ici pour la traçabilité ; elles ne concernent pas le lecteur du récit.",
        "",
        *notes,
        "",
    ]


def _reader_contract_section(findings: List[Any]) -> List[str]:
    """The #1914 criteria-2/3/4 act diagnostics, folded (dispatch R1059):
    the controls OBSERVE the rendered acts, they never modify them and never
    fail the render — so their findings are appendix material, not verdict
    reasons. ``findings`` is a list of
    :class:`~.act_reader_contract_check.ContractFinding` (typed as ``Any``
    here to keep the import graph acyclic)."""
    lines = [
        "### Contrôles de lisibilité des actes",
        "",
        "Constats déterministes sur le texte des actes rendus — audit seul : "
        "ils n'ont ni modifié ni fait échouer le rendu.",
        "",
    ]
    if not findings:
        lines.append(
            "Aucun constat : citations formelles dérivées, priorisation visible."
        )
        lines.append("")
        return lines
    envelope = [f for f in findings if f.criterion == 0]
    if envelope and len(envelope) == len(findings):
        # criterion-0 envelope alone: a zero that says it was NOT evaluated
        # (R1060 silent zeros) — never read as "compliant".
        lines.append(f"⚠️ {envelope[0].note}.")
        lines.append("")
        return lines
    # Criterion 3 ships as a measured-weak diagnostic (R1061 (d)): its
    # findings ride under their own line, with both seats' measured
    # precision, so the appendix never reads them as a settled constat.
    # Precision figures below were measured 2026-10-04 on main b36022465
    # (11 renders po-2025, 2 renders ai-01, truth tables by seat) —
    # RE-MEASURE BOTH when a c3 lexicon entry moves, or the number
    # silently rots (R1062).
    for f in (x for x in findings if x.criterion != 3):
        lines.append(f"- **{f.act}**, ligne {f.line} — {f.note}")
    weak = [f for f in findings if f.criterion == 3]
    if weak:
        lines.append("")
        lines.append(
            "Ces constats sont des indications peu fiables, à vérifier à la lecture :"
        )
        for f in weak:
            lines.append(f"- **{f.act}**, ligne {f.line} — {f.note}")
    lines.append("")
    return lines


def _reading_ledger_section(ledger: Sequence[str]) -> List[str]:
    """Every recorded reading, word for word (#4115).

    Act III used to print these lines — windows, offsets, formula inventories,
    440 words a report. It now says what they come down to in two or three
    sentences; the record itself is provenance, and lives here. Counts only
    (#2850 lot 6: the lines never quote the source).
    """
    lines = [str(line).strip() for line in ledger if str(line).strip()]
    if not lines:
        return []
    return [
        "### Lectures du document, étape par étape",
        "",
        *(f"- {line}" for line in lines),
        "",
    ]


def _reader_table_value(value: Any) -> str:
    """Present structured provenance as words, retaining every recorded field."""
    if isinstance(value, Mapping):
        return "; ".join(
            f"{_reader_table_value(key)} : {_reader_table_value(item)}"
            for key, item in value.items()
        )
    if isinstance(value, (list, tuple)):
        return ", ".join(_reader_table_value(item) for item in value)
    words = str(value)
    labels = {
        "arguments_extraits": "arguments extraits",
        "sophismes_localises": "sophismes localisés",
        "contre_arguments": "contre-arguments",
        "scores_qualite": "scores de qualité",
        "axe_modale": "logique modale",
        "axe_dung": "argumentation de Dung",
        "axe_aspic": "argumentation ASPIC+",
        "axe_bipolaire": "argumentation bipolaire",
        "axe_revision": "révision des croyances",
        "axe_semantique": "index sémantique",
        "deliberation": "délibération",
        "gouvernance": "gouvernance",
        "enjeux": "enjeux",
        "arg_structuree": "argumentation structurée",
        "synthese_narrative": "synthèse narrative",
        "synthese_formelle": "synthèse formelle",
        "synthese_globale": "synthèse globale",
        "aspic_plus_reasoning": "raisonnement ASPIC+",
        "belief_revision": "révision des croyances",
        "evaluated": "évalué",
        "axe_fol": "logique du premier ordre",
        "axe_pl": "logique propositionnelle",
        "setaf_reasoning": "raisonnement sur les attaques collectives",
        "no_genuine_relations": "aucune relation authentique fournie",
    }
    for key, label in labels.items():
        words = re.sub(rf"(?<!\w){re.escape(key)}(?!\w)", lambda _: label, words)
    return (
        words.replace("_", " ")
        .replace("=", " : ")
        .replace("|", " / ")
        .replace("\n", " ")
    )


def render_appendix(
    state: Optional[Mapping[str, Any]],
    *,
    include_full_state_json: bool = False,
    gate_block: Optional[str] = None,
    contract_findings: Optional[List[Any]] = None,
    reading_ledger: Optional[Sequence[str]] = None,
) -> str:
    """Render the dimensional appendix as a folded Markdown ``<details>`` block.

    Args:
        state: the (serialisable) shared-state mapping, or ``None`` to emit an
            honest "annexe indisponible" note.
        include_full_state_json: opt-in. When True, the leak-scrubbed state JSON
            is included (folded) for traceability. Meant for emission under a
            gitignored path only. Default False (counts-only provenance).
        gate_block: optional pre-rendered gate self-diagnostic (the renderer's
            verdict block). #1914: gate diagnostics are appendix material —
            folded in as the first content on unfold, never on the reader
            surface. The auditability is intact, only the position changes.
        contract_findings: optional #1914 criteria-2/3/4 act diagnostics
            (dispatch R1059) — observations on the rendered acts, folded in
            the same way. Never a verdict, never a render failure.
        reading_ledger: every recorded reading, one line each (#4115).

    Returns:
        A Markdown string beginning with ``<details>``. Empty string when
        ``state`` is None *and* the caller opts out — but by default a missing
        state still yields an honest note, not silence.
    """
    if state is None:
        return (
            "\n<details>\n<summary>Annexe — provenance dimensionnelle</summary>\n\n"
            + (gate_block + "\n\n" if gate_block else "")
            + (
                "\n".join(_reader_contract_section(contract_findings or [])) + "\n"
                if contract_findings is not None
                else ""
            )
            + "Annexe indisponible (shared-state non fourni au renderer). "
            "La narration ci-dessus se suffit à elle-même ; cette annexe n'aurait "
            "contenu que des agrégats de traçabilité.\n\n"
            "</details>\n"
        )

    from types import SimpleNamespace

    from .native_dung import arbitration_note
    from .vote_appendix import vote_appendix_section

    contests = arbitration_note(SimpleNamespace(**state), appendix=True)
    vote_section = vote_appendix_section(state)
    counts = _provenance_counts(state)
    mobilisation = _mobilisation_notes(state)
    lines = [
        "\n<details>",
        "<summary>Annexe — provenance dimensionnelle ( repliée par défaut)</summary>",
        "",
    ]
    # #4176 — what the acts do not take up is counted, never silently gone.
    # Local import (#3640): the package of the agents loads the model stack, and
    # this module is loaded by every import of the restitution package.
    from argumentation_analysis.agents.core.counter_argument.objection_aim import (
        set_aside_count,
    )

    set_aside = set_aside_count(state.get("counter_arguments"))
    if set_aside:
        lines.append(
            f"{set_aside} objection(s) préparée(s) par l'analyse ne visaient pas le "
            "locuteur (elles le défendaient, visaient une position qu'il ne fait que "
            "rapporter, ou visaient autre chose que son discours) : les actes ne les "
            "reprennent pas."
        )
        lines.append("")
    if gate_block:
        lines.append(gate_block)
        lines.append("")
    if contract_findings is not None:
        lines.extend(_reader_contract_section(contract_findings))
    lines.extend(
        [
            (
                "Traçabilité : agrégats et détails des lectures ou du vote."
                if contests or vote_section
                else (
                    "Traçabilité : agrégats et détail expérimental du vote ci-dessous."
                    if state.get("strategic_vote")
                    else "Agrégats de traçabilité uniquement — pas de contenu de corpus."
                )
            ),
            "",
            "La colonne *Mobilisation* dit si la conclusion a lu la dimension. Une "
            "dimension disponible n'est pas nécessairement une dimension qui a nourri "
            "le raisonnement : les deux surfaces de lecture de l'état sont distinctes.",
            "",
            "| Dimension | Valeur | Mobilisation |",
            "|---|---|---|",
        ]
    )
    for label, value in counts.items():
        # A dimension with no declaration is rendered "non déclarée" rather than
        # blank: a silent empty cell reads as "nothing to say", which is the
        # over-claim this column exists to remove. The test module pins the
        # declaration table against the rendered rows, so the case is a guard,
        # not an expected state.
        lines.append(
            f"| {_reader_table_value(label)} | {_reader_table_value(value)} | "
            f"{_reader_table_value(mobilisation.get(label, 'non déclarée'))} |"
        )
    lines.append("")

    from .act3_conclusion_plugin import _fallacy_pair_retraction

    if any(
        isinstance(entry, dict) and _fallacy_pair_retraction(entry)
        for entry in state.get("belief_revision_results", []) or []
    ):
        lines.append(
            "La ligne « axe revision » recompte les unités signalées par la détection "
            "des sophismes : elle n'apporte pas un second constat sur le texte."
        )
        lines.append("")

    vote = state.get("strategic_vote")
    if isinstance(vote, dict) and vote:
        # Render only the same privacy-scrubbed fields as before; the vote is
        # recorded data, not a reconstruction of what the actors believed.
        from .strategic_vote_appendix import strategic_vote_section

        lines.extend(strategic_vote_section(_strip_nested_leak_keys(vote)))

    # #4309: contests live in the fold, not in the act writers' evidence.
    if contests:
        lines.extend(
            [
                "### Lectures en concurrence",
                "",
                "<pre>" + html.escape(contests) + "</pre>",
                "",
            ]
        )

    lines.extend(vote_section)

    # #3054 (#1914 criterion 6): confidence provenance — same folded block,
    # right after the table it completes. Absent when nothing to report.
    lines.extend(_confidence_provenance_section(state))
    # #4115: what each step read — the record Act III sums up.
    lines.extend(_reading_ledger_section(reading_ledger or []))
    # #3789: the reply fields that were not text — same block, same rule.
    lines.extend(_unreadable_reply_fields_section(state))

    # #1908: the Dung machinery the narration references — same folded block,
    # after the dimensional table, before any opt-in full dump.
    lines.extend(_dung_machinery_section(state, include_full=include_full_state_json))

    # #1914 criterion 6: the formal axes' tested content — the same folded
    # block, one citable subsection per axis that ran, verbatim formulas only
    # under the same opt-in switch as every other corpus-derived payload.
    lines.extend(
        _formal_derivation_section(state, include_full=include_full_state_json)
    )

    # #2046: the pipeline's self-diagnosis motifs — provenance, folded.
    lines.extend(_fabrication_notes_section(state))

    if include_full_state_json:
        scrubbed = _strip_leak_keys(state)
        lines.append("JSON shared-state (clés à fuite potentielles retirées, replié) :")
        lines.append("")
        lines.append("```json")
        lines.append(json.dumps(scrubbed, indent=2, ensure_ascii=False, default=str))
        lines.append("```")
        lines.append("")

    lines.append("</details>")
    return "\n".join(lines) + "\n"
