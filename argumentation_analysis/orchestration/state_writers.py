"""State writers for the unified pipeline.

Each _write_*_to_state function transfers invoke callable output to the
UnifiedAnalysisState. CAPABILITY_STATE_WRITERS maps capability names to
their corresponding writer functions.

Split from unified_pipeline.py (#310).
"""

import logging
import unicodedata
from typing import Dict, Any, List, Optional, Tuple

from argumentation_analysis.plugins.identification_models import (
    fallacy_measured_fields,
    unreadable_reply_fields,  # #3789
)

# #3989 — the arena's place, confronted with the document: the writer records
# the outcome beside the arena.
from argumentation_analysis.agents.core.context.arena_place import (
    ARENA_PLACE_CHECK_KEY,
    confront_arena_place,
)
from argumentation_analysis.core.fallacy_attribution import (
    settle_reported_moves,  # #3747
)
from argumentation_analysis.core.detection_placement import (  # #4284
    PASSAGE_ORIGIN_EXAMINED,
    PASSAGE_ORIGIN_JUSTIFICATION,
    UNATTACHED_REASON_NO_TARGET,
    UNATTACHED_REASON_OUTSIDE,
    UNATTACHED_REASON_SPREAD,
    JustifiedPlacement,
    passage_in_document,
    place_from_justification,
    quotation_of_document,
)
from argumentation_analysis.core.skip_causes import declared_skip_cause  # #4420
from argumentation_analysis.services.argument_ids import ARG_ID_RE
from argumentation_analysis.orchestration.walk_outcomes import (
    WALK_REASON_CAP,  # #3948
    WalkRecord,
)

logger = logging.getLogger("UnifiedPipeline")


# FP-17 (#1236): the structured-argumentation formalisms below have NO
# text→structured translator wired (translation-gap, FP-4 #1201). On real
# corpora the pipeline feeds them AUTO-SHAPED synthetic input (rules / attacks /
# supports derived from the bare argument graph), so an empty extension list
# means "never genuinely evaluated", NOT "evaluated, found nothing". A
# capability is genuinely fed structured input only when the caller supplies the
# formalism-specific artifact via context — the keys below (a future,
# user/coord-gated translator would populate them). Until then the honest status
# is "absent_no_translator", surfaced explicitly, never a silent [] (#1019).
_STRUCTURED_ARG_INPUT_KEYS: Dict[str, Tuple[str, ...]] = {
    "aspic_plus_reasoning": ("strict_rules", "defeasible_rules"),
    "aba_reasoning": ("contraries",),
    "setaf_reasoning": ("set_attacks",),
    "weighted_argumentation": ("weighted_attacks",),
    "bipolar_argumentation": ("supports",),
}

# Per-formalism display name (used to build the discriminated reason strings).
_STRUCTURED_ARG_FORMALISM_NAME: Dict[str, str] = {
    "aspic_plus_reasoning": "ASPIC+",
    "aba_reasoning": "ABA",
    "setaf_reasoning": "SetAF",
    "weighted_argumentation": "Weighted AF",
    "bipolar_argumentation": "Bipolar AF",
}


def _identity_counts(output: Any) -> Dict[str, int]:
    """#3014 body item 2 — the AF-family frame's two counters, int-guarded
    for the ``add_*`` pass-through: ``population_total`` (the population size
    the frame was built from BEFORE its 40-node budget cap — the frame can
    hold 40 of 94 units) and ``dropped_unresolved`` (the count of caller
    names the label→id join could not resolve). They ride the invoke's
    ``identity_payload``; absent or malformed on the output ⇒ the key stays
    out of the entry (honest absence, the #3009 contract)."""
    if not isinstance(output, dict):
        return {}
    counts: Dict[str, int] = {}
    for key in ("population_total", "dropped_unresolved"):
        val = output.get(key)
        if isinstance(val, int) and not isinstance(val, bool) and val >= 0:
            counts[key] = val
    return counts


def _aspic_undercut_fields(output: Any) -> Dict[str, Any]:
    """#1649 — the WK-undercut lever's ledger for the ``add_aspic_result``
    pass-through: ``aspic_undercut_emitted / considered / total`` (the
    consumer sets the three counters on every payload it returns — a 0 there
    IS a measured zero) plus ``aspic_undercut_decisions`` (the two-unit anchor
    per emission) and ``aspic_undercut_reasons`` (the named refusal per
    non-emitting counter). Int/list-guarded like ``_identity_counts``; absent
    or malformed on the output ⇒ the key stays out of the entry (honest
    absence, the #3009 contract): an older payload — or a run where the
    consumer did not run — writes nothing, never a fabricated 0 (#1019)."""
    if not isinstance(output, dict):
        return {}
    fields: Dict[str, Any] = {}
    for key in (
        "aspic_undercut_emitted",
        "aspic_undercut_considered",
        "aspic_undercut_total",
    ):
        val = output.get(key)
        if isinstance(val, int) and not isinstance(val, bool) and val >= 0:
            fields[key] = val
    for key in ("aspic_undercut_decisions", "aspic_undercut_reasons"):
        val = output.get(key)
        if isinstance(val, list):
            fields[key] = val
    return fields


def _setaf_collective_count(attacks: Any) -> Optional[int]:
    """Count SetAF attacks that are genuinely collective (#1647).

    SetAF's reason to exist is the **joint** attack: a SET of arguments attacking
    a target without any member attacking it alone (§A of #1647). Dung's
    degenerate case is the singleton attacker set. Returns ``None`` when the
    input is not a usable attack list, else the number of attacks whose
    ``attackers`` hold at least two members.
    """
    if not isinstance(attacks, list):
        return None
    n = 0
    for item in attacks:
        if not isinstance(item, dict):
            continue
        attackers = item.get("attackers")
        if isinstance(attackers, list) and len(attackers) >= 2:
            n += 1
    return n


# Per-formalism reason string for the ``absent_no_translator`` fallback (#1608).
# Reformulated to describe what was *observed* (ran on auto-shaped synthetic
# input) rather than the #1236-era claim "no translator extracts …" — which was
# falsified once ``structured_arg_translator`` existed and a translator could
# raise, run empty, or skip for want of a key. The discriminated statuses
# (``translator_failed`` / ``no_genuine_relations`` / ``translator_unconfigured``)
# now carry the precise cause; this string only backs the rare legacy path where
# no cause was recorded (nothing wired).
_STRUCTURED_ARG_ABSENT_REASON: Dict[str, str] = {
    "aspic_plus_reasoning": (
        "ASPIC+ ran on auto-shaped synthetic rules: no genuine defeasible/"
        "strict rules + preferences were supplied from the source. Not "
        "fabricated, but not a genuine ASPIC+ analysis of the text."
    ),
    "aba_reasoning": (
        "ABA ran on auto-shaped synthetic rules: no genuine assumptions + "
        "their contraries were supplied from the source."
    ),
    "setaf_reasoning": (
        "SetAF ran on auto-shaped synthetic pairwise attacks lifted to "
        "singletons: no genuine collective (joint) attacks were supplied "
        "from the source."
    ),
    "weighted_argumentation": (
        "Weighted AF ran on auto-shaped synthetic attacks with neutral "
        "placeholder weights: no genuine attack weights were supplied from "
        "the source."
    ),
    "bipolar_argumentation": (
        "Bipolar AF ran on auto-shaped synthetic attacks with no genuine "
        "supports: no genuine support relations were supplied from the source."
    ),
}


def _structured_arg_degenerate_reason(
    capability: str, ctx: dict[str, Any]
) -> Optional[str]:
    """Reason string when a non-empty input lacks the axis' defining property.

    #1647: SetAF can be fed a *non-empty* ``set_attacks`` list in which every
    attacker set is a singleton — the pairwise attack graph lifted to singletons.
    The framework then runs, returns a non-empty extension, and the ledger files
    the axis ``evaluated``, a status whose own definition (``shared_state``
    ``add_structured_arg_status``) promises "collective attacks". Measured on
    three real corpora: 43 attacks, 43 singletons, zero collective, on every run.

    The honest-absent string already names "lifted to singletons" — but only on
    the *no input* branch. This closes the other branch: input present, defining
    property absent. Returns ``None`` for every other capability and for an
    input that does carry at least one collective attack (nothing to relabel).
    """
    if capability != "setaf_reasoning":
        return None
    attacks = ctx.get("set_attacks")
    collective = _setaf_collective_count(attacks)
    if collective is None or collective > 0 or not attacks:
        return None
    cause = ctx.get(_translation_cause_key(capability))
    origin = (
        "the translator found no genuine relations, so the key was shaped from "
        "the canonical pairwise attack graph"
        if cause == "no_genuine_relations"
        else "the supplied input carried none"
    )
    return (
        f"Genuine SetAF input was supplied, but none of its {len(attacks)} "
        "attack(s) is collective: every attacker set is a singleton, so the "
        f"framework ran on a restatement of Dung ({origin}). SetAF's defining "
        "property — a set attacking jointly — is absent from this run."
    )


def _translation_cause_key(capability: str) -> str:
    """Context key carrying the discriminated translation cause (#1608).

    The invoke callable that ran the translator writes the cause here; the
    recorder reads it. Namespaced by capability so the five translators do not
    overwrite each other in the shared pipeline context.
    """
    return f"_structured_arg_cause:{capability}"


def _translation_error_key(capability: str) -> str:
    """Context key carrying the exception type for a ``translator_failed`` cause."""
    return f"_structured_arg_error:{capability}"


def _resolve_absent_status(
    capability: str, cause: Optional[str], error: str
) -> tuple[str, bool, str]:
    """Map a translation cause to ``(status, degraded, reason)`` (#1608).

    Used when no genuine structured input was supplied. Anti-pendule: cause 3
    (``no_genuine_relations`` — the translator ran and found nothing) is an
    analytical RESULT, not a failure; it must NOT be marked ``degraded``.
    Making it red would be the symmetrical error of the current bug.
    """
    formalism = _STRUCTURED_ARG_FORMALISM_NAME.get(capability, capability)
    synthetic = "The framework ran on auto-shaped synthetic input."
    if cause == "translator_failed":
        return (
            "translator_failed",
            True,
            f"{formalism} translator raised {error or 'an exception'} — genuine "
            f"structured input could not be obtained. {synthetic}",
        )
    if cause == "no_genuine_relations":
        return (
            "no_genuine_relations",
            False,
            f"{formalism} translator ran and found no genuine structured "
            f"relations in the source — an analytical result, not a failure. "
            f"{synthetic}",
        )
    if cause == "translator_unconfigured":
        return (
            "translator_unconfigured",
            True,
            f"{formalism} translator could not run: no LLM API key configured. "
            f"{synthetic}",
        )
    # No cause recorded (nothing wired / legacy path) — honest-absent #1236.
    return (
        "absent_no_translator",
        True,
        _STRUCTURED_ARG_ABSENT_REASON.get(
            capability,
            "No text→structured translator wired; ran on auto-shaped synthetic "
            "input (translation-gap FP-4 #1201).",
        ),
    )


def _structured_arg_substantive_members(output: Any) -> int:
    """Count the NON-EMPTY result sets a structured-arg handler returned (#1671).

    ``extension_count`` answers "how many result sets came back", and ``[[]]``
    genuinely *is* one extension — so that field is correct as it stands. What it
    cannot do is decide anything: a framework returning a single EMPTY extension
    has accepted nothing, excluded nothing and arbitrated nothing. Measured on
    real state artefacts, four of the five axes come back as ``[[]]`` — one
    result set, empty — which ``len()`` reports as ``1``.

    This counts what the members *contain* rather than how many there are, and
    is used only to decide the status label, never recorded as a metric of its
    own (counting is not deciding).
    """
    if not isinstance(output, dict):
        return 0
    members = output.get("extensions")
    if members is None:
        members = output.get("supports")
    if not isinstance(members, list):
        return 0
    return sum(1 for member in members if member)


def _record_structured_arg_status(
    state: Any, capability: str, output: Any, ctx: dict[str, Any]
) -> None:
    """Surface the honest status of a structured-arg capability (#1236 / #1608).

    Records ``status="evaluated"`` when the context carried genuine
    formalism-specific structured input. Otherwise discriminates the cause via
    :func:`_resolve_absent_status` — reading the cause the invoke callable wrote
    into ``ctx`` — so the axis is labelled ``translator_failed`` /
    ``no_genuine_relations`` / ``translator_unconfigured`` rather than the
    #1236-era ``absent_no_translator`` catch-all that asserted a cause it had
    not observed. Only labels what happened; never fabricates extensions (#1019).
    No-op on states that predate ``add_structured_arg_status`` (defensive).

    #1671 — the ``has_genuine_input`` branch used to be the mirror image of the
    defect #1608 fixed on the other branch: it asserted *"framework evaluated on
    real structured artifacts"* while observing only that an INPUT key was
    present. Nothing in it looked at what came back. Measured on real state
    artefacts, four of the five axes reached that branch with
    ``extensions == [[]]`` — the handler had not failed, it had *succeeded on an
    empty theory* — and were filed ``evaluated / degraded=False``. Such an axis
    is then invisible in both directions: the absence ledger skips it (it is not
    degraded) and the presence channel finds nothing to project. The branch now
    reads the output and splits into ``evaluated`` (a non-empty result set came
    back) and ``evaluated_empty`` (the handler ran and returned nothing
    substantive, or reported itself degraded).

    Anti-pendulum: ``evaluated_empty`` is deliberately NOT the same thing as
    ``no_genuine_relations``. The latter is a statement about the *source* — the
    translator looked and found no such relations, an analytical result, hence
    ``degraded=False``. This one is a statement about the *reasoning step*: the
    translator did supply relations and the framework still produced nothing, so
    the axis contributed no analysis and must not be counted as used.
    """
    recorder = getattr(state, "add_structured_arg_status", None)
    if not callable(recorder):
        return
    keys = _STRUCTURED_ARG_INPUT_KEYS.get(capability, ())
    has_genuine_input = any(ctx.get(k) for k in keys)
    # Extension/support count from the handler output, 0-safe.
    ext_count = 0
    if isinstance(output, dict):
        exts = output.get("extensions")
        if exts is None:
            exts = output.get("supports")
        if isinstance(exts, list):
            ext_count = len(exts)
    if has_genuine_input:
        handler_degraded = bool(isinstance(output, dict) and output.get("degraded"))
        substantive = _structured_arg_substantive_members(output)
        if not handler_degraded and substantive:
            # #1647: a non-empty input can still be missing the property that
            # makes the axis singular (SetAF without a single collective
            # attack). Filed as ``evaluated`` it is indistinguishable from a
            # genuine run — the ledger only surfaces ``degraded`` entries, so
            # this is what makes the degenerate case reach the restitution.
            degenerate_reason = _structured_arg_degenerate_reason(capability, ctx)
            if degenerate_reason is not None:
                recorder(
                    capability,
                    "evaluated_degenerate",
                    True,
                    degenerate_reason,
                    ext_count,
                )
                return
            recorder(
                capability,
                "evaluated",
                False,
                "Genuine structured input supplied via context; the framework "
                f"returned {substantive} non-empty result set(s).",
                ext_count,
            )
            return
        formalism = _STRUCTURED_ARG_FORMALISM_NAME.get(capability, capability)
        if handler_degraded:
            reason = (
                f"Genuine structured input was supplied, but the {formalism} "
                "handler reported a degraded result — no reasoning was performed "
                "on that input."
            )
        else:
            reason = (
                f"Genuine structured input was supplied, but the {formalism} "
                f"framework returned no non-empty result set ({ext_count} "
                "returned, all empty) — nothing was accepted, excluded or "
                "arbitrated."
            )
        recorder(capability, "evaluated_empty", True, reason, ext_count)
        return
    # No genuine input — discriminate the cause (#1608). The invoke callable
    # that ran the translator wrote the cause into ctx. Falls back to
    # absent_no_translator only when no cause was recorded (nothing wired /
    # legacy paths), preserving the #1236 honest-absent label.
    cause = ctx.get(_translation_cause_key(capability))
    error = ctx.get(_translation_error_key(capability), "") or ""
    status, degraded, reason = _resolve_absent_status(capability, cause, error)
    recorder(capability, status, degraded, reason, ext_count)


def _absence_ledger_axes() -> frozenset[str]:
    """#3087 — the ONE table of absence-ledger axes: the reader's label map.

    ``_ABSENT_DIMENSION_LABELS`` (act3_conclusion_plugin, #1605) already names
    every axis the reader can render as an absence, so its keys ARE the
    ledger's membership table: an axis is a ledger axis exactly when the
    reader can say its French name. A second hand-kept list beside it is the
    drift the issue forbids. Imported function-level (the restitution package
    must not become an orchestration import-time dependency — same discipline
    as invoke_callables' act imports), so the map is read at call time and an
    axis added to the map is covered by every ledger writer the moment it is
    labelled.
    """
    from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
        _ABSENT_DIMENSION_LABELS,
    )

    return frozenset(_ABSENT_DIMENSION_LABELS)


def _record_phase_failed_reading(state: Any, error: str, error_kind: str = "") -> None:
    """#3658 item 42 — a first reading cut by its phase budget names the cut.

    Measured (free doc_J re-run, i1207): at cap 16 384 the first-reading phase
    exceeded its 180 s budget; the executor built a non-empty PhaseResult error
    naming the budget (#1608), but ``state.defining_moves`` kept its DEFAULT
    record — ``status: "no_llm"``, ``error: ""`` — so the panel could not tell
    "nobody read the document" from "the reading was attempted and cut".
    ``first_reading_note`` then told every writer the false sentence « aucun
    lecteur n'a lu le document ».

    This is the first-reading leg of the #3087 failure father: the executor's
    single sink calls it for a FAILED ``first_reading`` phase, whatever the
    failure sense. The status discriminates the budget cut from any other
    executor-level failure; ``error`` is the executor's own message (it names
    the budget), never a parse of ``state.errors`` (#1019).
    """
    if isinstance(state, dict):
        record = state.get("defining_moves")
    else:
        record = getattr(state, "defining_moves", None)
    if not isinstance(record, dict):
        return
    payload = dict(record)
    payload["status"] = "timeout" if error_kind == "timeout" else "phase_failed"
    payload["error"] = str(error).strip() or "phase failed at executor level"
    if isinstance(state, dict):
        state["defining_moves"] = payload
    elif hasattr(state, "defining_moves"):
        state.defining_moves = payload


#: #3683 — the four persona / check records whose phase can die at executor
#: level, mapped to the field that carries the executor's OWN message: the
#: field each producer fills on ``llm_error`` / ``parse_error`` (the
#: historian's and strategist's ``error``, the coverage review's ``reason``).
#: ``cross_passage_consistency`` is absent: it keeps its own vocabulary and
#: its cause is a closed reason key, not a message (see below).
_PHASE_FAILED_CAUSE_FIELDS: Dict[str, str] = {
    "historical_context": "error",
    "strategic_read": "error",
    "coverage_review": "reason",
    "read_first": "reason",
}


def _read_record(state: Any, key: str) -> Optional[Dict[str, Any]]:
    """The record of a state attribute, on an object or a mapping state."""
    if isinstance(state, dict):
        record = state.get(key)
    else:
        record = getattr(state, key, None)
    return record if isinstance(record, dict) else None


def _write_record(state: Any, key: str, payload: Dict[str, Any]) -> None:
    if isinstance(state, dict):
        state[key] = payload
    elif hasattr(state, key):
        setattr(state, key, payload)


def _record_phase_failed_persona(
    state: Any, capability: str, error: str, error_kind: str = ""
) -> None:
    """#3683 — a phase cut by its budget names the cut, on its own record.

    Measured (issue #3683): 12 executor budget cuts in the 193 recorded
    snapshots of one seat, ALL ``coverage_review`` at its 300 s budget, and
    in all 12 the record still said ``status: "no_llm"``, ``reason: ""`` —
    the panel filed a phase that was too slow, or a budget too narrow for
    that document, under "no LLM, by design". The three other phases were
    cut in 0 of the 193: for them the defect is possible, not observed.

    Same father as #3087 and #3658 item 42: the executor's ONE failure sink
    calls this for a FAILED phase, whatever the failure sense, because the
    capability's own state writer runs only on COMPLETED phases. The status
    discriminates the budget cut (``timeout``) from any other executor-level
    failure (``phase_failed``) on the TYPED ``error_kind`` — never a text
    match on the message (#1019). The cause field is the one the producer
    itself fills on a failed read, and the rest of the record is preserved:
    a cut erases nothing a downstream reader expects to find.
    """
    record = _read_record(state, capability)
    if record is None:
        return
    payload = dict(record)
    payload["status"] = "timeout" if error_kind == "timeout" else "phase_failed"
    payload[_PHASE_FAILED_CAUSE_FIELDS[capability]] = (
        str(error).strip() or "phase failed at executor level"
    )
    _write_record(state, capability, payload)


def _record_phase_failed_cross_passage(state: Any, error_kind: str = "") -> None:
    """#3683 — a cut consistency check names the cut in its own vocabulary.

    The record keeps ``status: "unreachable"`` — the check decided nothing,
    which is exactly what the note already says — and its ``reason`` becomes
    a closed key the note's clause table (#3488) translates into reader
    words. The executor's message stays in ``state.errors`` (#1608); it is
    NOT copied here, because ``reason`` is a machine-readable key the
    #3488 AST guard walks, and a free-form message would have no clause.
    """
    record = _read_record(state, "cross_passage_consistency")
    if record is None:
        return
    payload = dict(record)
    payload["reason"] = (
        "phase_budget_exceeded" if error_kind == "timeout" else "phase_failed"
    )
    _write_record(state, "cross_passage_consistency", payload)


def _record_phase_failed_status(
    state: Any, capability: str, error: str, error_kind: str = ""
) -> None:
    """#3087 — executor-level failure → the absence ledger (the missing writer).

    Measured on three paid one-document passes: ``belief_revision`` timed out
    at its 180 s budget, the only trace was ``state.errors``, and the report
    said two lost angles when three were. The ledger's five state writers run
    only on COMPLETED phases, so an axis that dies at executor level —
    timeout, exception, unwired invoke — left no ledger entry whatever the
    axis. This is the father: ONE write called from the executor's single
    failure sink (``workflow_dsl._store_phase_result``), covering every
    failure sense. The reason is the phase-error message the executor already
    built (#1608) — never a parse of ``state.errors``.

    Status ``phase_failed`` discriminates from the translation-side statuses
    (``translator_failed``…): the axis never reached its handler. Degraded is
    ``True`` — the axis contributed nothing to the run. No-op for a capability
    outside the label map (the table decides, not this function) and on
    states that predate ``add_structured_arg_status`` (defensive).

    #3658 item 42: ``first_reading`` is not a structured-arg axis but has the
    same defect shape — its record kept the ``no_llm`` default — so the same
    sink carries it, through ``_record_phase_failed_reading`` and the typed
    ``error_kind``.

    #3683: the four persona / check records join the same sink, each in its
    own vocabulary (``_PHASE_FAILED_CAUSE_FIELDS`` for the three personas,
    the cross-passage check's closed reason keys). A capability outside the
    table still writes nothing: the table decides, never this function.
    """
    if capability == "first_reading":
        _record_phase_failed_reading(state, error, error_kind)
        return
    if capability in _PHASE_FAILED_CAUSE_FIELDS:
        _record_phase_failed_persona(state, capability, error, error_kind)
        return
    if capability == "cross_passage_consistency":
        _record_phase_failed_cross_passage(state, error_kind)
        return
    if capability not in _absence_ledger_axes():
        return
    recorder = getattr(state, "add_structured_arg_status", None)
    if not callable(recorder):
        return
    reason = str(error).strip() or "phase failed at executor level"
    recorder(capability, "phase_failed", True, reason, 0)


__all__ = [
    "_write_quality_to_state",
    "_write_counter_argument_to_state",
    "_write_jtms_to_state",
    "_write_atms_to_state",
    "_write_debate_to_state",
    "_write_governance_to_state",
    "_write_camembert_to_state",
    "_write_hierarchical_fallacy_to_state",
    "_write_semantic_index_to_state",
    "_write_speech_to_state",
    "_write_ranking_to_state",
    "_write_aspic_to_state",
    "_write_belief_revision_to_state",
    "_write_dialogue_to_state",
    "_write_probabilistic_to_state",
    "_write_bipolar_to_state",
    "_write_aba_to_state",
    "_write_adf_to_state",
    "_write_fact_extraction_to_state",
    "_write_propositional_to_state",
    "_write_fol_to_state",
    "_write_modal_to_state",
    "_write_nl_to_logic_to_state",
    "_write_dung_extensions_to_state",
    "_write_formal_synthesis_to_state",
    "_write_dl_to_state",
    "_write_cl_to_state",
    "_write_sat_to_state",
    "_write_setaf_to_state",
    "_write_weighted_to_state",
    "_write_social_to_state",
    "_write_eaf_to_state",
    "_write_delp_to_state",
    "_write_qbf_to_state",
    "_write_collaborative_analysis_to_state",
    "_write_narrative_synthesis_to_state",
    "_write_external_fol_solver_to_state",
    "_write_external_modal_solver_to_state",
    "_write_stakes_to_state",
    "CAPABILITY_STATE_WRITERS",
]


def _write_quality_to_state(output: Any, state: Any, ctx: dict[str, Any]) -> None:
    """Write quality evaluator results to UnifiedAnalysisState."""
    if not output or not isinstance(output, dict):
        return

    # New format: per-argument scores
    per_arg = output.get("per_argument_scores", {})
    if isinstance(per_arg, dict) and per_arg:
        for arg_id, result in per_arg.items():
            if not isinstance(result, dict):
                continue
            scores = result.get("scores_par_vertu", {})
            if not isinstance(scores, dict):
                scores = {}
            overall = result.get("note_finale", 0.0)
            llm_assessment = result.get("llm_assessment")  # (#290)
            # #3133: the #289 record rides the evaluator result; dropping it
            # here left a penalised ``overall`` in the state with nothing
            # saying so, and the convergence read the penalty as a second,
            # "independent" low-quality witness of the same fallacy.
            fallacy_penalty = result.get("fallacy_penalty")
            if isinstance(overall, (int, float)) and (scores or overall > 0):
                resolved = _resolve_target_arg_id(state, str(arg_id))
                state.add_quality_score(
                    str(arg_id),
                    scores,
                    float(overall),
                    llm_assessment=llm_assessment,
                    resolved_arg_id=resolved,
                    fallacy_penalty=fallacy_penalty,
                )
        return

    # Legacy format: single evaluation
    arg_id = ctx.get("current_arg_id", "arg_input")
    scores = output.get("scores_par_vertu", {})
    if not scores:
        scores = {
            k: v
            for k, v in output.items()
            if k
            not in (
                "note_finale",
                "note_moyenne",
                "scores_par_vertu",
                "rapport_detaille",
                "per_argument_scores",
                "aggregate_score",
                "arguments_evaluated",
            )
            and isinstance(v, (int, float))
        }
    overall = output.get("note_finale", 0.0)
    if isinstance(overall, (int, float)) and (scores or overall > 0):
        resolved = _resolve_target_arg_id(state, arg_id)
        state.add_quality_score(
            arg_id, scores, float(overall), resolved_arg_id=resolved
        )


def _identified_arguments(state: Any) -> Dict[str, Any]:
    """The state's identified arguments, or ``{}`` on states that carry none.

    Shared by both fallacy-target resolvers (#1633 site 3). The conversational
    lane also runs against states exposing only ``add_identified_fallacy``
    (PhaseScopedState and friends), which have no ``identified_arguments`` at
    all — reaching for it directly there raises, and the harness's outer
    ``except`` turns that into a silent "no fallacies registered".
    """
    args = getattr(state, "identified_arguments", None)
    return args if isinstance(args, dict) else {}


def _anchored_unit_ids(state: Any) -> frozenset[str]:
    """#3518 — the anchored units' ids, through the ONE producer in
    ``selection`` (lazy: the import would cycle at module load). Deterministic
    from the state, so re-deriving it per resolution is safe; ``frozenset()``
    on any state the reading never ran on."""
    try:
        from argumentation_analysis.orchestration.selection import anchored_unit_ids

        return anchored_unit_ids(state)
    except Exception:  # noqa: BLE001 — a state the producer cannot read
        # carries no anchored unit; the guard then falls back to the
        # extracted ids alone, the pre-#3518 answer.
        return frozenset()


def _resolve_target_arg_id(state: Any, target_text: str) -> Optional[str]:
    """Resolve target text to an arg_id from identified_arguments.

    Checks exact ID match first, then text-based matching.

    #2968: the SUBSTRING branch requires a needle that is LONG (≥ 20 chars)
    and UNIQUE across the identified arguments. The old unconstrained
    substring let a one-character echo ("1" — the number the counter prompt
    used to ask for) resolve to the first description containing a "1": 27
    of 48 counters on the measured run pointed at a wrong unit. A short or
    ambiguous needle resolves to None — the caller must not guess (#1019).
    The long-unique case stays: wide-net fallacy payloads carry no id and a
    ``problematic_quote`` quoted from one argument grounds the link (#1167
    D1a). An EXACT text equality is an identification, not a guess — it is
    never length-gated (a producer naming the unit's full text links it
    however short that text is; #2968 rework, explicit-target witness).
    """
    if not target_text:
        return None
    arguments = _identified_arguments(state)
    # Direct ID match
    if target_text in arguments:
        return str(target_text)
    # Exact text equality — unambiguous identification, no length gate
    exact = [
        str(arg_id)
        for arg_id, desc in arguments.items()
        if desc and target_text == desc
    ]
    if len(exact) == 1:
        return exact[0]
    # Substring/containment — unique and long only (#2968)
    needle = target_text.strip()
    if len(needle) < 20:
        return None
    matches = [
        str(arg_id)
        for arg_id, desc in arguments.items()
        if desc and (desc[:60] in target_text or target_text in desc)
    ]
    return matches[0] if len(matches) == 1 else None


def resolve_fallacy_placement(
    state: Any,
    fallacy: Dict[str, Any],
    justification: str = "",
) -> JustifiedPlacement:
    """Which argument a fallacy record attacks, and what its own words place.

    Single resolution used by **both** lanes that register fallacies into state
    (#1633 site 3). It used to exist only here, in the pipeline writer; the
    conversational lane carried a one-line ``source_arg_id or
    target_argument_id`` that inverted the precedence and skipped the
    membership guard, so the two lanes assigned *different* targets to the same
    payload and produced different ASPIC survivor/defeated partitions.

    Resolution order (D1a #1167 — surface what the per-argument descent already
    grounded, do NOT invent a link):

    1. ``target_argument_id`` — an explicit arg_id carried by the plugin. It
       states which argument is *attacked*, so it outranks the id of whatever
       argument happened to be under analysis.
    2. ``source_arg_id`` — set by the per-argument harness to the arg_id the
       descent analyzed this fallacy against, **only when it names a real
       argument**. The wide-net whole-text pass stamps the sentinel
       ``"whole_text"`` here; accepting it would store a dangling reference
       that matches no argument and silently undermines nothing.
    3. the argument the detector words (``target_argument``), by its text.
    4. #4284 — the place in the document of the passage the DETECTOR gives:
       the one argument whose recorded span holds it is the target. Our own
       wording of the arguments is often in another language than the
       document's, so no text match can see this. Held by none or by two,
       the text-match fallbacks (``problematic_quote`` / ``explanation``) are
       still read; without one, the detection keeps its passage and no target.
    5. #4284 — the fragments the JUSTIFICATION itself quotes. A passage of
       twenty characters or more that the document carries exactly once
       (the rule of #2968) is a passage the detector saw. A target is set
       only when EVERY located passage falls in the SAME argument; two
       candidates mean no target (#1019). The passage is kept either way,
       and the reason the target stays empty travels with it.
    6. #4284 — the passage the detector was READING when it confirmed
       (``examined_passage``), when nothing above gives one. It never sets a
       target: it says where the detector was looking, and the fault may
       stand just beside.

    ``justification`` is the text the record will CARRY (the caller knows
    it; the record's own words may carry the run's tags). It is read only
    by step 5 — the other steps read the payload.

    Returns an empty placement when nothing resolves — the caller must not
    guess (#1019).
    """
    target_arg_id = fallacy.get("target_argument_id")
    if not target_arg_id:
        source_arg_id = str(fallacy.get("source_arg_id") or "")
        # #3518 — the membership guard admits the anchored units the first
        # reading supplied (``reading_N``): a finding the descent grounded on
        # one names a real argument the state carries through its move — a
        # guard that rejected it would lose the finding in silence (#1019).
        # The ids re-derive through the ONE producer, deterministic from the
        # state; the sentinel rule below keeps excluding "whole_text".
        if source_arg_id and (
            source_arg_id in _identified_arguments(state)
            or source_arg_id in _anchored_unit_ids(state)
        ):
            target_arg_id = source_arg_id
    if not target_arg_id:
        target_arg_id = _resolve_target_arg_id(
            state, fallacy.get("target_argument", "")
        )
    if target_arg_id:
        return JustifiedPlacement(target_arg_id=target_arg_id)
    # #4284 — the document the arguments are spans of, before any match of text.
    given_quote = str(fallacy.get("problematic_quote") or "")
    given = passage_in_document(state, given_quote)
    if given is not None and len(given.owners) == 1:
        return JustifiedPlacement(target_arg_id=given.owners[0])
    for key in ("problematic_quote", "explanation"):
        target_arg_id = _resolve_target_arg_id(state, fallacy.get(key, ""))
        if target_arg_id:
            return JustifiedPlacement(target_arg_id=target_arg_id)
    if given is not None:
        return JustifiedPlacement(
            reason=(
                UNATTACHED_REASON_SPREAD if given.owners else UNATTACHED_REASON_OUTSIDE
            )
        )
    text = justification or str(
        fallacy.get("justification") or fallacy.get("explanation") or ""
    )
    placement = place_from_justification(
        state,
        text,
        given_quote=given_quote,
    )
    if placement.passages:
        placement.passage_origin = PASSAGE_ORIGIN_JUSTIFICATION
        return placement
    examined = (
        None
        if quotation_of_document(state, given_quote)
        else passage_in_document(state, fallacy.get("examined_passage"))
    )
    if examined is not None:
        placement.passages = [examined]
        placement.passage_origin = PASSAGE_ORIGIN_EXAMINED
        placement.reason = UNATTACHED_REASON_NO_TARGET
    return placement


def resolve_fallacy_target_arg_id(state: Any, fallacy: Dict[str, Any]) -> Optional[str]:
    """Which identified argument a fallacy record attacks — the target
    alone. The full placement (the passage the justification quotes, the
    reason a target stays empty) is ``resolve_fallacy_placement``."""
    return resolve_fallacy_placement(state, fallacy).target_arg_id


# Score of a counter-argument that reached the state without an evaluation,
# keyed by the ``ArgumentStrength`` values the LLM prompt offers (#2344).
_COUNTER_STRENGTH_SCORE = {"weak": 0.3, "moderate": 0.6, "strong": 0.9, "decisive": 1.0}

# #3391 — the model's register reason is capped before it enters a trace line:
# the same bounded-render rule every other writer applies to free text.
# #3948 — one constant, one home: the per-unit walks' branch outcomes take
# the same cap, so the trace line and that record cannot drift apart.
_REGISTER_REASON_CAP = WALK_REASON_CAP


def _write_counter_argument_to_state(
    output: Any, state: Any, ctx: dict[str, Any]
) -> None:
    """Write counter-argument results to UnifiedAnalysisState."""
    if not output or not isinstance(output, dict):
        return
    strength_map = _COUNTER_STRENGTH_SCORE

    # Write ALL LLM-generated counter-arguments
    llm_cas = output.get("llm_counter_arguments", [])
    if isinstance(llm_cas, list) and llm_cas:
        for llm_ca in llm_cas:
            if not isinstance(llm_ca, dict) or not llm_ca.get("counter_argument"):
                continue
            # #2968: the identity is the VALIDATED id the producer stamped
            # (offered by the batch, echoed back). The free-text echo resolves
            # nothing — no substring, no first-match.
            arg_id = llm_ca.get("target_unit_id")
            if not (isinstance(arg_id, str) and arg_id in _identified_arguments(state)):
                arg_id = None
                unresolved = llm_ca.get("target_unresolved_reason") or (
                    "target id absent from the run's identified arguments"
                )
            else:
                unresolved = None
            target = str(
                llm_ca.get("target_text") or llm_ca.get("target_argument", "")
            )[:200]
            counter_text = str(llm_ca.get("counter_argument", ""))
            strategy_name = str(llm_ca.get("strategy_used", "unknown"))
            # (#294) Use evaluation score if available, else fallback to strength map
            score: Optional[float]
            evaluation = llm_ca.get("evaluation", {})
            if isinstance(evaluation, dict) and "overall_score" in evaluation:
                score = float(evaluation["overall_score"])
            elif isinstance(evaluation, dict) and evaluation.get("not_scored"):
                # #4279 — the evaluator ran and gave no mark: the key
                # designated no passage. None is stored; the model's own
                # declared strength does not stand in for a mark.
                score = None
            else:
                score = strength_map.get(str(llm_ca.get("strength", "")).lower(), 0.5)
            # G6 (#1180): persist the validation verdict (ValidationResult shape)
            # when the evaluator populated it. Surface-only — absent if the
            # evaluator did not run (no fabrication).
            validation = llm_ca.get("validation")
            if not isinstance(validation, dict):
                validation = None
            # #1649 — the component rides the state entry when the producer
            # stamped one (canonical trio; anything else stays absent).
            component = llm_ca.get("attacked_component")
            if not (
                isinstance(component, str)
                and component.strip().lower() in ("premise", "inference", "conclusion")
            ):
                component = None
            # #4176 — the reply verdict, only on the counters that were asked.
            reply = {
                key: llm_ca[key]
                for key in (
                    "document_reply",
                    "document_reply_quote",
                    "document_reply_span",
                    "document_reply_reason",
                )
                if key in llm_ca
            }
            state.add_counter_argument(
                target,
                counter_text,
                strategy_name,
                score,
                target_arg_id=arg_id,
                validation=validation,
                target_unresolved_reason=unresolved,
                attacked_component=component,
                **(
                    {"source_fallacy_id": llm_ca["source_fallacy_id"]}
                    if isinstance(llm_ca.get("source_fallacy_id"), str)
                    and llm_ca["source_fallacy_id"]
                    else {}
                ),
                **({"document_reply": reply} if reply else {}),
                **(
                    {"objection_aim": llm_ca["objection_aim"]}
                    if isinstance(llm_ca.get("objection_aim"), str)
                    else {}
                ),
                **(
                    # #4288 — the fact the objection says it relies on, outside
                    # the text it answers. A string is kept as it was written
                    # (an empty one says it relies on none); anything else is
                    # not said, and the state records no key at all.
                    {"outside_fact": llm_ca["outside_fact"]}
                    if isinstance(llm_ca.get("outside_fact"), str)
                    else {}
                ),
            )
        return

    # Backward compat: single LLM counter-argument
    llm_ca = output.get("llm_counter_argument")
    if isinstance(llm_ca, dict) and llm_ca.get("counter_argument"):
        # #2968: same validated-id rule as the list branch
        arg_id = llm_ca.get("target_unit_id")
        if not (isinstance(arg_id, str) and arg_id in _identified_arguments(state)):
            arg_id = None
            unresolved = llm_ca.get("target_unresolved_reason") or (
                "target id absent from the run's identified arguments"
            )
        else:
            unresolved = None
        target = str(llm_ca.get("target_text") or llm_ca.get("target_argument", ""))[
            :200
        ]
        counter_text = str(llm_ca.get("counter_argument", ""))
        strategy_name = str(llm_ca.get("strategy_used", "unknown"))
        score = strength_map.get(str(llm_ca.get("strength", "")).lower(), 0.5)
        validation = llm_ca.get("validation")
        if not isinstance(validation, dict):
            validation = None
        # #1649 — same canonical-trio rule as the list branch.
        component = llm_ca.get("attacked_component")
        if not (
            isinstance(component, str)
            and component.strip().lower() in ("premise", "inference", "conclusion")
        ):
            component = None
        state.add_counter_argument(
            target,
            counter_text,
            strategy_name,
            score,
            target_arg_id=arg_id,
            validation=validation,
            target_unresolved_reason=unresolved,
            attacked_component=component,
        )
        return

    # Fallback to heuristic plugin output
    parsed = output.get("parsed_argument", {})
    strategy = output.get("suggested_strategy", {})
    if not isinstance(parsed, dict):
        parsed = {}
    if not isinstance(strategy, dict):
        strategy = {}
    original = str(parsed.get("premise", ctx.get("input_data", "")))[:200]
    strategy_name = str(strategy.get("strategy_name", "unknown"))
    score = strategy.get("confidence", 0.0)
    if not isinstance(score, (int, float)):
        score = 0.0
    arg_id = _resolve_target_arg_id(state, original)
    state.add_counter_argument(
        original, strategy_name, strategy_name, float(score), target_arg_id=arg_id
    )


def _write_jtms_to_state(output: Any, state: Any, ctx: dict[str, Any]) -> None:
    """Write JTMS results to UnifiedAnalysisState."""
    if not output or not isinstance(output, dict):
        return
    beliefs = output.get("beliefs", {})
    if not isinstance(beliefs, dict):
        return
    for name, belief_data in beliefs.items():
        if isinstance(belief_data, dict):
            valid = belief_data.get("valid")
            justifications = belief_data.get("justifications", [])
        else:
            # Legacy format: belief_data is a string like "True"/"False"/"None"
            valid_str = str(belief_data)
            valid = (
                True
                if valid_str == "True"
                else (False if valid_str == "False" else None)
            )
            justifications = []
        if not isinstance(justifications, list):
            justifications = []
        state.add_jtms_belief(str(name), valid, justifications=justifications)
    # Store retraction cascade chains (#350)
    retraction_chain = output.get("retraction_chain", [])
    if isinstance(retraction_chain, list):
        state.jtms_retraction_chain = retraction_chain
    # #3547 — counterfactual withdrawals (measured on a copy; the beliefs
    # above are the session's own, untouched by the pass).
    withdrawals = output.get("counterfactual_withdrawals", [])
    if isinstance(withdrawals, list):
        state.jtms_counterfactual_withdrawals = withdrawals
    # #3917 — the ranks in the phase's list of the fallacies the JTMS step
    # applied. Absent (a state recorded before this key) stays empty: the
    # free replay then refuses the head line by name, instead of re-deriving
    # it from the state dict's insertion order (measured wrong on c25 d8).
    applied_indexes = output.get("applied_fallacy_indexes")
    if isinstance(applied_indexes, list):
        state.jtms_applied_fallacy_indexes = [
            index
            for index in applied_indexes
            if isinstance(index, int) and not isinstance(index, bool)
        ]


def _write_atms_to_state(output: Any, state: Any, ctx: dict[str, Any]) -> None:
    """Write ATMS assumption-based reasoning results to UnifiedAnalysisState (#292).

    Stores each node's environment info as a JTMS belief for compatibility.
    Also stores multi-context hypotheses in state.atms_contexts (#349).
    """
    if not output or not isinstance(output, dict):
        return
    environments = output.get("environments", {})
    if not isinstance(environments, dict):
        return
    for name, env_data in environments.items():
        if not isinstance(env_data, dict):
            continue
        is_assumption = env_data.get("is_assumption", False)
        env_list = env_data.get("environments", [])
        # For ATMS, "valid" = has at least one consistent environment
        valid = len(env_list) > 0
        justifications = [f"assumption_env:{sorted(e)}" for e in env_list[:5]]
        state.add_jtms_belief(f"ATMS:{name}", valid, justifications=justifications)
    # Store summary metadata
    state.add_jtms_belief(
        "ATMS:summary",
        True,
        justifications=[
            f"assumptions={output.get('assumption_count', 0)}",
            f"nodes={output.get('node_count', 0)}",
            f"consistent_derivations={len(output.get('consistent_derivations', []))}",
            f"contradictions={'yes' if output.get('has_contradictions') else 'no'}",
        ],
    )
    # Store multi-context hypotheses (#349)
    atms_contexts = output.get("atms_contexts", [])
    if isinstance(atms_contexts, list):
        state.atms_contexts = atms_contexts


def _write_debate_to_state(output: Any, state: Any, ctx: dict[str, Any]) -> None:
    """Write debate analysis results to UnifiedAnalysisState."""
    if not output or not isinstance(output, dict):
        return
    topic = str(ctx.get("input_data", ""))[:100]
    winner = output.get("winner")
    # Build exchanges from LLM debate assessment if available
    exchanges = []
    llm_debate = output.get("llm_debate_assessment")
    if isinstance(llm_debate, dict):
        key_exchanges = llm_debate.get("key_exchanges", [])
        if isinstance(key_exchanges, list):
            # G8 (#1184): scheme-ground each exchange. The prompt contract
            # (#2135, debate_material.py) emits agent_a_point/agent_b_rebuttal;
            # we store them as point/rebuttal — the stored-layer names the Act II
            # reader consumes. #4431: the id of the debated argument travels
            # with them, when the debate gave it.
            # We attach a deterministic Walton-scheme classification (fail-loud:
            # no match → scheme stays None, never fabricated #1019). The
            # debatable claim is the POINT (what Agent A defends) — that is
            # what the scheme classifies.
            try:
                from argumentation_analysis.agents.core.debate.argumentation_schemes import (
                    classify_scheme,
                )
            except ImportError:
                classify_scheme = None  # type: ignore[assignment]
            for ex in key_exchanges:
                if isinstance(ex, dict):
                    # A null half is an empty text, exactly like a missing one:
                    # str(None) would store the four letters "None", which then
                    # reads as an argument (#4341).
                    raw_point = ex.get("agent_a_point", "")
                    raw_rebuttal = ex.get("agent_b_rebuttal", "")
                    point = "" if raw_point is None else str(raw_point)
                    rebuttal = "" if raw_rebuttal is None else str(raw_rebuttal)
                    entry: dict[str, Any] = {"point": point, "rebuttal": rebuttal}
                    unit_id = ex.get("argument_id")
                    if isinstance(unit_id, str) and unit_id.strip():
                        entry["argument_id"] = unit_id.strip()
                    if classify_scheme is not None:
                        scheme = classify_scheme(point or rebuttal)
                        if scheme is not None:
                            entry["scheme"] = scheme.label
                            entry["scheme_key"] = scheme.key
                            entry["critical_question"] = (
                                scheme.critical_questions[0]
                                if scheme.critical_questions
                                else ""
                            )
                    exchanges.append(entry)
    state.add_debate_transcript(
        topic=topic,
        exchanges=exchanges,
        winner=str(winner) if winner is not None else None,
    )


def _write_governance_to_state(output: Any, state: Any, ctx: dict[str, Any]) -> None:
    """Write governance results to UnifiedAnalysisState."""
    if not output or not isinstance(output, dict):
        return

    # #3394 — imported here, not at module level: the category lives with the
    # governance methods (which pull numpy for the stochastic protocols this
    # module only needs to SKIP), and this module's import surface stays the
    # light one the invoke layer loads early.
    from argumentation_analysis.agents.core.governance.governance_methods import (
        CONSENSUS_PROTOCOLS,
    )

    llm_gov = output.get("llm_governance_assessment", {})
    if not isinstance(llm_gov, dict):
        llm_gov = {}

    # #2969: the record keeps its populations apart. ``scores`` carries the
    # VOTE's option scores only; the LLM's stakeholder influences (labels
    # the model invented, not units) are a separate field. Measured on
    # doc_A, one dict mixed the two and the readers could not tell a party
    # label from a ranked unit.
    scores: dict[str, Any] = {}
    stakeholder_scores: dict[str, float] = {}
    stakeholders = llm_gov.get("stakeholder_analysis", [])
    if isinstance(stakeholders, list):
        for s in stakeholders:
            if isinstance(s, dict):
                agent = str(s.get("agent", "unknown"))
                influence = float(s.get("influence", 0.0))
                stakeholder_scores[agent] = influence

    has_conflicts = bool(output.get("conflicts"))
    has_llm = bool(llm_gov)
    # #2969 — a genuine vote is a real population: on main, a vote-only
    # output (no stakeholders, no LLM) survived only through the
    # available_methods-as-scores fallback, so removing that fallback without
    # counting the vote would drop #294's auto-triggered records entirely.
    vote_result = output.get("vote_result", {})
    has_vote = isinstance(vote_result, dict) and bool(vote_result.get("winner"))
    if not stakeholder_scores and not has_conflicts and not has_llm and not has_vote:
        return

    recommended = output.get("recommended_method") or llm_gov.get(
        "recommended_method", "majority"
    )
    method_provenance = (
        "llm_recommendation"
        if output.get("recommended_method") or llm_gov.get("recommended_method")
        else "default"
    )

    # Determine winner from vote result, LLM assessment, or conflict
    # resolution — #2969: the branch taken is the winner's provenance, and
    # a divergent vote keeps ALL distinct winners instead of erasing the
    # divergence behind one.
    winner = "N/A"
    winner_provenance = "unresolved"
    winners: list[str] = []
    # #3001 (a′, R1079) — the GE-4 support population: how many deciding
    # methods chose each option (tallied from ``winners_per_method``), how
    # many methods decided, and the tier that decided (#2300). The R1077
    # census measured this population was dropped before the record, so
    # "11/12" and "the plurality fallback tier only" read identically.
    support_by_option: dict[str, int] = {}
    # #3394 cycle 2 — the NAMES behind the counts: which deciding methods
    # chose each option (the inversion of ``winners_per_method``). The cycle-0
    # renders said « à l'unanimité des méthodes » without naming one method;
    # a reader could not tell which vote had run. Absent when ``wpm`` is.
    methods_by_option: dict[str, list[str]] = {}
    n_methods_decided: int | None = None
    winner_basis: str | None = None
    # #3394 (tranche R1145) — the two consensus protocols' own verdicts,
    # NAMED APART from the vote's support: they do not enter
    # ``support_by_option``/``methods_by_option`` (the band counts scrutins),
    # and the render names them as protocols (« plus deux protocoles de
    # consensus »), never as voting methods. Read from the verdict, never
    # recomputed here — the writer states what the aggregate measured.
    consensus_protocols: dict[str, str] = {}
    # #2850 R1107 — the population the vote was decided over (k of N + the
    # unit ids). Stored only when the verdict carried it (honest absence):
    # the winner is a member of it, and the conflict's own population is a
    # DIFFERENT set, recorded apart.
    vote_population: dict[str, Any] | None = None
    # #3386 — the coalition play's structure and the declared profile's
    # pivot, stored only when the verdict carried them (honest absence: a
    # vote whose negotiation changed nothing carries neither).
    coalition: dict[str, Any] | None = None
    manipulability: dict[str, Any] | None = None
    # #3386 (re-scope of 13/11) — the PLAYERS' play (electors from the
    # strategist's read, voting the framings): annex by measurement —
    # recorded never rendered. Same honest absence.
    players_play: dict[str, Any] | None = None
    if isinstance(vote_result, dict) and vote_result.get("winner"):
        winner = str(vote_result["winner"])
        winner_provenance = "vote_aggregate"
        # #3001 — the former ``copeland_scores`` read is GONE (measured:
        # ``output["vote_result"]`` has ONE production writer,
        # invoke_callables.py:2705-2710, which never sets that key; the
        # plugin path governance_plugin.py:153 answers the LLM agent, it
        # does not feed the writer). Scoped on purpose (cross-review
        # #3006): ``social_choice_vote``'s copeland branch DOES return
        # that key, as a JSON tool result in the agent loop — a different
        # surface that never meets the aggregated ``vote_result``. The
        # exact claim is "the producer that writes
        # ``output["vote_result"]`` never sets this key", not "the repo
        # never produces it". ``scores`` keeps its honest shape:
        # no option scores recorded on a GE-4 vote.
        verdict = vote_result.get("results", {})
        if isinstance(verdict, dict):
            distinct = verdict.get("distinct_winners", [])
            if verdict.get("inter_method_disagreement") and isinstance(distinct, list):
                winners = [str(w) for w in distinct if w]
            wpm = verdict.get("winners_per_method")
            if isinstance(wpm, dict):
                for name, chosen in wpm.items():
                    # #3394 — the support population is the scrutins: a
                    # consensus protocol's verdict is not a vote's support
                    # and must not sit in the named list (« Raft parmi les
                    # méthodes de vote » was the defect).
                    if name in CONSENSUS_PROTOCOLS:
                        continue
                    if chosen:
                        key = str(chosen)
                        support_by_option[key] = support_by_option.get(key, 0) + 1
                        methods_by_option.setdefault(key, []).append(str(name))
            raw_protocols = verdict.get("consensus_protocols")
            if isinstance(raw_protocols, dict):
                consensus_protocols = {
                    str(k): str(v) for k, v in raw_protocols.items() if v
                }
            n_decided = verdict.get("n_methods_decided")
            if isinstance(n_decided, int) and n_decided > 0:
                n_methods_decided = n_decided
            basis = verdict.get("winner_basis")
            if isinstance(basis, str) and basis.strip():
                winner_basis = basis.strip()
            # #2850 R1107 — the population the vote decided over (k of N +
            # ids). Read from the verdict, never recomputed here: a writer
            # that re-derived it would state a population it did not see.
            population = verdict.get("vote_population")
            if isinstance(population, dict) and population.get("unit_ids"):
                vote_population = dict(population)
            # #3386 — the coalition play's measured structure + the declared
            # profile's pivot (read from the verdict, never recomputed: the
            # writer states what the vote measured, not its own derivation).
            raw_coalition = verdict.get("coalition")
            if isinstance(raw_coalition, dict) and raw_coalition:
                coalition = dict(raw_coalition)
            raw_manip = verdict.get("manipulability")
            if isinstance(raw_manip, dict) and raw_manip:
                manipulability = dict(raw_manip)
            # #3386 (re-scope of 13/11) — the players' play, same read-only
            # rule: the writer states what the vote measured.
            raw_players_play = verdict.get("players_play")
            if isinstance(raw_players_play, dict) and raw_players_play:
                players_play = dict(raw_players_play)
    elif llm_gov.get("recommended_resolution"):
        winner = str(llm_gov["recommended_resolution"])
        winner_provenance = "llm_resolution"
    elif output.get("resolutions"):
        resolutions = output["resolutions"]
        if isinstance(resolutions, list) and resolutions:
            winner = str(resolutions[0].get("resolution_type", "N/A"))
            winner_provenance = "conflict_resolution"

    if not (isinstance(vote_result, dict) and vote_result.get("winner")):
        # #3386 follow-up (14/11) — the players' play is recorded on the
        # verdict EVEN when the virtue vote is degraded: the electors are
        # the document's players, and their rankings do not depend on the
        # quality profile's derivability (invoke_callables sets the key
        # after the degraded branch, unconditionally). The annex was read
        # only through ``vote_result["results"]`` — built outside degraded
        # only — so a degraded virtue profile with two full-ranking players
        # dropped a play that existed. The DECISION fields above stay
        # honest-absent: no vote decided anything here.
        degraded_verdict = output.get("governance_verdict")
        if isinstance(degraded_verdict, dict):
            raw_players_play = degraded_verdict.get("players_play")
            if isinstance(raw_players_play, dict) and raw_players_play:
                players_play = dict(raw_players_play)

    # Track E #1281 introduced ``extraction_method``; GE-4 #1462 emptied its
    # original meaning. It now records only whether an LLM assessment ran on the
    # METHOD recommendation ("llm" | "heuristic") — it is not the verdict's
    # origin: the genuine verdict is the formal vote aggregation, and the LLM is
    # at most a prior on the method. The origin travels in
    # ``winner_provenance``/``method_provenance`` below; framing a verdict on
    # this field is the defect #2965/#3002 repaired.
    # Producer: _invoke_governance, invoke_callables.py:2718.
    extraction_method = output.get("extraction_method")
    if not isinstance(extraction_method, str):
        extraction_method = None

    state.add_governance_decision(
        method=str(recommended),
        winner=winner,
        scores=scores,
        extraction_method=extraction_method,
        winners=winners,
        stakeholder_scores=stakeholder_scores,
        winner_provenance=winner_provenance,
        method_provenance=method_provenance,
        # #3001 — the vote's support population, stored only when the
        # verdict carried it (honest absence for a bare vote_result).
        support_by_option=support_by_option or None,
        # #3394 cycle 2 — the methods' names beside their counts.
        methods_by_option=methods_by_option or None,
        n_methods_decided=n_methods_decided,
        winner_basis=winner_basis,
        # #3394 (tranche R1145) — the two consensus protocols, named apart.
        consensus_protocols=consensus_protocols or None,
        # #2850 R1107 — the vote's own population, apart from the conflict's.
        vote_population=vote_population,
        # #3386 — the coalition play's measured structure + pivot, read
        # from the verdict above (honest absence when the play produced none).
        coalition=coalition,
        manipulability=manipulability,
        # #3386 (re-scope of 13/11) — the players' play, annex.
        players_play=players_play,
    )


def _write_camembert_to_state(output: Any, state: Any, ctx: dict[str, Any]) -> None:
    """Write self-hosted neural fallacy results to UnifiedAnalysisState.

    #2130 (R1070 measure): the producer — ``_invoke_camembert_fallacy`` —
    emits ``detected_fallacies``, a dict keyed by fallacy type whose values
    carry ``source``/``confidence``/``description``. This writer used to read
    ``detections``, a list no producer ever emitted, so even a working
    service with a valid key wrote nothing to the state. One shape, read
    once: the producer's, with no try-both-keys fallback.
    """
    if not output or not isinstance(output, dict):
        return
    configured_model = output.get("configured_model")
    state.neural_configured_model = (
        configured_model
        if isinstance(configured_model, str) and configured_model
        else None
    )
    if output.get("status"):
        state.neural_phase_status = str(output["status"])
    elif output.get("error"):
        state.neural_phase_status = "unavailable"
    elif output.get("extraction_method") == "widenet_timeout_camembert":
        state.neural_phase_status = "timeout"
    elif output.get("degraded"):
        state.neural_phase_status = "degraded"
    else:
        state.neural_phase_status = "ran"
    events = output.get("finish_reason_events")
    counts = output.get("finish_reason_counts")
    if isinstance(events, list) and isinstance(counts, dict):
        state.neural_finish_reason_events = events
        state.neural_finish_reason_counts = counts
    detected = output.get("detected_fallacies")
    if not isinstance(detected, dict):
        return
    for fallacy_type, info in detected.items():
        if not isinstance(info, dict):
            continue
        # #3029 — same rule as every other lane: ``fallacy_measured_fields``.
        # Garbage from the LLM is not a measurement, and a bool is not a
        # confidence (#3015); the writer no longer fabricates 0.5, it stores
        # None so the render says « non mesurée ».
        confidence, _quote = fallacy_measured_fields(info)
        state.add_neural_fallacy_score(
            # One-shot detection runs on the whole text: the producer names
            # no segment, and an invented one would be corpus-shaped matter
            # the sanitizer then has to drop anyway (#1019).
            text_segment="",
            label=str(fallacy_type),
            confidence=confidence,
            detector=str(info.get("source", "self_hosted_llm")),
            # #3054 — the note travels when the producer emitted one; the
            # neural one-shot producer does not today, and an empty string
            # invents no reason (#1019).
            confidence_note=str(info.get("confidence_note") or ""),
        )


# ``fallacy_measured_fields`` is imported at the top from its canonical home
# (``plugins.identification_models``, #3029 — the plugin layer cannot import
# orchestration, so the rule lives one layer down where both can reach it).
# The name stays re-exported here: the conversational lane imports it from
# this module (conversational_orchestrator.py), and one import site moving
# must not break the other.


def _write_hierarchical_fallacy_to_state(
    output: Any, state: Any, ctx: dict[str, Any]
) -> None:
    """Write hierarchical taxonomy-guided fallacy results to UnifiedAnalysisState."""
    if not output or not isinstance(output, dict):
        return
    fallacies = output.get("fallacies", [])
    if not isinstance(fallacies, list):
        return
    # #3917 — the rank in the PHASE's list travels with the record: the state
    # is a dict, and its order is not the phase's. The JTMS phase reads the
    # first six of the list, so a free replay needs these ranks to rebuild the
    # head the run applied.
    for phase_index, f in enumerate(fallacies):
        if not isinstance(f, dict):
            continue
        fallacy_type = f.get("type", f.get("fallacy_type", "unknown"))
        # G5 (#1186): per-family FR explanation. The LLM descent often returns
        # an empty explanation; resolve the family template here rather than
        # leaving a bare/generic line. Fail-loud (#1019): unknown families keep
        # whatever the LLM produced (possibly "") — never a fabricated template.
        justification = f.get("explanation", "")
        if not justification:
            try:
                from argumentation_analysis.adapters.french_fallacy_adapter import (
                    justify_fallacy,
                )

                template = justify_fallacy(str(fallacy_type))
                if template:
                    justification = template
            except ImportError:
                pass  # adapter unavailable — keep LLM explanation as-is
        taxonomy_pk = f.get("taxonomy_pk", "")
        # #2972 — la confiance et la citation problématique sont des CHAMPS.
        # Elles étaient repliées dans la justification (``[confidence:0.90]``,
        # mesuré : zéro lecteur de ce marqueur) et la citation était perdue.
        # Rework R1083 (#3011) : l'extraction vit dans
        # ``fallacy_measured_fields``, partagée avec la voie conversationnelle
        # — une seule règle, les deux lanes ne peuvent plus diverger (un
        # booléen n'est pas une mesure, repris de #3015).
        confidence, problematic_quote = fallacy_measured_fields(f)
        # #3054 — la note voyage à côté de la confiance : la raison d'une
        # confiance absente atteint l'état, pas seulement le JSON de descente
        # (la lane qui écrit None sans la note est le défaut que l'issue nomme).
        confidence_note = str(f.get("confidence_note") or "")
        # #3789 — the note of a reply field that was not text travels the same
        # way (#3776's rule, on the explanation and the PK): the detection
        # survives with the field emptied, and the note says why — a reader
        # does not take the empty field for an omission. Names only, never
        # the value the model stated.
        unreadable_fields = unreadable_reply_fields(f.get("unreadable_fields"))
        # #3105 — the path(s) that produced this fallacy (descent, one-shot,
        # per-argument). The reading record counts per site from this tag;
        # it must survive the merge into the state or every line would
        # credit the descent with the union again.
        detection_paths = f.get("detection_paths")
        trace = f.get("navigation_trace", [])
        family = f.get("family", "")
        taxonomy_path = f.get("taxonomy_path", "")
        full_justification = justification
        if taxonomy_pk:
            full_justification += f" [taxonomy:{taxonomy_pk}]"
        if trace:
            full_justification += f" [trace:{'>'.join(trace)}]"
        # Resolve target argument through the resolution shared with the
        # conversational lane (#1633 site 3) — see
        # ``resolve_fallacy_placement`` for the order and its rationale.
        # #4284 — the placement carries the passage too: the detection's
        # own justification quotes the document, and a passage the document
        # holds exactly once is where the detector saw the fault.
        placement = resolve_fallacy_placement(
            state, f, justification=full_justification
        )
        target_arg_id = placement.target_arg_id
        # #4284 — read after the placement: the writer may need the words to
        # find the argument again, and only the document's are a quotation.
        problematic_quote = quotation_of_document(state, problematic_quote)
        # The detector's own citation keeps its place: it is the
        # detector's wording. When it gave none, the passage located in the
        # document is stored instead — with the origin that says it was
        # located and not given (#4284). No passage, no origin: an absent
        # field is an absence, never a measurement (#1019).
        located_quote = "" if problematic_quote else placement.passage
        passage_origin = placement.passage_origin if located_quote else ""
        occurrence_kwargs = (
            {"widenet_occurrence_key": f["widenet_occurrence_key"]}
            if f.get("widenet_occurrence_key")
            else {}
        )
        state.add_fallacy(
            fallacy_type=fallacy_type,
            justification=full_justification,
            target_arg_id=target_arg_id,
            family=family,
            taxonomy_path=taxonomy_path,
            confidence=confidence,
            problematic_quote=problematic_quote or located_quote,
            # #4284 — the passage was LOCATED from the justification, not
            # given by the detector. The field says so; it is absent when
            # the detector gave the citation itself.
            passage_origin=passage_origin,
            confidence_note=confidence_note,
            detection_paths=detection_paths,
            # #3180 — whose move the fallacy is, when the detection said so.
            # Absent stays absent: the readers then keep today's speaker
            # attribution and invent no reported party.
            move_author=f.get("move_author"),
            move_author_label=f.get("move_author_label"),
            # #3391 — the proportionality test a register-family detection
            # applied. Absent stays absent: the briefing then prints the test
            # as unrecorded (#1019), never as passed.
            register_test=f.get("register_test") or "",
            # #3789 — the reply fields that were not text, by type received;
            # absent stays absent (a reply that was all text has no note).
            unreadable_fields=unreadable_fields,
            # absent stays the historical call shape, including old states.
            **occurrence_kwargs,
            # #3917 — the rank in the PHASE's list, so the JTMS head the run
            # applied can be replayed from the state (the dict keeps insertion
            # order, the phase had its own).
            phase_index=phase_index,
        )

    # #3391 — a branch that answered "legitimate in its register" is an
    # ANSWER, not a silence. The outcome travels on the phase output
    # (``branch_outcomes``); without this entry it would die there, and the
    # judgement "the appeal is proportionate to what the text states" would be
    # indistinguishable from a branch nobody explored. One trace line per such
    # branch, the model's reason capped like every other rendered string.
    for outcome in output.get("branch_outcomes") or []:
        if not isinstance(outcome, dict):
            continue
        if outcome.get("action") != "legitimate_in_register":
            continue
        reason = str(outcome.get("reason", "")).strip()
        if len(reason) > _REGISTER_REASON_CAP:
            reason = reason[: _REGISTER_REASON_CAP - 4].rstrip() + " […]"
        state.add_trace_entry(
            phase="hierarchical_fallacy",
            agent="FallacyDetector",
            reacts_to=["extract"],
            summary=(
                "REGISTRE LÉGITIME : l'appel reste proportionné à ce que le "
                "texte énonce — pas un sophisme (branche "
                f"{outcome.get('start_pk', '?')})" + (f" : {reason}" if reason else "")
            ),
        )

    # FB-35 (#1121): state-level fail-loud marker when the agentic descent was
    # cost-capped (partial fallacy coverage). The phase output carries
    # degraded/last_error from the invoke layer; surface it on the state trace
    # so the spectacular report + convergence layer see the degradation
    # (anti-theater #1019: never a silent partial/truncated outcome).
    if output.get("degraded"):
        state.add_trace_entry(
            phase="hierarchical_fallacy",
            agent="FallacyDetector",
            reacts_to=["extract"],
            summary=(
                "DEGRADED: "
                + str(output.get("last_error", "descent budget exceeded"))
                + " — fallacy coverage is PARTIAL (descent cost-capped)."
            ),
        )


def _write_fallacy_winner_reading_to_state(
    output: Any, state: Any, ctx: dict[str, Any]
) -> None:
    """#3326 — record the winner-targeted fallacy reading.

    Three surfaces, each with its honesty rule:

    * **Findings** merge through the SAME writer as the descent
      (``_write_hierarchical_fallacy_to_state``): one merge
      implementation, the walked winners' fallacies reach
      ``identified_fallacies`` with ``detection_paths`` tagging the
      per-argument site (#3105 vocabulary — this IS the per-argument
      walk, targeted after the vote).
    * **Coverage** grows, never replaces-with-less: ``unit_ids`` is the
      union, ``k`` counts it, and the geometry (bands/span/stretch) is
      recomputed over the union's offsets through ``coverage_figure`` —
      the record keeps describing the set actually examined. The reason
      each id was added rides in ``added_by``, a closed vocabulary
      (``vote_winner_reading``), never prose (#3249).
    * **Only answered walks count**: the invoker puts a winner in
      ``examined_ids`` iff its walk got an answer — a failed walk never
      lands here, so the record can only tell the truth (#1019).

    * **#3948 — the branches too**: how every branch of the walks this
      reading answered ended (``branch_outcomes``, counted by unit, pass
      and action) and the refusals that cite the document
      (``branch_refutations``) are carried through the rebuild, merged with
      the ones the entry already holds — the per-unit walks are the only
      ones that read the document's statements (#3416), and their refusals
      used to die in the plugin's answer.

    No new ids (everything already examined, or nothing walked) ⇒ no
    coverage rebuild: every key the entry holds stays byte-identical. One
    additive exception (#3948): the branches of an answered walk that is no
    ``examined_id`` (a reply that stated no text label, #3789) still reach
    the record, set directly on the entry.
    """
    if not output or not isinstance(output, dict):
        return

    fallacies = output.get("fallacies")
    if isinstance(fallacies, list) and fallacies:
        # The same merge, justification fallback and target resolution as
        # the descent's findings — shape the payload it reads.
        _write_hierarchical_fallacy_to_state({"fallacies": fallacies}, state, ctx)

    examined_ids = [str(i) for i in output.get("examined_ids") or [] if str(i).strip()]
    # #3948 — a walk whose reply stated no text label answers and is no
    # ``examined_id`` (#3789): its branches still reach the record, so only
    # an output that holds neither ends the writer here.
    arrived = WalkRecord.from_mapping(output)
    if not examined_ids and not arrived:
        return

    from argumentation_analysis.orchestration.selection import (
        anchored_units_for_named_moves,
        coverage_figure,
        merged_population_units,
        named_move_residue,
        state_text_length,
    )

    record = state.analysis_coverage.get("fallacy_per_argument")
    record = record if isinstance(record, dict) else {}
    old_ids = [str(u) for u in record.get("unit_ids") or []]
    fresh = [i for i in examined_ids if i not in old_ids]

    # #3948 — how the branches of the walks this reading ANSWERED ended,
    # merged with the ones the entry already holds (the per-argument pass's):
    # this writer rebuilds the entry, so a key it does not carry forward is
    # erased (R1164's measured defect, on ``named_unexamined``).
    walk_record = WalkRecord.from_mapping(record)
    walk_record.merge(arrived)
    if not fresh:
        if arrived and record:
            # No new id: no rebuild — the geometry stays byte-identical, and
            # the record still reaches the entry (the invoker's own seam).
            record.update(walk_record.fields())
        return
    merged_ids = old_ids + fresh

    # #3518 — the id resolution carries the anchored units: a winner walk on
    # one (``reading_N`` in examined_ids) must resolve to its geometry like
    # any extracted unit, or the walk's coverage line would drop it silently.
    # Same ONE producer, on the merged population.
    _merged_units = merged_population_units(state)
    units = list(_merged_units) + anchored_units_for_named_moves(state, _merged_units)
    by_id = {u.unit_id: u for u in units}
    selected = [by_id[i] for i in merged_ids if i in by_id]
    bands_covered, bands_total, span, stretch = coverage_figure(
        selected, text_length=state_text_length(state)
    )
    n_total = record.get("N")
    n_total = n_total if isinstance(n_total, int) else len(units)

    added_by = dict(record.get("added_by") or {})
    for i in fresh:
        added_by[i] = "vote_winner_reading"

    # #3558 — the per-unit outcomes survive the rebuild and grow with the
    # winners this reading walked: the winner reading IS the per-argument
    # reading, targeted after the vote (#3105 vocabulary), so its answered
    # walks conclude like any other — findings kept on the winner, or none.
    # ``examined_ids`` already holds only answered walks (#3326), so every
    # id here concludes; the counts come from this output's own findings,
    # keyed by the source_arg_id the walk stamped.
    outcomes = dict(record.get("per_unit_outcomes") or {})
    for i in examined_ids:
        outcomes[i] = 0
    if isinstance(fallacies, list):
        for f in fallacies:
            sid = str(f.get("source_arg_id") or "") if isinstance(f, dict) else ""
            if sid in outcomes:
                outcomes[sid] += 1

    # #3511 (R1164 review §1) — the residue is RECOMPUTED over the merged
    # selection, never copied forward: ``record_analysis_coverage`` rebuilds
    # the entry from scratch, so an ``extra_fields`` holding ``added_by``
    # alone would erase the named-moves record (the measured defect: the
    # keys gone on 5 of the 6 long documents in c5) — and the units this
    # writer adds can reach a named move, which only the recompute can say.
    # One producer (``selection.named_move_residue``), the same call the
    # per-argument selection makes, on the selector's own overlap rule.
    state.record_analysis_coverage(
        "fallacy_per_argument",
        len(merged_ids),
        n_total,
        bands_covered,
        bands_total,
        span=span,
        largest_uncovered_stretch=stretch,
        unit_ids=merged_ids,
        extra_fields={
            **named_move_residue(state, selected, units),
            "added_by": added_by,
            **({"per_unit_outcomes": outcomes} if outcomes else {}),
            # #3948 — carried through the rebuild; empty when nothing is held.
            **walk_record.fields(),
        },
    )
    state.add_trace_entry(
        phase="fallacy_winner_reading",
        agent="FallacyDetector",
        reacts_to=["governance", "hierarchical_fallacy"],
        summary=(
            f"Lecture ciblée des gagnants du vote : {len(examined_ids)} unité(s) "
            f"examinée(s) après le vote ({len(fallacies) if isinstance(fallacies, list) else 0} "
            f"constat(s)), {len(output.get('already_examined') or [])} déjà dans "
            "l'échantillon sophismes. (#3326)"
        ),
    )


def _write_semantic_index_to_state(
    output: Any, state: Any, ctx: dict[str, Any]
) -> None:
    """Write semantic index results to UnifiedAnalysisState.

    #3387 — the repointed phase answers with ``priority_spans`` (offsets into
    the analysed text, never its content). They are recorded on the state so
    the budget selector reads them.

    #3548 ask 7 — the corpus reader's record replaces the legacy ``results``
    arm: ``corpus_matches`` entries are ``{doc, start, end, score}`` and the
    state stores them as offsets-only refs (no ``query``, no ``snippet`` —
    the two text fields the former producer-less arm used to write). Bad
    entries are dropped by the state, never repaired.

    #3900 — each entry also carries what the precision stage concluded:
    ``verified``, ``verdict``, ``absence``, ``draws`` and ``reason``. They
    pass through ``corpus_match_verifier.state_record``, which keeps the one
    rule for every producer: ``verified`` is true for a unanimous
    ``same_claim`` only, and an entry without the stage's fields is
    ``unverified``.
    """
    if not output or not isinstance(output, dict):
        return
    # #4420 — the lens's own outcome, before anything else: a lens that
    # refused every embedding leaves no span and no match, and the state must
    # still say that the lens did not run. The cause is the CODE the lens
    # declared after ``skipped:`` (a closed list) — never ``reason``, the
    # provider's own message, which can carry an address or a key.
    cause = declared_skip_cause(output.get("status"))
    if cause is not None and hasattr(state, "record_semantic_index_status"):
        state.record_semantic_index_status("skipped", cause)
    elif output.get("status") == "ran" and hasattr(
        state, "record_semantic_index_status"
    ):
        state.record_semantic_index_status("ran")
    spans = output.get("priority_spans")
    if (
        isinstance(spans, list)
        and spans
        and hasattr(state, "record_semantic_priority_spans")
    ):
        state.record_semantic_priority_spans(spans)
    matches = output.get("corpus_matches")
    if not isinstance(matches, list):
        return
    from argumentation_analysis.services.corpus_match_verifier import (
        state_record,
    )

    for m in matches:
        if not isinstance(m, dict):
            continue
        record = state_record(m)
        state.add_semantic_index_ref(
            document_id=str(record["doc"]),
            start=record["start"],
            end=record["end"],
            score=float(record["score"] or 0.0),
            verified=record["verified"],
            verdict=record["verdict"],
            reason=record["reason"],
            absence=record["absence"],
            draws=record["draws"],
        )


def _write_speech_to_state(output: Any, state: Any, ctx: dict[str, Any]) -> None:
    """Write speech transcription results to UnifiedAnalysisState."""
    if not output or not isinstance(output, dict):
        return
    segments = output.get("segments", [])
    if not isinstance(segments, list):
        return
    for seg in segments:
        if not isinstance(seg, dict):
            continue
        state.add_transcription_segment(
            start_time=float(seg.get("start", 0.0)),
            end_time=float(seg.get("end", 0.0)),
            text=str(seg.get("text", "")),
            speaker=seg.get("speaker"),
        )


def _write_ranking_to_state(output: Any, state: Any, ctx: dict[str, Any]) -> None:
    """Write ranking semantics results to UnifiedAnalysisState."""
    if not output or not isinstance(output, dict):
        return
    method = str(output.get("method", "unknown"))
    arguments = output.get("arguments", [])
    comparisons = output.get("comparisons", [])
    if not isinstance(arguments, list):
        arguments = []
    if not isinstance(comparisons, list):
        comparisons = []
    # #3014: pass through the node identity fields (#3009 parity) — the
    # entry's arguments are unit ids, the text lives in argument_labels.
    state.add_ranking_result(
        method,
        arguments,
        comparisons,
        argument_labels=output.get("argument_labels") or None,
        argument_ids_absent_reason=output.get("argument_ids_absent_reason"),
        **_identity_counts(output),
    )


def _write_aspic_to_state(output: Any, state: Any, ctx: dict[str, Any]) -> None:
    """Write ASPIC+ analysis results to UnifiedAnalysisState.

    #1649 (#1678 #1679): the handler now produces a qualified ``attacks``
    list (undercut / rebut / undermine / unresolved, scoped structurally on
    the rule inputs). Pre-fix the writer dropped it on the floor — ASPIC+
    rendered as a Dung copy and the axis lost its singular contribution.
    We surface ``attacks`` as a top-level entry field (peer of ``extensions``
    and ``statistics``), NOT via a ``formalism_specific`` sidecar: the
    ABA writer (site 1 of #1648 Wave-2) uses the sidecar pattern because
    ``dung_frameworks`` has a constrained projection, but ``aspic_results``
    is a flat list with explicit peer fields and ``attacks`` is a peer —
    the top-level shape is the natural one. The 11 readers of
    ``aspic_results`` (sanitize_state, restitution, deep_synthesis, …) are
    not migrated: a reader that wants the field reads
    ``entry["attacks"]``. Anti-pendule: additif, single site, no reader
    migration. Privacy: synthetic atoms only in tests; the LLM-named rules
    that survive validation in production may carry corpus tokens — see the
    sanitize_state update tracked separately.
    """
    _record_structured_arg_status(state, "aspic_plus_reasoning", output, ctx)
    if not output or not isinstance(output, dict):
        return
    reasoner_type = str(output.get("reasoner_type", "simple"))
    extensions = output.get("extensions", [])
    statistics = output.get("statistics", {})
    attacks = output.get("attacks")
    if not isinstance(extensions, list):
        extensions = []
    if not isinstance(statistics, dict):
        statistics = {}
    if not isinstance(attacks, list):
        attacks = None
    state.add_aspic_result(
        reasoner_type,
        extensions,
        statistics,
        attacks=attacks,
        # #3014: the rule atoms are the units' ``arg_N`` ids — the labels
        # make the extensions/attacks joinable to the population.
        argument_labels=output.get("argument_labels") or None,
        argument_ids_absent_reason=output.get("argument_ids_absent_reason"),
        **_identity_counts(output),
        # #1649 (State on 15/11): persist the undercut ledger — a cycle
        # reading should not need the log line.
        **_aspic_undercut_fields(output),
        # #4059: additive prompt/relation counts (counts only, no text).
        **_relation_counts_field(output, "aspic_counts"),
    )


def _write_belief_revision_to_state(
    output: Any, state: Any, ctx: dict[str, Any]
) -> None:
    """Write belief revision results to UnifiedAnalysisState.

    #3087 — belief_revision is a ledger axis (the reader's label map has named
    it since #1605), so its writer files a ledger entry on every completed
    run, mirroring the executor-failure father. R1100: the status is decided
    on the axis's own contribution — the minimal retraction, its singular
    insight (#1646), computed JVM-free so it survives the handler's absence —
    NOT on ``output["degraded"]``, which speaks about the Tweety handler:

    * handler ran (not degraded) → ``evaluated`` — the reader stays silent;
    * insight computed (dict, ``cardinality >= 0``, no ``refusal``) →
      ``evaluated`` too: the axis produced its structural analysis even
      though the handler refused by name or the JVM never started — the
      reason names the handler's state so the entry stays honest;
    * insight absent or refused AND the handler did not run →
      ``unavailable``: nothing was produced, the reader says the loss — the
      reason carries the insight's own ``refusal_detail`` (#3091) when the
      search itself stopped, else the OUTPUT's declared fields, never
      something parsed from ``state.errors``.

    Deliberately NOT routed through :func:`_record_structured_arg_status`:
    that helper's branches read translation causes and extension sets, neither
    of which exists for this axis — forcing it through would file a successful
    revision as ``absent_no_translator`` (its no-cause fallback), a lie.
    """
    if isinstance(output, dict):
        recorder = getattr(state, "add_structured_arg_status", None)
        if callable(recorder):
            insight = output.get("minimal_retraction")
            insight_computed = False
            if isinstance(insight, dict):
                cardinality = insight.get("cardinality")
                insight_computed = (
                    isinstance(cardinality, int)
                    and not isinstance(cardinality, bool)
                    and cardinality >= 0
                    and not insight.get("refusal")
                )
            if not output.get("degraded"):
                recorder(
                    "belief_revision",
                    "evaluated",
                    False,
                    "The revision ran; the minimal-retraction insight is "
                    "attached when it was computable.",
                    0,
                )
            elif insight_computed:
                absent = str(
                    output.get("absent_reason") or output.get("message") or "degraded"
                )
                reason = (
                    "minimal retraction computed; Tweety revision not run "
                    f"({absent})"
                )
                message = str(output.get("message") or "").strip()
                if message:
                    reason = f"{reason} — {message}"
                recorder("belief_revision", "evaluated", False, reason, 0)
            else:
                detail = ""
                if isinstance(insight, dict):
                    detail = str(insight.get("refusal_detail") or "").strip()
                if not detail:
                    detail = str(
                        output.get("message")
                        or output.get("absent_reason")
                        or "degraded"
                    )
                recorder("belief_revision", "unavailable", True, detail, 0)
    if not output or not isinstance(output, dict):
        return
    # #4303: the default names the operator that runs. A recorded entry keeps
    # the label it was written with — the writer passes the method through.
    method = str(output.get("method", "levi"))
    original = output.get("original", [])
    revised = output.get("revised", [])
    if not isinstance(original, list):
        original = []
    if not isinstance(revised, list):
        revised = []
    # #1646: persist the distinctive structural insight (minimal retraction).
    # Computed JVM-free by _invoke_belief_revision, so it is present even on the
    # honest-degraded path. The reader names it when cardinality >= 1; a missing
    # or degraded dict is an honest "insight unavailable" (stored as None).
    minimal_retraction = output.get("minimal_retraction")
    if not isinstance(minimal_retraction, dict):
        minimal_retraction = None
    # #3014: pass through the node identity fields (#3009 parity) — the
    # entry's original/revised and the retraction options are unit ids, the
    # texts live in argument_labels.
    state.add_belief_revision_result(
        method,
        original,
        revised,
        minimal_retraction,
        argument_labels=output.get("argument_labels") or None,
        argument_ids_absent_reason=output.get("argument_ids_absent_reason"),
        # #3178 — the tri-state marker travels with the entry: a refused
        # revision (handler size bound) writes ``revised: []``, which the
        # readers otherwise take for "nothing survived". The ledger above
        # already reads these two fields; the ENTRY did not, so the synthesis
        # could not tell the two apart.
        degraded=(
            output.get("degraded") if isinstance(output.get("degraded"), bool) else None
        ),
        absent_reason=(
            str(output.get("absent_reason")) if output.get("absent_reason") else None
        ),
        **_identity_counts(output),
    )


def _write_dialogue_to_state(output: Any, state: Any, ctx: dict[str, Any]) -> None:
    """Write dialogue protocol results to UnifiedAnalysisState."""
    if not output or not isinstance(output, dict):
        return
    topic = str(output.get("topic", ""))
    outcome = str(output.get("outcome", "unknown"))
    trace = output.get("dialogue_trace", [])
    if not isinstance(trace, list):
        trace = []
    # #3014: the trace's unit-naming entries carry unit ids; the labels ride
    # along for the reader (#3009 parity).
    state.add_dialogue_result(
        topic,
        outcome,
        trace,
        argument_labels=output.get("argument_labels") or None,
        argument_ids_absent_reason=output.get("argument_ids_absent_reason"),
        **_identity_counts(output),
    )


def _write_probabilistic_to_state(output: Any, state: Any, ctx: dict[str, Any]) -> None:
    """Write probabilistic argumentation results to UnifiedAnalysisState."""
    if not output or not isinstance(output, dict):
        return
    arguments = output.get("arguments", [])
    acceptance = output.get("acceptance_probabilities", {})
    if not isinstance(arguments, list):
        arguments = []
    if not isinstance(acceptance, dict):
        acceptance = {}
    # #3014: pass through the node identity fields (#3009 parity) — the
    # entry's arguments and acceptance keys are unit ids, the text lives in
    # argument_labels.
    # #3096 item 3: the probabilities' source travels into the state entry —
    # ``default_0.5`` (uniform prior, nobody estimated them) vs ``caller``.
    state.add_probabilistic_result(
        arguments,
        acceptance,
        argument_labels=output.get("argument_labels") or None,
        argument_ids_absent_reason=output.get("argument_ids_absent_reason"),
        probabilities_source=output.get("probabilities_source"),
        **_identity_counts(output),
    )


def _relation_counts_field(output: Any, key: str) -> Dict[str, Any]:
    """#4059 — pass a translator's counts dict through to the curated entry.

    Same honesty rule as :func:`_identity_counts`: absent or malformed on the
    output ⇒ the key stays OUT (an older payload, a caller-supplied graph, or a
    run whose translator never ran writes nothing — never a fabricated 0).
    Counts only: document text never rides this path.
    """
    if not isinstance(output, dict):
        return {}
    value = output.get(key)
    if isinstance(value, dict) and value:
        return {key: dict(value)}
    return {}


def _supports_counts_field(output: Any) -> Dict[str, Any]:
    """#4054 — the supports denominator, int/dict-guarded for the pass-through.

    Same honesty rule as :func:`_identity_counts`: absent or malformed on the
    output ⇒ the key stays OUT of the entry (an older payload, a caller-supplied
    graph, or a run whose translator never ran writes nothing — never a
    fabricated 0). The value is a flat dict of counts and short cause strings
    (``reply_shape``, ``passages_asked``, ``passages_examined``,
    ``passages_not_examined``, ``passages_with_support``, dropped-per-reason),
    never document text, so it survives the state scrub by construction.
    """
    return _relation_counts_field(output, "supports_counts")


def _write_bipolar_to_state(output: Any, state: Any, ctx: dict[str, Any]) -> None:
    """Write bipolar argumentation results to UnifiedAnalysisState."""
    _record_structured_arg_status(state, "bipolar_argumentation", output, ctx)
    if not output or not isinstance(output, dict):
        return
    fw_type = str(output.get("framework_type", "necessity"))
    arguments = output.get("arguments", [])
    supports = output.get("supports", [])
    if not isinstance(arguments, list):
        arguments = []
    if not isinstance(supports, list):
        supports = []
    # #1645: persist the distinctive structural insight (support cycles =
    # circular authority). Computed JVM-free by _invoke_bipolar, so it is
    # present even on the honest-degraded path. The reader names it when
    # non-empty; an empty list is an honest "no cycle detected".
    support_cycles = output.get("support_cycles", [])
    if not isinstance(support_cycles, list):
        support_cycles = []
    # #1645 PR2: articulation points (sole-supporter) — same JVM-free structural
    # insight, persisted alongside the cycles.
    articulation_points = output.get("articulation_points", [])
    if not isinstance(articulation_points, list):
        articulation_points = []
    state.add_bipolar_result(
        fw_type,
        arguments,
        supports,
        support_cycles,
        articulation_points,
        # #3014: pass through the node identity fields (#3009 parity) — the
        # entry's arguments and supports endpoints are unit ids, the text
        # lives in argument_labels.
        argument_labels=output.get("argument_labels") or None,
        argument_ids_absent_reason=output.get("argument_ids_absent_reason"),
        **_identity_counts(output),
        **_supports_counts_field(output),
    )


def _write_aba_to_state(output: Any, state: Any, ctx: dict[str, Any]) -> None:
    """Write ABA reasoning results to UnifiedAnalysisState (stored as Dung framework).

    #1648 Wave-2 site 1: ABA has a distinctive piece of data — the
    ``contraries`` mapping (assumption → its contrary) — that the handler
    computes and the writer used to drop on the floor. The native Dung
    projection has no slot for it, so we attach a strictly-additive
    ``formalism_specific`` sidecar to the entry dict without touching the
    ``attacks`` / ``extensions`` / ``arguments`` projections. The 12 readers
    of ``dung_frameworks`` (pattern_mining, deep_synthesis_agent, act2/3
    restitution, visualization, …) are not migrated: a downstream reader
    that wants the contraries reads ``entry["formalism_specific"]["contraries"]``.
    """
    _record_structured_arg_status(state, "aba_reasoning", output, ctx)
    if not output or not isinstance(output, dict):
        return
    assumptions = output.get("assumptions", [])
    extensions = output.get("extensions", [])
    if not isinstance(assumptions, list):
        assumptions = []
    df_id = state.add_dung_framework(
        name=f"aba_{output.get('semantics', 'preferred')}",
        arguments=assumptions,
        attacks=[],
        extensions={"aba_extensions": extensions},
        argument_labels=output.get("argument_labels") or None,
        argument_ids_absent_reason=output.get("argument_ids_absent_reason"),
        **_identity_counts(output),
    )
    # #1648 Wave-2 sidecar: preserve the contraries the handler echoes
    # under ``output["contraries"]``. Empty mapping ⇒ sidecar still present
    # but with empty dict (so readers can detect "handler ran, contraries
    # not supplied" vs. "writer dropped the field"). #3014: the echo is
    # keyed by unit id and carries the contrary SENTENCES (labels).
    contraries = output.get("contraries")
    derived = output.get("derived_contraries")
    sidecar: Dict[str, Any] = {}
    if isinstance(contraries, dict) and contraries:
        sidecar["contraries"] = dict(contraries)
    if isinstance(derived, dict):
        sidecar["derived_contraries"] = dict(derived)
    if sidecar:
        state.dung_frameworks[df_id]["formalism_specific"] = sidecar


def _write_adf_to_state(output: Any, state: Any, ctx: dict[str, Any]) -> None:
    """Write ADF reasoning results to UnifiedAnalysisState (stored as Dung framework).

    #2063: the handler (``adf_handler.analyze_adf``) returns
    ``interpretations`` — never ``models``/``extensions`` (grep-verified, the
    only producer) — so the old key pair stored ``[]`` on every run. The
    provenance fields (``statistics``, ``degraded``, ``note``) ride the
    strictly-additive ``formalism_specific`` sidecar on the ABA Wave-2 model
    (#1648): the 12 readers of ``dung_frameworks`` are not migrated, a
    reader that wants them reads ``entry["formalism_specific"]``.
    """
    if not output or not isinstance(output, dict):
        return
    statements = output.get("statements", [])
    interpretations = output.get("interpretations", [])
    if not isinstance(statements, list):
        statements = []
    if not isinstance(interpretations, list):
        interpretations = []
    df_id = state.add_dung_framework(
        name=f"adf_{output.get('semantics', 'grounded')}",
        arguments=statements,
        attacks=[],
        extensions={"adf_models": interpretations},
        argument_labels=output.get("argument_labels") or None,
        argument_ids_absent_reason=output.get("argument_ids_absent_reason"),
        **_identity_counts(output),
    )
    # #2063 sidecar: carry the provenance the handler supplied — presence of
    # the key, not its truthiness, gates each field (``degraded: False`` is
    # information; a handler that said nothing gets no fabricated entry).
    sidecar: dict[str, Any] = {}
    if "statistics" in output:
        stats = output["statistics"]
        sidecar["statistics"] = dict(stats) if isinstance(stats, dict) else stats
    if "degraded" in output:
        sidecar["degraded"] = bool(output["degraded"])
    if "note" in output:
        sidecar["note"] = str(output["note"])
    if sidecar:
        state.dung_frameworks[df_id]["formalism_specific"] = sidecar


def _write_asp_to_state(output: Any, state: Any, ctx: dict[str, Any]) -> None:
    """Write the ASP stable-extension cross-check to UnifiedAnalysisState (#1604).

    The handler's cross-check re-decides the run's Dung AF with clingo and
    compares with Tweety's stable extensions. Following the #1178 writer
    precedent (weighted/social/aba/adf), the entry lands in
    ``dung_frameworks`` — it documents the SAME framework (same arguments
    and attacks) — with the agreement as its own field on the
    ``formalism_specific`` sidecar: ``agreement`` (equal / asp_only /
    tweety_only / differ), plus the private-extension lists and the solver
    identity. A disagreement is data the state carries, never an exception
    (#1019). Skipped or degraded outputs write nothing: the PhaseResult
    already carries the named reason, and an entry without a verdict would
    be noise.
    """
    if not output or not isinstance(output, dict):
        return
    if output.get("status") != "cross_check":
        return
    arguments = output.get("arguments", [])
    attacks = output.get("attacks", [])
    df_id = state.add_dung_framework(
        name="asp_cross_check_stable",
        arguments=arguments,
        attacks=[list(a) for a in attacks],
        extensions={"asp_answer_sets": output.get("asp_answer_sets", [])},
    )
    state.dung_frameworks[df_id]["formalism_specific"] = {
        "asp_cross_check": {
            "agreement": output.get("agreement"),
            "asp_only_extensions": output.get("asp_only_extensions", []),
            "tweety_only_extensions": output.get("tweety_only_extensions", []),
            "tweety_stable_extensions": output.get("tweety_stable_extensions", []),
            "solver": output.get("solver"),
        }
    }


_ANCHOR_ABSENCE_REASONS = {
    # #2973 — une seule règle (locate_unit_span) sert les deux lecteurs ;
    # ses motifs d'absence sont traduits dans le vocabulaire de l'ancre,
    # les cas préexistants gardant leur formulation.
    "occurrences multiples, position ambiguë": "quote ambiguë, occurrences multiples",
    "préfixe non unique, position ambiguë": "quote ambiguë, préfixe non unique",
    "occurrences multiples à espaces flexibles": (
        "quote ambiguë, occurrences multiples à espaces flexibles"
    ),
    "introuvable, même à espaces flexibles": (
        "quote introuvable dans le texte, même à espaces flexibles ou par préfixe"
    ),
}


def _anchor_absence_reason(span_reason: str) -> str:
    inner = span_reason.removeprefix("sans offset (").removesuffix(")")
    return _ANCHOR_ABSENCE_REASONS.get(inner, inner or "non localisée")


def _record_assert_move(state: Any, arg_id: str, quote: str, raw_text: str) -> None:
    """#2295 — per-argument ``assert`` trace entry, anchored when measurable.

    The anchor is honest by construction (tri-état): anchored only when the
    verbatim ``source_quote`` occurs EXACTLY ONCE in the source text. Absent
    quote, paraphrased quote (not found) or ambiguous quote (multiple
    occurrences) all leave the ``anchor`` key OUT of the entry — never a
    fabricated offset 0 masquerading as the start of the text. ``reacts_to``
    carries the freshly assigned argument id: the entry is ABOUT ``arg_N``,
    not about the phase that produced it.

    #2973 — the predicate is ``locate_unit_span``'s cascade, the SAME rule
    the provenance side-table uses: exact unique, then whitespace-flexible
    unique (the heuristic producer joins stripped sentences with single
    spaces — on the paid run 33 of 94 asserts left the narrated sequence
    for that reason alone), then a unique 40-character prefix. Never a
    non-unique match.

    On a prefix match ``length`` is the PREFIX's span (≈ 40 characters),
    not the unit's — a consumer reading ``offset + length`` as the unit's
    end understates it (review R1072, measured on doc_A). The ``basis``
    string names the prefix, so the figure stays honest.
    """
    from argumentation_analysis.core.shared_state import locate_unit_span

    anchor = None
    if quote and raw_text:
        span, tag = locate_unit_span(quote, raw_text)
        if span is not None:
            anchor = {"offset": span[0], "length": span[1] - span[0]}
            basis = f"ancre offset {span[0]}, longueur {span[1] - span[0]}{tag}."
        else:
            basis = f"sans ancre ({_anchor_absence_reason(tag)})"
    elif not quote:
        basis = "sans ancre (quote non fournie)"
    else:
        basis = "sans ancre (texte source indisponible)"
    state.add_trace_entry(
        phase="extract",
        agent="FactExtraction",
        reacts_to=[arg_id],
        summary=f"assert {arg_id} — {basis}.",
        anchor=anchor,
        move="assert",
    )


def _mark_declared_indeterminate(state: Any, arg_id: str, spans: List[Any]) -> None:
    """#3590 — l'unité tombe dans un passage que le document déclare non établi.

    L'état le PORTE, l'unité n'est PAS retirée : ``argument_provenance``
    reçoit ``indeterminate`` (statut + la phrase qui déclare + sa position),
    de la même famille que le ``dating: uncertain`` de l'historien — la
    lecture reste, requalifiée par la déclaration du document. Une position
    nommée absente n'appartient à aucune zone (#1019).
    """
    from argumentation_analysis.core.shared_state import (
        declared_indeterminate_span_at,
    )

    entry = (getattr(state, "argument_provenance", {}) or {}).get(arg_id)
    if not isinstance(entry, dict):
        return
    span = declared_indeterminate_span_at(entry.get("offset"), spans)
    if span is None:
        return
    entry["indeterminate"] = {
        "status": "indeterminate",
        "declared_quote": span.quote,
        "declared_offset": span.offset,
    }


def _normalized_shape(text: str) -> str:
    """The text's own shape: no accents, no case, one space between words.

    #4425 — the comparison that tells a unit from the document must not
    depend on the extractor's typos: the measured unit carried the whole
    text with its accents stripped.
    """
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(stripped.lower().split())


def _unit_is_the_document(unit_text: str, document: str) -> bool:
    """Is this unit the document itself? (#4425)

    An argument is a position the text takes; the text is not one. The
    measured defect (visit of the three pages, 01/01): one of the fifteen
    units the Spectacular tab showed was the whole document — 1 710
    characters, 262 words, the accents stripped — so the tab showed
    fifteen rows where the report's annex counted fourteen, and every
    per-argument figure downstream could carry the document as its own
    argument.

    The rule is derived from the text's OWN length: a unit that covers the
    whole document is the document. It is not a list of lengths, and a unit
    that quotes a long passage of the document without being the document
    stays.

    This reads one unit; it does not decide alone (review of #4453). A text
    of one sentence is at once the document and its argument, so the writer
    keeps the unit that is the document when it is the only one the
    extraction minted, and refuses it when at least one other unit was
    minted — the document is never listed BESIDE the arguments it holds.
    """
    # The rule reads text only. A document that is not a string cannot be
    # compared, so nothing is refused on a reading that could not be made.
    if not isinstance(unit_text, str) or not isinstance(document, str):
        return False
    unit = _normalized_shape(unit_text)
    doc = _normalized_shape(document)
    if not unit or not doc:
        return False
    return doc in unit


def _write_fact_extraction_to_state(
    output: Any, state: Any, ctx: dict[str, Any]
) -> None:
    """Write fact extraction results to state (populates extracts + base fields)."""
    # #3491 — question-force helpers, function-local like ``_record_assert_move``
    # below (the module-level import graph stays untouched).
    from argumentation_analysis.core.shared_state import (
        declared_indeterminate_spans,
        ends_as_question,
        extend_question_quote,
        non_propositional_form,
    )

    if not output or not isinstance(output, dict):
        return
    scene_cues = output.get("scene_cues")
    if isinstance(scene_cues, dict) and hasattr(state, "scene_cues"):
        state.scene_cues = scene_cues
    # Write claims to extracts (with source quotes when available)
    claims = output.get("claims", [])
    if isinstance(claims, list):
        for claim in claims:
            if isinstance(claim, dict):
                text = claim.get("text", "").strip()
                quote = claim.get("source_quote", "")
                if text:
                    entry = {"type": "claim", "content": text}
                    if quote:
                        entry["source_quote"] = quote
                    state.extracts.append(entry)
            elif isinstance(claim, str) and claim.strip():
                state.extracts.append({"type": "claim", "content": claim.strip()})
    # Populate base identified_arguments from LLM extraction.
    # #2848 (carried by #2850 slice A) — THE ANCHOR IS NOT A BUDGET ITEM:
    # every extracted argument gets its anchored assert entry. The old
    # 12-entry writer cap (#2315) made the Act II thread "first 8 of the
    # first 12" — on a 94-argument document the narrative covered the
    # opening only, and the truncation note said so after the fact. The
    # prompt budget now lives AT THE RENDER (Act II selects k moves
    # stratified and SAYS the truncation); the trace itself is data.
    # Measured before uncapping: collect_text_sequence is the trace's only
    # prompt-feeding consumer, and it is render-capped — no other prompt
    # renders the full trace, so #2315's debt does not return.
    arguments = output.get("arguments", [])
    if isinstance(arguments, list):
        # #3584 — a unit whose FORM is non-propositional (a scene line, a
        # speaker tag, an audience reaction standing alone, a timestamp) is
        # not minted as an argument unit at all: the measured defect is a
        # bracketed scene line that stayed a unit on every cycle, then drew
        # a 0.99 detection whose own justification said the passage holds
        # "ni proposition argumentative ni raisonnement" — and the verdict
        # travelled into counters, JTMS and Act II. The class test reads the
        # FORM only (never corpus words, never a length threshold); the
        # refusal is counted by class and recorded below, so nothing is
        # silently dropped.
        refused: dict[str, int] = {}
        nonverbal_kept = 0
        raw_text = getattr(state, "raw_text", "") or ""
        # #3590 — les zones que le document déclare lui-même non établies,
        # lues UNE fois par document (fonction pure, jamais de réseau).
        declared_spans = declared_indeterminate_spans(raw_text) if raw_text else []
        # #4425 (review of #4453) — a unit that is the document does not
        # decide alone, so it does not decide when it is read. It waits here
        # until every other unit has been offered: the decision is taken on
        # the whole extraction, never on the place of the unit in the list.
        minted = 0
        parked: List[Any] = []

        def _offer(arg: Any, document_rule_off: bool = False) -> None:
            """Offer one unit of the extraction to the state (both shapes)."""
            nonlocal minted, nonverbal_kept

            if isinstance(arg, dict):
                text = arg.get("text", "").strip()
                quote = str(arg.get("source_quote", "") or "").strip()
                is_nonverbal = arg.get("move_type") == "non_verbal"
                staged_claim = str(arg.get("staged_claim", "") or "").strip()
                source_offset = arg.get("source_offset")
                if is_nonverbal:
                    from argumentation_analysis.core.fallacy_attribution import (
                        MOVE_AUTHORS,
                    )

                    if (
                        nonverbal_kept >= 12
                        or not quote
                        or quote not in raw_text
                        or arg.get("move_author") not in MOVE_AUTHORS
                        or (
                            source_offset is not None
                            and (
                                isinstance(source_offset, bool)
                                or not isinstance(source_offset, int)
                                or source_offset < 0
                                or not raw_text.startswith(quote, source_offset)
                            )
                        )
                    ):
                        refused["non_verbal_invalid_or_over_cap"] = (
                            refused.get("non_verbal_invalid_or_over_cap", 0) + 1
                        )
                        return
                if text:
                    # #4425 — a unit that IS the document is not an
                    # argument: the text does not take a position, it is the
                    # material the positions are read from. It waits here
                    # (review of #4453): the refusal depends on the whole
                    # extraction, so it is taken once every other unit is
                    # known — a text of one sentence keeps its only argument.
                    if not document_rule_off and _unit_is_the_document(text, raw_text):
                        parked.append(arg)
                        return
                    # #3584 — the form gate, on the extractor's own text
                    # (before the quote annotation is appended).
                    form = non_propositional_form(text)
                    if form:
                        refused[form] = refused.get(form, 0) + 1
                        return
                    arg_text = text
                    if is_nonverbal:
                        arg_text = f"Geste non verbal ({arg['move_author']}) : {text}"
                        if staged_claim:
                            arg_text += f" — thèse mise en scène : {staged_claim}"
                    if quote:
                        # #3491 — a unit whose verbatim source IS a question
                        # keeps its force. The decision is taken FROM the quote
                        # (``ends_as_question``), never from a model statement,
                        # so every question-sourced unit is extended whatever
                        # the extractor said (census: 38/38 restated as bare
                        # declarative paraphrase). The same window carries the
                        # answer the quote stops in front of (#3428's courtesy
                        # for the descent, applied at the extractor): the
                        # speaker's explicit answer was measured sitting OUTSIDE
                        # the stored quote, invisible to every lens that reads
                        # it. #3499 — the window is bounded at the turn
                        # boundary, and no ``form`` field is written: the
                        # extended citation is the mark, and the first version's
                        # field had no reader.
                        if ends_as_question(quote):
                            quote = extend_question_quote(quote, raw_text)
                        arg_text = f'{arg_text} [quote: "{quote[:100]}"]'
                    # #3162 item 2 — the extraction's own statement about whose
                    # position the unit carries travels with the unit. Anything
                    # the model did not state stays absent: ``add_argument``
                    # gates the closed vocabulary, so a malformed value is
                    # dropped there, never coerced into a default here.
                    stated_author = arg.get("move_author")
                    # #2850 slice A — provenance: llm_extract, offset from the
                    # FULL quote (the stored text truncates it at 100 chars; a
                    # prefix find is still a find).
                    arg_id = state.add_argument(
                        arg_text,
                        producer="llm_extract",
                        source_quote=quote or None,
                        move_author=(
                            stated_author if isinstance(stated_author, str) else None
                        ),
                        **(
                            {"offset": source_offset}
                            if is_nonverbal and isinstance(source_offset, int)
                            else {}
                        ),
                    )
                    minted += 1
                    if is_nonverbal:
                        provenance = state.argument_provenance.get(arg_id)
                        if isinstance(provenance, dict):
                            provenance["move_type"] = "non_verbal"
                            if staged_claim:
                                provenance["staged_claim"] = staged_claim
                        nonverbal_kept += 1
                    _record_assert_move(state, arg_id, quote, raw_text)
                    if declared_spans:
                        _mark_declared_indeterminate(state, arg_id, declared_spans)
            elif isinstance(arg, str) and arg.strip():
                # #4425 — same rule on the bare-string shape: a unit that is
                # the document is not a position the text takes — and, like
                # the other shape, it waits until every other unit is known.
                _bare = arg.strip()
                if not document_rule_off and _unit_is_the_document(_bare, raw_text):
                    parked.append(arg)
                    return
                # #3584 — same form gate on the bare-string shape.
                _form = non_propositional_form(_bare)
                if _form:
                    refused[_form] = refused.get(_form, 0) + 1
                    return
                # No quote carried: the description itself is the find key —
                # usually a named absence, never a guess.
                arg_id = state.add_argument(_bare, producer="llm_extract")
                minted += 1
                _record_assert_move(state, arg_id, "", raw_text)
                if declared_spans:
                    _mark_declared_indeterminate(state, arg_id, declared_spans)

        def _offered_text(arg: Any) -> str:
            """The text the extractor offered, on either shape."""
            if isinstance(arg, dict):
                return str(arg.get("text", "") or "").strip()
            return arg.strip() if isinstance(arg, str) else ""

        for arg in arguments:
            _offer(arg)
        # #4425 (review of #4453) — the units that are the document are
        # decided now that the whole extraction is known. The defect of the
        # visit was a document listed BESIDE the arguments it holds. A text
        # of one sentence is the other case: it is at once the document and
        # its argument, and refusing it there left the text with no argument
        # at all. So the unit that is the document is refused when at least
        # one other unit was minted, and kept when it is the only one. The
        # log says which of the two happened; a second copy of the document
        # is refused like a unit beside it (the text is not listed twice).
        if parked:
            rest = parked
            if minted == 0:
                rest = parked[1:]
                _offer(parked[0], document_rule_off=True)
                if minted == 1:
                    state.add_task(
                        "[extraction_kept] the only unit of the extraction is "
                        "the document itself — kept: a text of one sentence is "
                        "at once the document and its argument "
                        f"(unit {len(_offered_text(parked[0]))} chars, "
                        f"document {len(raw_text)} chars)"
                    )
            for arg in rest:
                refused["the_document_itself"] = (
                    refused.get("the_document_itself", 0) + 1
                )
                state.add_task(
                    "[extraction_refused] unit is the document itself "
                    f"— unit {len(_offered_text(arg))} chars, "
                    f"document {len(raw_text)} chars"
                )
        if refused:
            # #3584 — the refusal is data, not silence: counts by class, no
            # corpus text. Same channel as [extraction_status] above.
            _parts = " ".join(f"{cls}={n}" for cls, n in sorted(refused.items()))
            state.add_task(
                f"[extraction_refused] {sum(refused.values())} unit(s) not "
                f"minted — extraction validation: {_parts}"
            )
    # NOTE: Fallacy detection removed from fact_extraction (issue #179).
    # Fallacies are the sole responsibility of hierarchical_fallacy_detection,
    # which uses deep taxonomy navigation for precise identification.
    # #1290 — surface the explicit extraction status so the pipeline and
    # restitution can tell a genuine "LLM succeeded, found 0 args" from a
    # "LLM failed after retries, heuristic-claims fallback". A silent ``[]``
    # starves downstream (FOL/Dung/Modal/Acte II/III) masquerading as an empty
    # corpus (#1019). Method "llm" + status "ok" = real extraction; method
    # "heuristic" + status "failed:<reason>" = loud failure.
    extraction_status = output.get("extraction_status")
    if isinstance(extraction_status, str) and extraction_status:
        state.add_task(f"[extraction_status] {extraction_status}")
    # Set summary as analysis task if present
    summary = output.get("summary", "")
    if summary and isinstance(summary, str):
        state.add_task(f"Fact extraction: {summary[:200]}")
    # #2973 — le recensement des non-ancrées fait partie du run, pas de
    # l'analyse de traces a posteriori.
    if hasattr(state, "record_anchor_census"):
        state.record_anchor_census()


def _write_propositional_to_state(output: Any, state: Any, ctx: dict[str, Any]) -> None:
    """Write propositional logic analysis results to UnifiedAnalysisState.

    #1208 (FP-10): forward the real PySAT model + axiom/query counts so the
    persisted entry carries a genuine solver witness (not a fabricated
    ``{p1: True}`` placeholder).
    """
    if not output or not isinstance(output, dict):
        return
    formulas = output.get("formulas", [])
    # Three states, never two (#1650): an absent ``satisfiable`` (or an explicit
    # None) means the reasoner did not decide — folding it onto False would make
    # "the prover said nothing" indistinguishable from "the prover said no".
    satisfiable = output.get("satisfiable")
    model = output.get("model", {})
    if not isinstance(formulas, list):
        formulas = []
    if not isinstance(model, dict):
        model = {}
    kwargs: dict[str, Any] = {}
    if "axiom_count" in output:
        kwargs["axiom_count"] = output["axiom_count"]
    if "query_count" in output:
        kwargs["query_count"] = output["query_count"]
    if output.get("message"):
        kwargs["message"] = output["message"]
    state.add_propositional_analysis_result(formulas, satisfiable, model, **kwargs)
    # #3122 — the PL twin of the #3107 attach: the verdict carries its own
    # cause (a minimal unsatisfiable core, classified by the shared fol_cause
    # vocabulary) and each formula the unit it was translated from. Stated
    # only when the invoke-callable computed them; a cause belongs to an
    # UNSAT verdict only, and misaligned sources are dropped, never padded.
    cause = output.get("consistency_cause")
    sources = output.get("formula_sources")
    entries = getattr(state, "propositional_analysis_results", None)
    if isinstance(entries, list) and entries and isinstance(entries[-1], dict):
        if isinstance(cause, dict) and cause:
            entries[-1]["consistency_cause"] = cause
        if isinstance(sources, list) and len(sources) == len(formulas) and any(sources):
            entries[-1]["formula_sources"] = sources


def _attach_conclusion_census(entries: Any, output: Any) -> None:
    """#3545 — hang the conclusion query's census on the last FOL entry.

    The census is counts plus ONE closed word naming the first gate that
    emptied ``inferences`` (``_empty_conclusion_census``): an empty list alone
    could not say whether the marker rule, the translator or the solver had
    emptied it. ``_write_fol_to_state`` and the conversational FOL enrichment
    (which appends its entry directly) both end here, so the census sits beside
    the records it explains on every entry a phase wrote. Nothing is added
    when the output carries none: an entry from an older producer must not
    grow an empty census that would read as a measurement.
    """

    census = output.get("conclusion_query") if isinstance(output, dict) else None
    if not (isinstance(census, dict) and census):
        return
    if isinstance(entries, list) and entries and isinstance(entries[-1], dict):
        entries[-1]["conclusion_query"] = dict(census)


def _write_fol_to_state(output: Any, state: Any, ctx: dict[str, Any]) -> None:
    """Write FOL reasoning results to UnifiedAnalysisState."""
    if not output or not isinstance(output, dict):
        return
    formulas = output.get("formulas", [])
    consistent = output.get("consistent")  # None = unverified, True/False = verified
    inferences = output.get("inferences", [])
    confidence = output.get("confidence", 0.0)
    if not isinstance(formulas, list):
        formulas = []
    if not isinstance(inferences, list):
        inferences = []
    if not isinstance(confidence, (int, float)):
        confidence = 0.0
    # Preserve None (unverified) vs True (consistent) vs False (inconsistent).
    # bool(None) == False would silently conflate "unknown" with "inconsistent" (#1019).
    fol_status = output.get("fol_status")
    raw_msg = output.get("message")
    # Track B #1278: surface the honest status token when the FOL axis is
    # unavailable (no-translation / parse-fail), so the restitution can mark
    # it honestly instead of silence or a fabricated "consistent" finding
    # (#1019). Decided/unverified keep the prover's own message.
    if isinstance(fol_status, str) and fol_status.startswith("unavailable:"):
        status_message: Optional[str] = fol_status
    elif isinstance(raw_msg, str):
        status_message = raw_msg
    else:
        status_message = None
    state.add_fol_analysis_result(
        formulas,
        consistent if consistent is not None else None,
        inferences,
        float(confidence),
        message=status_message,
    )
    # #3107 — the verdict carries its own cause and each formula the unit it
    # came from. ``_invoke_fol_reasoning`` states both only for an INCONSISTENT
    # theory (there is no cause to state otherwise, and an empty one on a
    # consistent theory would read as a cause). Attached to the entry just
    # appended — the canonical list every reader consumes.
    cause = output.get("consistency_cause")
    sources = output.get("formula_sources")
    entries = getattr(state, "fol_analysis_results", None)
    if isinstance(entries, list) and entries and isinstance(entries[-1], dict):
        if isinstance(cause, dict) and cause:
            entries[-1]["consistency_cause"] = cause
        if isinstance(sources, list) and len(sources) == len(formulas) and any(sources):
            entries[-1]["formula_sources"] = sources
    # #3545 — the conclusion query's census, beside the records it explains.
    _attach_conclusion_census(entries, output)
    # Store FOL signature metadata (#348)
    fol_signature = output.get("fol_signature", [])
    if isinstance(fol_signature, list) and fol_signature:
        if not hasattr(state, "fol_signature"):
            state.fol_signature = fol_signature
        else:
            state.fol_signature = fol_signature


def _write_modal_to_state(output: Any, state: Any, ctx: dict[str, Any]) -> None:
    """Write modal logic analysis results to UnifiedAnalysisState."""
    if not output or not isinstance(output, dict):
        return
    formulas = output.get("formulas", [])
    # Three states, never two (#1650): ``valid`` is None when the solver could
    # not decide (no-translation / no-solver), True/False when it did. An absent
    # key must not fold onto False — the modal reader (Acte II) already
    # classifies ``valid is None`` as degraded.
    valid = output.get("valid")
    modalities = output.get("modalities", [])
    if not isinstance(formulas, list):
        formulas = []
    if not isinstance(modalities, list):
        modalities = []
    # Track C #1279: surface the honest status token when the modal axis is
    # unavailable (no-translation / no-solver OOM), mirroring the FOL writer
    # (#1278). A decided/unverified verdict keeps the solver's own message.
    modal_status = output.get("modal_status")
    raw_msg = output.get("message")
    if isinstance(modal_status, str) and modal_status.startswith("unavailable:"):
        status_message: Optional[str] = modal_status
    elif isinstance(raw_msg, str):
        status_message = raw_msg
    else:
        status_message = None
    state.add_modal_analysis_result(
        formulas,
        valid,
        modalities,
        message=status_message,
        # #3121: the producer names what it decided; the reader words the
        # verdict by this, not by the ``valid`` key's name.
        decided_property=output.get("decided_property"),
    )


def _write_nl_to_logic_to_state(output: Any, state: Any, ctx: dict[str, Any]) -> None:
    """Write NL-to-formal-logic translation results to UnifiedAnalysisState (#173)."""
    if not output or not isinstance(output, dict):
        return
    translations = output.get("translations", [])
    if not isinstance(translations, list):
        return
    for t in translations:
        if isinstance(t, dict) and t.get("formula"):
            state.add_nl_to_logic_translation(
                original_text=t.get("original_text", ""),
                formula=t.get("formula", ""),
                logic_type=t.get("logic_type", "propositional"),
                # Three states (#1650): is_valid is the translation-validation
                # verdict; absent/None means the validation never ran, not that
                # the translation failed validation.
                is_valid=t.get("is_valid"),
                variables=t.get("variables", {}),
                confidence=float(t.get("confidence", 0.0)),
            )


def _carry_attack_retention(state: Any, df_id: str, output: Any) -> None:
    """#1698 (R791 item 1): carry the #1704 submitted/retained/dropped
    accounting onto the CURATED ``dung_frameworks`` entry.

    The honest report lives on the invoke output (persisted in bulk under
    ``formal_synthesis_reports[*].phase_results.<axe>``); the curated writer
    projects a frozen subset ``{name, arguments, attacks, extensions}`` and was
    dropping the declaration, so a reader of the surface the conclusion reads
    (``dung_frameworks``) could not distinguish "the text carried no conflict"
    from "15 edges submitted, all rejected". Same three keys, same names,
    top-level peers of ``attacks`` — zero reader migration. Absent keys ⇒
    nothing carried (the writer boundary never synthesises an accounting the
    producer did not make).
    """
    if not isinstance(output, dict) or state is None:
        return
    base_keys = ("attacks_submitted", "attacks_retained", "attacks_dropped")
    if not all(k in output for k in base_keys):
        return
    # R791 item 2: the per-nature split rides along (counts only — the CA:
    # sources themselves are corpus text and never leave the producer).
    all_keys = base_keys + (
        "attacks_submitted_fallacy",
        "attacks_dropped_fallacy",
        "attacks_submitted_ca",
        "attacks_dropped_ca",
        "attacks_submitted_other",
        "attacks_dropped_other",
    )
    entry = getattr(state, "dung_frameworks", {}).get(df_id)
    if not isinstance(entry, dict):
        return
    for k in all_keys:
        if isinstance(output.get(k), int):
            entry[k] = output[k]


def _acceptance_member_lists(extensions: Any) -> List[List[str]]:
    """Flatten the acceptance-extension shapes the annotated writers produce
    into plain member lists: dung ``{sem: [members]}`` and setaf/weighted
    ``[ [members], ... ]``. Social ranking/scores, empty and malformed shapes
    return ``[]`` — the contradiction guard needs comparable member sets."""
    out: List[List[str]] = []
    if isinstance(extensions, dict):
        for v in extensions.values():
            if isinstance(v, list):
                if v and all(isinstance(x, str) for x in v):
                    out.append(v)
                else:
                    out.extend(m for m in v if isinstance(m, list) and m)
    elif isinstance(extensions, list):
        out.extend(m for m in extensions if isinstance(m, list) and m)
    return out


def _guard_attack_contradiction(
    state: Any, df_id: str, output: Any, arguments: Any
) -> None:
    """#1698 DoD item 4 — internal-contradiction guard.

    A framework that RETAINED edges (``attacks_retained > 0``) yet whose
    acceptance extensions all return the full argument inventory is internally
    contradictory: with a live edge, no Dung-family semantics accepts every
    member (the edge's target is attacked, hence excluded or at least never
    conflict-free with the full set). Detect it rather than publish it as a
    normal verdict: flag the curated entry and trace.

    Anti-pendule: ``attacks_submitted > 0`` with ``attacks_retained == 0`` is
    NOT a contradiction — that is #1704's honest empty report doing its job
    (the edges never reached the evaluated graph). The guard fires only when
    an edge is actually IN the frame while every acceptance semantics still
    accepts everything.
    """
    if not isinstance(output, dict) or state is None:
        return
    retained = output.get("attacks_retained", 0)
    if not isinstance(retained, int) or retained <= 0:
        return
    entry = getattr(state, "dung_frameworks", {}).get(df_id)
    if not isinstance(entry, dict):
        return
    member_lists = _acceptance_member_lists(output.get("extensions"))
    if not member_lists:
        return
    arg_set = {str(a) for a in (arguments or []) if isinstance(a, str)}
    if not arg_set:
        return
    if all({str(m) for m in members} == arg_set for members in member_lists):
        entry["internal_contradiction"] = True
        add_trace = getattr(state, "add_trace_entry", None)
        if callable(add_trace):
            add_trace(
                phase="dung",
                agent="AttackContradictionGuard",
                reacts_to=["extract", "counter"],
                summary=(
                    f"Cadre {entry.get('name', df_id)}: {retained} arête(s) dans "
                    f"le cadre mais toutes les sémantiques d'acceptation rendent "
                    f"l'inventaire complet — contradiction interne détectée, "
                    f"non publiée comme résultat sain (#1698)."
                ),
            )


def _write_dung_extensions_to_state(
    output: Any, state: Any, ctx: dict[str, Any]
) -> None:
    """Write Dung extension computation results to UnifiedAnalysisState.

    #3008 — the frame's arguments are the units' ``arg_N`` ids, minted by the
    same builder as ``identified_arguments``; the texts travel in
    ``argument_labels``. A payload whose arguments are NOT ids while the state
    holds units is a producer REGRESSION (the pre-fix graph was keyed by free
    text: 0/7 exact joins to the units on the measured real state) — refuse
    it, the reader contract (``native_dung``: opaque arg_id) is not
    negotiable. A payload that NAMES its id-absence
    (``argument_ids_absent_reason``) is the honest degradation, not a
    regression: it writes, marked — a named absence is not a hidden one
    (#1019).
    """
    if not output or not isinstance(output, dict):
        return
    semantics = str(output.get("semantics", "preferred"))
    extensions = output.get("extensions", {})
    all_extensions = output.get("all_extensions", {})
    arguments = output.get("arguments", [])
    attacks = output.get("attacks", [])
    labels = output.get("argument_labels")
    labels = labels if isinstance(labels, dict) and labels else None
    absent_reason = output.get("argument_ids_absent_reason")
    absent_reason = str(absent_reason) if absent_reason else None

    identified = getattr(state, "identified_arguments", None)
    if (
        isinstance(identified, dict)
        and identified
        and absent_reason is None
        and isinstance(arguments, list)
    ):
        non_id = [
            a for a in arguments if not (isinstance(a, str) and ARG_ID_RE.match(a))
        ]
        if non_id:
            raise ValueError(
                f"#3008: refusing to curate a Dung framework whose arguments "
                f"are not unit ids while identified_arguments holds "
                f"{len(identified)} unit(s) — the reader contract "
                f"(native_dung: opaque arg_id) requires arg_N nodes; first "
                f"offender: {str(non_id[0])[:60]!r}"
            )

    # Store primary framework with actual arguments and attacks
    df_ids = [
        state.add_dung_framework(
            name=f"verification_{semantics}",
            arguments=arguments if isinstance(arguments, list) else [],
            attacks=attacks if isinstance(attacks, list) else [],
            extensions=extensions if isinstance(extensions, dict) else {},
            argument_labels=labels,
            argument_ids_absent_reason=absent_reason,
            **_identity_counts(output),
            **_relation_counts_field(output, "dung_counts"),
        )
    ]
    # Store additional semantics if computed
    if isinstance(all_extensions, dict):
        for sem, ext in all_extensions.items():
            if sem != semantics and isinstance(ext, dict) and ext:
                df_ids.append(
                    state.add_dung_framework(
                        name=f"verification_{sem}",
                        arguments=arguments if isinstance(arguments, list) else [],
                        attacks=attacks if isinstance(attacks, list) else [],
                        extensions=ext,
                        argument_labels=labels,
                        argument_ids_absent_reason=absent_reason,
                        **_identity_counts(output),
                        **_relation_counts_field(output, "dung_counts"),
                    )
                )
    # #1698 (R791 item 1): the honest submitted/retained/dropped accounting
    # reaches the curated surface the conclusion reads, not only the invoke
    # output — and the internal-contradiction guard runs on each entry.
    for df_id in df_ids:
        _carry_attack_retention(state, df_id, output)
        _guard_attack_contradiction(state, df_id, output, arguments)


def _write_dung_arbitration_to_state(
    output: Any, state: Any, ctx: dict[str, Any]
) -> None:
    """Write the Dung-arbitration verdict to UnifiedAnalysisState (#1501 PR2, DoD #4).

    The formal verdict (surviving / eliminated candidates + grounded attacks) is
    stored as a Dung framework named ``dung_arbitration`` via the existing
    ``add_dung_framework`` hook — the sibling pattern used by the SetAF/ABA/Dung
    writers, where formalism-specifics are stuffed into the ``extensions`` dict.
    A trace entry is added so the verdict is auditable in the analysis timeline.

    Passthrough (``enabled=False``) and honest-absent verdicts are still recorded
    (the stage RAN), but carry ``honest_absent=True`` so a downstream report can
    tell "arbitration found nothing genuine to decide" from "arbitration altered
    nothing because it was off".
    """
    if not output or not isinstance(output, dict):
        return
    verdict = output.get("verdict")
    if not isinstance(verdict, dict):
        return
    surviving = verdict.get("surviving_ids") or []
    eliminated = verdict.get("eliminated_ids") or {}
    attacks = verdict.get("attacks") or []
    # Opaque candidate ids are the AF's arguments; attacks are [src, tgt] pairs.
    arguments = [str(c) for c in surviving] + [str(c) for c in eliminated]
    attack_pairs = [
        [str(pair[0]), str(pair[1])]
        for pair in attacks
        if isinstance(pair, (list, tuple)) and len(pair) >= 2
    ]
    # #2928 — candidate provenance (id → family + target unit), so the
    # statement a render builds can name families and units instead of the
    # opaque ids the solver speaks. Stored only as produced; an absent or
    # malformed list stays empty (the note then falls back to its
    # opaque-ids form, never fabricates).
    provenance_raw = output.get("candidates_provenance")
    provenance = (
        [
            {
                "id": str(p.get("id") or ""),
                "family": str(p.get("family") or ""),
                "fallacy_type": str(p.get("fallacy_type") or ""),
                "taxonomy_path": str(p.get("taxonomy_path") or ""),
                "target_argument": str(p.get("target_argument") or ""),
            }
            for p in provenance_raw
            if isinstance(p, dict) and p.get("id")
        ]
        if isinstance(provenance_raw, list)
        else []
    )
    state.add_dung_framework(
        name="dung_arbitration",
        arguments=arguments,
        attacks=attack_pairs,
        extensions={
            "surviving_ids": [str(c) for c in surviving],
            "eliminated_ids": {str(k): str(v) for k, v in eliminated.items()},
            "honest_absent": bool(verdict.get("honest_absent", False)),
            "enabled": bool(verdict.get("enabled", False)),
            "input_count": int(verdict.get("input_count", 0)),
            "surviving_count": int(verdict.get("surviving_count", 0)),
            "candidates_provenance": provenance,
        },
    )
    if verdict.get("enabled"):
        state.add_trace_entry(
            phase="dung_arbitration",
            agent="DungArbitrationStage",
            reacts_to=["hierarchical_fallacy"],
            summary=(
                f"Grounded arbitration: {len(surviving)} surviving, "
                f"{len(eliminated)} eliminated"
                + (
                    " (honest-absent: no genuine attack)"
                    if verdict.get("honest_absent")
                    else ""
                )
            ),
        )


def _write_formal_synthesis_to_state(
    output: Any, state: Any, ctx: dict[str, Any]
) -> None:
    """Write formal synthesis report to UnifiedAnalysisState."""
    if not output or not isinstance(output, dict):
        return
    summary = str(output.get("summary", ""))
    phase_results = output.get("phase_results", {})
    overall_validity = output.get("overall_validity", 0.0)
    if not isinstance(phase_results, dict):
        phase_results = {}
    if not isinstance(overall_validity, (int, float)):
        overall_validity = 0.0
    # #2970 item 2: the population the figure was computed over travels with
    # it, so a reader of the state re-derives overall_validity instead of
    # trusting it (mean of the per-result scores). A key the producer did not
    # emit stays absent — the entry keeps its former shape — and a malformed
    # value is dropped rather than propagated into the state.
    decided_results = output.get("decided_results")
    if not isinstance(decided_results, list):
        decided_results = None
    not_evaluated = output.get("not_evaluated")
    if not isinstance(not_evaluated, list):
        not_evaluated = None
    state.add_formal_synthesis_report(
        summary,
        phase_results,
        float(overall_validity),
        decided_results=decided_results,
        not_evaluated=not_evaluated,
    )


def _write_dl_to_state(output: Any, state: Any, ctx: dict[str, Any]) -> None:
    """Write Description Logic results to UnifiedAnalysisState (#86).

    #1693: the TBox/ABox the reasoner worked over used to be dropped at the
    invoke boundary (only ``tbox_size``/``abox_size`` survived). The invoke now
    carries them as ``input_ontology`` (named for what they are — provenance,
    not reasoner output, anti-#1019), and this writer attaches them as a
    strictly-additive ``formalism_specific`` sidecar on the FOL entry. The
    native projection (formulas/consistent/confidence) is untouched; the
    sidecar is absent when the invoke produced no ontology (empty lists ⇒ no
    key, so an entry from a pre-#1693 or empty-context run is indistinguishable
    from one where the reasoner saw no axioms). The sidecar is scrubbed on
    export (sanitize_state pass 5f) because the axioms are NL→DL translations
    of source claim text.
    """
    if not output or not isinstance(output, dict):
        return
    consistent = output.get("consistent")  # None = unverified (#1019)
    message = str(output.get("message", ""))
    ontology = output.get("input_ontology")
    # #2970: no positive DL verdict without an understood input. The 06/10
    # doc_A run fed the reasoner an empty KB (0 TBox, 0 ABox), got the
    # vacuous "Knowledge base is consistent", and this writer projected it
    # as ``fol_1.consistent=True``. The provenance ontology the invoke
    # carries (#1693) is the evidence: all three lists empty — or the
    # producer itself says ``status: not_evaluated`` — means nothing was
    # decided over. The guest entry carries None (not evaluated), never a
    # fabricated True.
    kb_has_axioms = isinstance(ontology, dict) and any(
        isinstance(ontology.get(k), list) and ontology.get(k)
        for k in ("tbox", "abox_concepts", "abox_roles")
    )
    if consistent is True and (
        output.get("status") == "not_evaluated"
        or (isinstance(ontology, dict) and not kb_has_axioms)
    ):
        consistent = None
    # Preserve None (unverified) vs True (consistent) vs False (inconsistent).
    if consistent is None:
        confidence = 0.0
    else:
        confidence = 1.0 if consistent else 0.0
    state.add_fol_analysis_result(
        formulas=[f"DL: {message}"],
        consistent=consistent,
        inferences=[],
        confidence=confidence,
    )
    if isinstance(ontology, dict):
        sidecar = {
            k: list(v)
            for k, v in (
                ("tbox", ontology.get("tbox")),
                ("abox_concepts", ontology.get("abox_concepts")),
                ("abox_roles", ontology.get("abox_roles")),
            )
            if isinstance(v, list)
        }
        if sidecar and state.fol_analysis_results:
            state.fol_analysis_results[-1]["formalism_specific"] = sidecar


def _write_cl_to_state(output: Any, state: Any, ctx: dict[str, Any]) -> None:
    """Write Conditional Logic results to UnifiedAnalysisState (#86)."""
    if not output or not isinstance(output, dict):
        return
    # Three states (#1650): ``entailed`` is the Conditional-Logic verdict (the
    # query follows from the conditionals); absent/None means the reasoner did
    # not decide. The CL entry is a guest in the PL container
    # (_is_guest_formal_entry excludes it from host-PL counts) — the field must
    # still carry None rather than a fabricated False.
    entailed = output.get("entailed")
    message = str(output.get("message", ""))
    num = output.get("num_conditionals", 0)
    conditionals = output.get("input_conditionals")
    # #2970: no positive CL verdict without an understood input. The 06/10
    # doc_A run had 0 conditionals and no query; the invoke's old no-query
    # branch answered ``entailed=True`` ("No query specified") and this
    # writer projected it as ``pl_2.satisfiable=True``. An empty conditional
    # set (#1693 provenance) or a ``status: not_evaluated`` producer means
    # nothing was asked of anything: the guest entry carries None.
    if entailed is True and (
        output.get("status") == "not_evaluated"
        or (isinstance(conditionals, list) and not conditionals)
    ):
        entailed = None
    state.add_propositional_analysis_result(
        formulas=[f"CL({num} conditionals): {message}"],
        satisfiable=entailed,
        model={},
    )
    # #1693: carry the INPUT conditionals the reasoner worked over as a
    # strictly-additive ``formalism_specific`` sidecar (named provenance — see
    # _write_dl_to_state). Absent when the invoke produced no list (empty ⇒ no
    # key, same theatre-guard as QBF/DL). Scrubbed on export (pass 5f).
    if (
        isinstance(conditionals, list)
        and conditionals
        and state.propositional_analysis_results
    ):
        state.propositional_analysis_results[-1]["formalism_specific"] = {
            "conditionals": list(conditionals),
        }


def _write_sat_to_state(output: Any, state: Any, ctx: dict[str, Any]) -> None:
    """Write SAT solver results to UnifiedAnalysisState (#86)."""
    if not output or not isinstance(output, dict):
        return
    # Three states (#1650): ``satisfiable`` is None when the SAT backend is
    # unavailable (the producer emits ``satisfiable: None`` on PySAT absence) —
    # folding it onto False would make "no solver ran" indistinguishable from
    # "the formula set is UNSAT", and the old formula string claimed exactly
    # that. The mus branch is a decided verdict (MUS found unsat subsets), so it
    # keeps its explicit False.
    is_sat = output.get("satisfiable")
    model = output.get("model") or {}
    mode = output.get("mode", "solve")
    if mode == "mus":
        mus_count = output.get("mus_count", 0)
        state.add_propositional_analysis_result(
            formulas=[f"SAT/MUS: {mus_count} minimal unsatisfiable subsets"],
            satisfiable=False,
            model={},
        )
    else:
        sat_label = (
            "SAT" if is_sat is True else ("UNSAT" if is_sat is False else "indéterminé")
        )
        # #2344: the producer names why it did not decide (``error``, e.g. the
        # backend is not installed). Kept as the entry's ``message``, the field
        # the restitution reads for the cause; dropped, an undecided SAT entry
        # carried no reason at all.
        state.add_propositional_analysis_result(
            formulas=[f"SAT: {sat_label}"],
            satisfiable=is_sat,
            model=model if isinstance(model, dict) else {},
            message=output.get("error") or None,
        )


def _write_setaf_to_state(output: Any, state: Any, ctx: dict[str, Any]) -> None:
    """Write SetAF results to UnifiedAnalysisState (#87).

    #1648 Wave-2 site 2: SetAF's distinctive piece of data is the
    *joint* attack list (``List[{attackers: List[str], target: str}]``) that
    the handler computes and the writer used to drop on the floor
    (handler at ``setaf_handler.py:120-131`` returns it; writer at
    ``state_writers.py:1303-1313`` discarded it with the comment "set
    attacks don't map to binary attacks"). The native Dung projection
    cannot store joint attacks in its binary ``attacks`` field, so we
    attach a strictly-additive ``formalism_specific`` sidecar to the
    entry dict without touching the ``attacks`` / ``extensions`` /
    ``arguments`` projections. The 12 readers of ``dung_frameworks``
    (pattern_mining, deep_synthesis_agent, act2/3 restitution,
    visualization, …) are not migrated: a downstream reader that wants
    the joint attacks reads
    ``entry["formalism_specific"]["set_attacks"]``.
    """
    _record_structured_arg_status(state, "setaf_reasoning", output, ctx)
    if not output or not isinstance(output, dict):
        return
    df_id = state.add_dung_framework(
        name=f"setaf_{output.get('semantics', 'grounded')}",
        arguments=output.get("arguments", []),
        attacks=[],  # set attacks don't map to binary attacks
        extensions={"setaf_extensions": output.get("extensions", [])},
        argument_labels=output.get("argument_labels") or None,
        argument_ids_absent_reason=output.get("argument_ids_absent_reason"),
        **_identity_counts(output),
    )
    # #1648 Wave-2 sidecar: preserve the joint attacks the handler
    # returns under ``output["attacks"]``. Empty list ⇒ sidecar stays
    # absent (no ``formalism_specific`` key — empty handler output is
    # indistinguishable from a handler that never ran, so we don't
    # synthesize a key).
    set_attacks = output.get("attacks")
    if isinstance(set_attacks, list) and set_attacks:
        # Defensive: each entry must be a dict with ``attackers`` and
        # ``target`` keys; drop malformed entries rather than crash the
        # writer boundary.
        sanitised = [
            dict(a)
            for a in set_attacks
            if isinstance(a, dict)
            and isinstance(a.get("attackers"), list)
            and isinstance(a.get("target"), str)
        ]
        if sanitised:
            state.dung_frameworks[df_id]["formalism_specific"] = {
                "set_attacks": sanitised,
            }
    # #1698 (R791 item 1): carry the honest accounting onto the curated entry.
    _carry_attack_retention(state, df_id, output)
    _guard_attack_contradiction(state, df_id, output, output.get("arguments", []))


def _write_weighted_to_state(output: Any, state: Any, ctx: dict[str, Any]) -> None:
    """Write Weighted AF results to UnifiedAnalysisState (#87).

    #1648 Wave-2 site 3: Weighted AF's distinctive piece of data is the
    *numeric weight* on each attack (``List[{source, target, weight}]``,
    plus ``weight_statistics: {min, max, avg}``) that the handler computes
    at ``weighted_handler.py:139-144`` and the writer used to drop on the
    floor by projecting to ``[src, tgt]`` pairs only. The native Dung
    projection carries the binary attack but has no slot for the weight,
    so we attach a strictly-additive ``formalism_specific`` sidecar to
    the entry dict without touching the ``attacks`` / ``extensions`` /
    ``arguments`` projections. The 12 readers of ``dung_frameworks``
    (pattern_mining, deep_synthesis_agent, act2/3 restitution,
    visualization, …) are not migrated: a downstream reader that wants
    the weights reads ``entry["formalism_specific"]["attack_weights"]``
    (and optionally ``entry["formalism_specific"]["weight_statistics"]``).
    """
    _record_structured_arg_status(state, "weighted_argumentation", output, ctx)
    if not output or not isinstance(output, dict):
        return
    df_id = state.add_dung_framework(
        name=f"weighted_{output.get('semantics', 'grounded')}",
        arguments=output.get("arguments", []),
        attacks=[
            [a.get("source", ""), a.get("target", "")]
            for a in output.get("attacks", [])
            if isinstance(a, dict)
        ],
        extensions={"weighted_extensions": output.get("extensions", [])},
        argument_labels=output.get("argument_labels") or None,
        argument_ids_absent_reason=output.get("argument_ids_absent_reason"),
        **_identity_counts(output),
        **_relation_counts_field(output, "weighted_counts"),
    )
    # #1648 Wave-2 sidecar: preserve the per-attack weight the handler
    # returns under ``output["attacks"]`` (and the aggregate statistics
    # of those weights). Empty list ⇒ sidecar stays absent (no
    # ``formalism_specific`` key — empty handler output is
    # indistinguishable from a handler that never ran, so we don't
    # synthesize a key).
    weighted_attacks = output.get("attacks")
    sidecar: dict[str, Any] = {}
    if isinstance(weighted_attacks, list) and weighted_attacks:
        # Defensive: each entry must be a dict with ``source`` (str)
        # and ``target`` (str) and a numeric ``weight``; drop malformed
        # entries rather than crash the writer boundary.
        sanitised = [
            {"source": a["source"], "target": a["target"], "weight": float(a["weight"])}
            for a in weighted_attacks
            if isinstance(a, dict)
            and isinstance(a.get("source"), str)
            and isinstance(a.get("target"), str)
            and isinstance(a.get("weight"), (int, float))
        ]
        if sanitised:
            sidecar["attack_weights"] = sanitised
    weight_stats = output.get("weight_statistics")
    if isinstance(weight_stats, dict) and weight_stats:
        # Sanitise: keep only numeric min/max/avg if present.
        stats_clean: dict[str, float] = {}
        for key in ("min_weight", "max_weight", "avg_weight"):
            val = weight_stats.get(key)
            if isinstance(val, (int, float)):
                stats_clean[key] = float(val)
        if stats_clean:
            sidecar["weight_statistics"] = stats_clean
    if sidecar:
        state.dung_frameworks[df_id]["formalism_specific"] = sidecar
    # #1698 (R791 item 1): carry the honest accounting onto the curated entry.
    _carry_attack_retention(state, df_id, output)
    _guard_attack_contradiction(state, df_id, output, output.get("arguments", []))


def _write_social_to_state(output: Any, state: Any, ctx: dict[str, Any]) -> None:
    """Write Social AF results to UnifiedAnalysisState (#87)."""
    if not output or not isinstance(output, dict):
        return
    ranking = output.get("ranking", [])
    scores = output.get("scores", {})
    df_id = state.add_dung_framework(
        name="social_af",
        arguments=output.get("arguments", []),
        attacks=output.get("attacks", []),
        extensions={"social_ranking": ranking, "social_scores": scores},
        argument_labels=output.get("argument_labels") or None,
        argument_ids_absent_reason=output.get("argument_ids_absent_reason"),
        **_identity_counts(output),
    )
    # #1698 (R791 item 1): carry the honest accounting onto the curated entry
    # (no contradiction guard: social has ranking/scores, not acceptance
    # extensions — _acceptance_member_lists yields nothing to compare).
    _carry_attack_retention(state, df_id, output)


def _write_eaf_to_state(output: Any, state: Any, ctx: dict[str, Any]) -> None:
    """Write EAF results to UnifiedAnalysisState (#88).

    #1648 Wave-2 site 4: EAF's distinctive piece of data is the
    *per-agent epistemic beliefs* dict (``Dict[agent_name, List[arg_name]]``)
    that the handler computes at ``eaf_handler.py:118`` and the writer
    used to drop on the floor. The native Dung projection carries the
    binary attack graph but has no slot for the multi-agent belief map,
    so we attach a strictly-additive ``formalism_specific`` sidecar to
    the entry dict without touching the ``attacks`` / ``extensions`` /
    ``arguments`` projections. The 12 readers of ``dung_frameworks``
    (pattern_mining, deep_synthesis_agent, act2/3 restitution,
    visualization, …) are not migrated: a downstream reader that wants
    the per-agent beliefs reads
    ``entry["formalism_specific"]["epistemic_beliefs"]``.
    """
    if not output or not isinstance(output, dict):
        return
    df_id = state.add_dung_framework(
        name=f"eaf_{output.get('semantics', 'grounded')}",
        arguments=output.get("arguments", []),
        attacks=[a for a in output.get("attacks", []) if isinstance(a, list)],
        extensions={"eaf_extensions": output.get("extensions", [])},
        argument_labels=output.get("argument_labels") or None,
        argument_ids_absent_reason=output.get("argument_ids_absent_reason"),
        **_identity_counts(output),
    )
    # #1648 Wave-2 sidecar: preserve the per-agent epistemic beliefs the
    # handler returns under ``output["epistemic_beliefs"]``. Empty dict
    # ⇒ sidecar stays absent (no ``formalism_specific`` key — empty
    # handler output is indistinguishable from a handler that never ran,
    # so we don't synthesize a key).
    beliefs = output.get("epistemic_beliefs")
    if isinstance(beliefs, dict) and beliefs:
        # Defensive: each value must be a list of strings; drop
        # malformed entries rather than crash the writer boundary.
        sanitised: dict[str, list[str]] = {
            str(agent): [arg for arg in args if isinstance(arg, str)]
            for agent, args in beliefs.items()
            if isinstance(args, list)
        }
        if sanitised:
            state.dung_frameworks[df_id]["formalism_specific"] = {
                "epistemic_beliefs": sanitised,
            }
    agent_extensions = output.get("agent_extensions")
    if isinstance(agent_extensions, dict) and agent_extensions:
        sanitised_extensions = {
            str(agent): [
                [arg for arg in extension if isinstance(arg, str)]
                for extension in extensions
                if isinstance(extension, list)
            ]
            for agent, extensions in agent_extensions.items()
            if isinstance(extensions, list)
        }
        if sanitised_extensions:
            sidecar = state.dung_frameworks[df_id].setdefault("formalism_specific", {})
            sidecar["agent_extensions"] = sanitised_extensions


def _write_delp_to_state(output: Any, state: Any, ctx: dict[str, Any]) -> None:
    """Write DeLP results to UnifiedAnalysisState (#89).

    #1648 Wave-2 site 5: DeLP's distinctive pieces of data are the
    *defeasible program* (``output["program"]`` — the rule source the
    handler parsed at ``delp_handler.py:134``), its size
    (``output["program_size"]``), and the *comparison criterion* used for
    dialectical reasoning (``output["criterion"]`` — e.g.
    ``generalized_specificity``, ``delp_handler.py:121``). The writer used
    to keep only ``query_results`` (the YES/NO/UNDECIDED verdicts) and drop
    the program + criterion entirely — the deepest flattening in the
    inventory (Section 2.4): the whole formalism reduced to query verdicts,
    with no trace of what was reasoned over or how. The native Dung
    projection has no slot for a defeasible program or a comparison
    criterion, so we attach a strictly-additive ``formalism_specific``
    sidecar to the entry dict without touching the ``attacks`` /
    ``extensions`` / ``arguments`` projections.
    """
    if not output or not isinstance(output, dict):
        return
    query_results = output.get("query_results", [])
    df_id = state.add_dung_framework(
        name="delp_analysis",
        arguments=[],
        attacks=[],
        extensions={"delp_query_results": query_results},
    )
    # #1648 Wave-2 sidecar: preserve the defeasible program + comparison
    # criterion the handler returns. Absent program AND criterion ⇒ sidecar
    # stays absent (no ``formalism_specific`` key — empty handler output is
    # indistinguishable from a handler that never ran, so we don't
    # synthesize a key). Each field is carried independently so partial
    # output never produces phantom-None keys (anti-#1019).
    program = output.get("program")
    criterion = output.get("criterion")
    sidecar: dict[str, Any] = {}
    if program:
        sidecar["delp_arguments"] = program
        size = output.get("program_size")
        if isinstance(size, int):
            sidecar["program_size"] = size
    if criterion:
        sidecar["criterion"] = criterion
    if sidecar:
        state.dung_frameworks[df_id]["formalism_specific"] = sidecar


def _write_qbf_to_state(output: Any, state: Any, ctx: dict[str, Any]) -> None:
    """Write QBF results to UnifiedAnalysisState (#90).

    #1648 Wave-2 site 8: QBF's distinctive piece of data is the *alternating
    quantifier prefix* (``output["quantifiers"]`` —
    ``List[{"type": "forall"|"exists", "vars": [...]}]``) that the handler
    returns at ``qbf_handler.py:167-174`` and ``_invoke_qbf`` passes through
    unchanged (``invoke_callables.py:4536``). The writer used to keep only
    ``f"QBF: {formula}"`` + the boolean ``valid`` and drop the quantifier
    structure entirely — flattening a PSPACE-hard alternating-quantifier
    problem to a single SAT boolean. The native propositional projection
    (``formulas`` / ``satisfiable`` / ``model``) has no slot for the prefix,
    so we attach a strictly-additive ``formalism_specific`` sidecar to the
    entry dict without touching those projections.

    Privacy: QBF quantifiers are formal logical symbols (a quantifier type
    + variable names like ``x``/``y``), not source-derived prose, so the
    sidecar is opaque even though ``propositional_analysis_results`` is not
    a ``sanitize_state`` scrub target (the formula string already rides in
    ``formulas`` regardless of this sidecar).
    """
    if not output or not isinstance(output, dict):
        return
    # Three states (#1650): ``valid`` is the QBF validity verdict; the producer
    # emits ``valid: None`` when the QBF analysis failed (native fallback
    # error), so an absent key must not fold onto False. The QBF entry is a
    # guest in the PL container (_is_guest_formal_entry) — the field still
    # carries the honest tri-state value.
    # #2970: a ``status: not_evaluated`` producer (no formula in context —
    # the old invoke fed the document header and wrote "QBF VALID" over it)
    # is named in the entry itself; an empty formula line would read as a
    # decision over nothing.
    if output.get("status") == "not_evaluated":
        formulas_line = (
            f"QBF: not evaluated — {output.get('message', 'no formula supplied')}"
        )
    else:
        formulas_line = f"QBF: {output.get('formula', '')}"
    state.add_propositional_analysis_result(
        formulas=[formulas_line],
        satisfiable=output.get("valid"),
        model={},
    )
    # #1648 Wave-2 sidecar: preserve the quantifier prefix the handler
    # returns under ``output["quantifiers"]``. Absent/empty ⇒ sidecar stays
    # absent (no ``formalism_specific`` key — empty handler output is
    # indistinguishable from a handler that never ran, so we don't
    # synthesize a key).
    quantifiers = output.get("quantifiers")
    if isinstance(quantifiers, list) and quantifiers:
        # Defensive: each entry must be a dict with a str ``type`` and a
        # list ``vars``; drop malformed entries rather than crash the
        # writer boundary.
        sanitised = [
            {
                "type": str(q["type"]),
                "vars": [v for v in q["vars"] if isinstance(v, str)],
            }
            for q in quantifiers
            if isinstance(q, dict)
            and isinstance(q.get("type"), str)
            and isinstance(q.get("vars"), list)
        ]
        if sanitised:
            state.propositional_analysis_results[-1]["formalism_specific"] = {
                "qbf_quantifiers": sanitised,
            }


def _write_collaborative_analysis_to_state(
    output: Any, state: Any, ctx: dict[str, Any]
) -> None:
    """Write collaborative multi-agent debate results to state (#175)."""
    from argumentation_analysis.orchestration.collaborative_debate import (
        _write_collaborative_to_state,
    )

    _write_collaborative_to_state(output, state, ctx)


def _write_narrative_synthesis_to_state(
    output: Any, state: Any, ctx: dict[str, Any]
) -> None:
    """Write narrative synthesis results to UnifiedAnalysisState (#351)."""
    if not output or not isinstance(output, dict):
        return
    narrative = output.get("narrative", "")
    if isinstance(narrative, str) and narrative:
        state.narrative_synthesis = narrative


def _write_deep_synthesis_to_state(
    output: Any, state: Any, ctx: dict[str, Any]
) -> None:
    """Write the DeepSynthesisAgent grounded synthesis to UnifiedAnalysisState.

    D1b (#1167 / Epic #1165): the spectacular workflow runs the
    ``deep_synthesis`` phase (DeepSynthesisAgent, ~74s, LLM-conducted grounded
    FB-18 synthesis with [artifact:] citations + value-gates) but no writer
    existed in ``CAPABILITY_STATE_WRITERS`` — the output was dropped and
    ``state.narrative_synthesis`` stayed empty, so Acte III (which reads it
    via ``getattr(state, "narrative_synthesis", None)``) never saw the most
    global component. This writer surfaces it.

    The agent output (see ``_invoke_deep_synthesis``) carries:
      - ``grounded_synthesis`` — the grounded FB-18 prose (the headline);
      - ``value_gates`` — VG1-4 dict (persisted onto workflow_results when
        present, the state has no dedicated attr);
      - ``report`` — the full structured report (kept available on the state
        trace for downstream consumers).
    Empty/unavailable results are left as the empty default so the gap is
    reported honestly (fail-loud, #1108/#1019 — never fabricate here).

    Workflow disjointness (double-writer note): both this writer and
    ``_write_narrative_synthesis_to_state`` (the ``full`` path) set
    ``state.narrative_synthesis``. They are never active in the same run —
    ``narrative_synthesis`` was removed from the ``spectacular`` workflow
    (#1119, replaced by this ``deep_synthesis`` successor), while ``full``
    keeps the sequential ``narrative_synthesis`` phase. So at most one writer
    fires per workflow. No execution guard is added: the disjointness lives
    in the workflow phase sets, and a guard here would duplicate that
    contract (anti-pendule).
    """
    if not output or not isinstance(output, dict):
        return
    grounded = output.get("grounded_synthesis", "")
    if isinstance(grounded, str) and grounded.strip():
        state.narrative_synthesis = grounded
    # Persist the value-gates verdict where the state supports it. The state
    # has no dedicated value_gates attr; workflow_results is the generic bag.
    value_gates = output.get("value_gates")
    if isinstance(value_gates, dict) and value_gates:
        try:
            existing = getattr(state, "workflow_results", None)
            if isinstance(existing, dict):
                existing["deep_synthesis_value_gates"] = value_gates
        except Exception:  # noqa: BLE001 — non-fatal: state may lock the attr
            # Side-channel only (narrative_synthesis is the headline and is
            # already set above); trace at debug so a state-lock regression
            # stays diagnosable rather than silently swallowed.
            logger.debug(
                "deep_synthesis value_gates persistence skipped", exc_info=True
            )


def _write_act2_narrative_to_state(
    output: Any, state: Any, ctx: dict[str, Any]
) -> None:
    """Write the Acte II dialectical narrative to UnifiedAnalysisState (#1137).

    Populates ``state.act2_narrative`` — the key the R6 renderer consumes for
    ``RestitutionActs.act2_narrative``. Empty/unavailable results are left as
    the empty default so the renderer reports the gap honestly (fail-loud,
    #1108/#1019 — never fabricate a narrative here).
    """
    if not output or not isinstance(output, dict):
        return
    narrative = output.get("act2_narrative", "")
    if output.get("status") == "refused":
        # Do not let a previous successful act hide this invocation's refusal.
        state.act2_narrative = ""
    elif isinstance(narrative, str) and narrative:
        state.act2_narrative = narrative
    # #1608 — persist the degradation motifs so they reach the state instead
    # of dying in the return value (the acts return ``degraded`` as a dict;
    # the invoker surfaces it as ``degraded_reasons``).
    _persist_act_degraded_reasons(state, "act2_narrative", output)


def _persist_act_degraded_reasons(state: Any, capability: str, output: Any) -> None:
    """Persist an act's degradation motifs into ``restitution_acts_degraded``.

    Anti-pendule (#1608): only populated when the act genuinely recorded
    motifs (non-empty dict) — an act that succeeded is never marked degraded
    by default. No-op on states that predate the field (defensive).
    """
    if not isinstance(output, dict):
        return
    reasons = output.get("degraded_reasons")
    if not isinstance(reasons, dict):
        return
    rstd = getattr(state, "restitution_acts_degraded", None)
    if not isinstance(rstd, dict):
        return
    if reasons:
        rstd[capability] = dict(reasons)
    elif output.get("status") == "woven" and output.get(capability):
        # A later clean act supersedes this capability's old failure only.
        rstd.pop(capability, None)


def _write_act1_framing_to_state(output: Any, state: Any, ctx: dict[str, Any]) -> None:
    """Write the Acte I framing narrative to UnifiedAnalysisState (#1136).

    Populates ``state.act1_framing`` — the key the R6 renderer consumes for
    ``RestitutionActs.act1_framing``. Empty/unavailable results are left as the
    empty default so the renderer reports the gap honestly (fail-loud,
    #1108/#1019 — never fabricate a framing here).
    """
    if not output or not isinstance(output, dict):
        return
    narrative = output.get("act1_framing", "")
    if output.get("status") == "refused":
        state.act1_framing = ""
        if hasattr(state, "interpretive_question"):
            state.interpretive_question = ""
        if hasattr(state, "announced_checks"):
            state.announced_checks = []
    elif isinstance(narrative, str) and narrative:
        state.act1_framing = narrative
    # #1914 — the interpretive question the framing closed on rides the same
    # output; persisted onto the state for build_act3_evidence to read (the
    # carrier between the act that poses and the act that answers).
    question = output.get("interpretive_question", "")
    if (
        isinstance(question, str)
        and question
        and hasattr(state, "interpretive_question")
    ):
        state.interpretive_question = question
    # #3432 (ask 3) — the framing's announced points ride the same output; the
    # carrier is what lets Acte III close each one (verdict, or say it was not
    # reached). A list that carries nothing writes nothing: the default stays
    # empty, which reads as "the framing announced none" (honest absence).
    announced = output.get("announced_checks", [])
    if (
        isinstance(announced, (list, tuple))
        and announced
        and hasattr(state, "announced_checks")
    ):
        state.announced_checks = [str(check) for check in announced if check]
    _persist_act_degraded_reasons(state, "act1_framing", output)  # #1608 motifs


def _write_act3_conclusion_to_state(
    output: Any, state: Any, ctx: dict[str, Any]
) -> None:
    """Write the Acte III actionable conclusion to UnifiedAnalysisState (#1138).

    Populates ``state.act3_conclusion`` — the key the R6 renderer consumes for
    ``RestitutionActs.act3_conclusion``. Empty/unavailable results are left as
    the empty default so the renderer reports the gap honestly (fail-loud,
    #1108/#1019 — never fabricate a conclusion here).
    """
    if not output or not isinstance(output, dict):
        return
    narrative = output.get("act3_conclusion", "")
    if output.get("status") == "refused":
        state.act3_conclusion = ""
    elif isinstance(narrative, str) and narrative:
        state.act3_conclusion = narrative
    # #3748 — the record the act was printed from. The invoker already left it on
    # the state it read; this is what a recorded act's payload goes through.
    checks = output.get("blind_spot_checks")
    if isinstance(checks, dict) and checks:
        state.blind_spot_checks = checks
    # #4090 — same road for the check on the openings of the three acts.
    openings = output.get("opening_checks")
    if isinstance(openings, dict) and openings:
        state.opening_checks = openings
    _persist_act_degraded_reasons(state, "act3_conclusion", output)  # #1608 motifs


def _write_text_to_kb_to_state(output: Any, state: Any, ctx: dict[str, Any]) -> None:
    """Write TextToKB extraction results to UnifiedAnalysisState (#506, #2970).

    #2970: ``belief_candidates`` are natural-language sentences. Storing them
    under ``logic_type="fol"`` made the deep synthesis count 87 prose lines
    as formal belief sets — half of the 182 "formal findings" on the 06/10
    doc_A run. They are kept (real extracted data, distinct from the
    ``arguments`` population above) but labelled ``"nl"``: a non-formal
    sentence is not a fol belief set, and ``_build_formal_findings``
    excludes ``"nl"`` from the formal count.

    History, for the record (#2970, Cleanup Gate): this writer used to also
    persist ``{"arguments", "belief_candidates", "fol_signature"}`` under
    ``state.knowledge_base`` — dead from birth (afa5b3236): the state class
    never declared the field, ``hasattr`` was always False in production,
    and only MagicMock states in tests ever received it. Removed together
    with the ``tweety_formulas_from_kb`` twin in
    ``_write_kb_to_tweety_to_state``.
    """
    if not output or not isinstance(output, dict):
        return

    arguments = output.get("arguments", [])
    belief_candidates = output.get("belief_candidates", [])

    add_arg = getattr(state, "add_argument", None)
    if callable(add_arg):
        # #3584 — same form gate as the llm_extract writer: a chunk that is
        # entirely a scene line / speaker tag / timestamp holds no proposition
        # and is not minted, whoever the producer is. Chunks that carry real
        # text (the whole point of the split) are untouched.
        from argumentation_analysis.core.shared_state import non_propositional_form

        refused_kb: dict[str, int] = {}
        for arg_data in arguments:
            if isinstance(arg_data, dict):
                text = arg_data.get("text", "")
                # #2973 (Expected 2) — the heuristic producer records the
                # position it extracted each unit FROM at split time; the
                # stated offset is used directly (``add_argument`` only
                # searches when the producer could not state one).
                stated = arg_data.get("text_offset")
                if isinstance(stated, bool) or not isinstance(stated, int):
                    stated = None
            else:
                text = str(arg_data)
                stated = None
            if text:
                # #3584 — the form gate, before the mint.
                _form = non_propositional_form(text)
                if _form:
                    refused_kb[_form] = refused_kb.get(_form, 0) + 1
                    continue
                # #2850 slice A — the second producer, named: kb_heuristic
                # units are whole-text paragraph splits, so their own text is
                # the find key. Both producers now land in identified_arguments
                # WITH provenance instead of anonymously under one key.
                arg_id = add_arg(text, producer="kb_heuristic", offset=stated)
                # Review #2887 point (a): every unit with a named offset gets
                # its anchored assert, BOTH producers — before this, the move
                # population was the LLM head alone (the 3,000-char extract
                # window), and the Acte II thread read only the head however
                # it was sampled. The unit's own text is the find key here,
                # exactly the anchor rule the provenance side-table uses.
                _record_assert_move(state, arg_id, text, state.raw_text or "")
        if refused_kb:
            _parts = " ".join(f"{cls}={n}" for cls, n in sorted(refused_kb.items()))
            state.add_task(
                f"[extraction_refused] {sum(refused_kb.values())} unit(s) not "
                f"minted — non-propositional form (#3584, kb_heuristic): {_parts}"
            )
        # #2973 — ce writer est le deuxième producteur de population : le
        # recensement des non-ancrées couvre désormais TOUTE la table de
        # provenance (les deux producteurs), pas la sienne seule.
        if hasattr(state, "record_anchor_census"):
            state.record_anchor_census()

    add_bs = getattr(state, "add_belief_set", None)
    if callable(add_bs):
        for belief_text in belief_candidates:
            if isinstance(belief_text, str) and belief_text.strip():
                # "nl", not "fol" — see the docstring (#2970).
                add_bs("nl", belief_text)


def _write_kb_to_tweety_to_state(output: Any, state: Any, ctx: dict[str, Any]) -> None:
    """Write KBToTweety translation results to UnifiedAnalysisState (#506, #2970).

    The live production here is the belief-set population from the plugin's
    ``formulas`` — the only consumer of the translation on the analysis path.

    #2970: a formula the plugin marked ``is_valid=False`` (#1777 — parse
    failure) is not a formal result and does not reach ``belief_sets``. On
    the 06/10 doc_A run the writer stored all 87 formulas including the 7
    invalid ones — and those 7 were, once re-read downstream, the 42
    fol_handler ERROR lines of the run log.
    #3135: since the first-token FOL template was removed, ``formulas`` only
    ever carries what a translator produced — the writer's contract is
    unchanged (nothing without a formula arrives), so no code changes here;
    the belief candidates stay ``nl`` upstream and the phase reports its
    ``not_translated_count``.

    History, for the record (#1643): this writer used to also persist an
    audit payload under ``state.tweety_formulas_from_kb`` carrying the
    plugin's ``dung_framework`` / ``aspic_system`` with error-dict refusal.
    That branch was dead in production from its birth (afa5b3236): the
    state class never declared the field, so ``hasattr`` was False on every
    real run and only MagicMock states in tests ever received it — a
    surface only tests call (#1842 doctrine). Removed by #2970 under the
    Cleanup Gate; the refusal contract it encoded had no production reader
    to protect. The ``knowledge_base`` twin in
    ``_write_text_to_kb_to_state`` went the same way.
    """
    if not output or not isinstance(output, dict):
        return

    formulas = output.get("formulas", [])

    add_bs = getattr(state, "add_belief_set", None)
    if callable(add_bs):
        for f in formulas:
            formula = f.get("formula", "") if isinstance(f, dict) else str(f)
            logic_type = (
                f.get("logic_type", "propositional")
                if isinstance(f, dict)
                else "propositional"
            )
            # #2970: is_valid=False (#1777 parse failure) never reaches
            # belief_sets — see the docstring. None (not measured) and True
            # pass; only the explicit parse failure is refused.
            is_valid = f.get("is_valid") if isinstance(f, dict) else None
            if formula and is_valid is not False:
                add_bs(logic_type, formula)


def _write_tweety_interpretation_to_state(
    output: Any, state: Any, ctx: dict[str, Any]
) -> None:
    """Write TweetyInterpretation NL results to UnifiedAnalysisState (#506)."""
    if not output or not isinstance(output, dict):
        return

    interpretation = output.get("interpretation", "")
    if isinstance(interpretation, str) and interpretation:
        add_extract = getattr(state, "add_extract", None)
        if callable(add_extract):
            add_extract("formal_interpretation", interpretation)
        elif hasattr(state, "formal_interpretation"):
            state.formal_interpretation = interpretation


def _external_provenance(output: dict[str, Any]) -> Optional[str]:
    """Solver provenance line for the canonical entry's ``message`` (#1635).

    The external-solver verdict now rides the same ``message`` field the
    FOL/PL/modal writers use for honest status (#1278/#1279), so every
    downstream consumer can tell an external-solver decision from a
    pipeline-internal one without polling side-channel keys.
    """
    solver = output.get("solver") or "none"
    raw_msg = output.get("message")
    provenance = f"external solver ({solver})"
    if isinstance(raw_msg, str) and raw_msg:
        return f"{provenance}: {raw_msg}"
    return provenance


def _normalized_formulas(formulas: Any) -> List[str]:
    """Comparable form of a formula list (#3106) — whitespace only."""
    if not isinstance(formulas, list):
        return []
    return [str(f).strip() for f in formulas]


def _attach_external_recheck(
    state: Any,
    list_attr: str,
    verdict_key: str,
    source_key: str,
    default_source: str,
    formulas: Any,
    verdict: Optional[bool],
    solver: str,
    provenance: str,
    displaced_cause_key: Optional[str] = None,
) -> bool:
    """Attach a re-check to the analysis it re-ran; False when none holds it.

    An agent and an external solver can run the SAME formula list: the second
    decision used to append a second analysis, so every reader that counts
    entries counted two and the synthesis presented them as agreeing checks.
    One formula set is one analysis — the re-check rides the entry it re-ran,
    in ``external_checks``, naming its solver and whether it agrees.

    #3106/#3108 fixed this on the FOL leg; #3121 found the modal sibling
    untouched because the rule lived in a FOL-only copy. The rule is ONE
    helper now, parameterized by the state list and the verdict key it
    carries — FOL (``fol_analysis_results`` / ``consistent``) and modal
    (``modal_analysis_results`` / ``valid``) both route through it.

    Tri-state (#1019): ``agrees`` is None when either side did not decide. The
    external verdict wins in the two cases the dispatch names — it diverges from
    the entry's own verdict, or the entry decided nothing — because a real
    prover's answer is a decision that must not stay invisible to readers. The
    verdict it displaced is kept in ``superseded_verdict`` (with its source), so
    the disagreement is recorded rather than erased. When both sides agree, the
    entry's verdict stands untouched. A degraded external answer (None) never
    displaces anything.

    #3107 (FOL only, via ``displaced_cause_key``): a stated cause belongs to
    the verdict that carries it. Promoting the external verdict moves the
    displaced entry's cause into ``superseded_verdict``; the carrying external
    verdict states none, because no prover produced one — silence is honest,
    an inherited cause is not.
    """
    entries = getattr(state, list_attr, None)
    if not isinstance(entries, list):
        return False
    wanted = _normalized_formulas(formulas)
    if not wanted:
        # A degenerate (empty) list identifies no analysis: attaching there
        # would merge unrelated degraded entries, so it appends like any
        # other set.
        return False
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        if _normalized_formulas(entry.get("formulas")) != wanted:
            continue
        previous = entry.get(verdict_key)
        agrees = (
            None if previous is None or verdict is None else bool(previous == verdict)
        )
        checks = entry.get("external_checks")
        if not isinstance(checks, list):
            checks = []
        checks.append(
            {
                "solver": solver,
                verdict_key: verdict,
                "agrees": agrees,
                "message": provenance,
            }
        )
        entry["external_checks"] = checks
        # Divergence or an undecided entry: the prover's decision carries (#3106).
        if verdict is not None and verdict != previous:
            # The cause traveled with the displaced verdict, not with the key
            # (#3107): it says why THAT verdict read against the KB.
            displaced_cause = (
                entry.pop(displaced_cause_key, None) if displaced_cause_key else None
            )
            if previous is not None:
                entry["superseded_verdict"] = {
                    verdict_key: previous,
                    "source": entry.get(source_key) or default_source,
                }
                if displaced_cause:
                    entry["superseded_verdict"]["cause"] = displaced_cause
            entry[verdict_key] = verdict
            entry[source_key] = f"external:{solver}"
        return True
    return False


def _write_external_fol_solver_to_state(
    output: Any, state: Any, ctx: dict[str, Any]
) -> None:
    """Write external FOL solver results to UnifiedAnalysisState (#504, #982, #1635).

    The verdict lands as a canonical ``fol_analysis_results`` list entry via
    ``add_fol_analysis_result`` — the one form every reader (appendix axis
    status, Acte II) consumes. The previous writers had two branches, both dead
    on a real run: the dict-state branch wrote ``external_fol_solver`` (a key no
    reader polls) and the state branch was gated on
    ``isinstance(state.fol_analysis_results, dict)``, always False for the
    canonical ``List`` attribute. ``consistent`` stays tri-state (#1019): None
    (degraded) appends an honest entry, it does not vanish.

    #3106: when the checked formula list is one an entry already holds, this is
    a re-check of that theory, not a second theory — it attaches through the
    shared :func:`_attach_external_recheck`. Only a different formula set
    appends.
    """
    if not output or not isinstance(output, dict):
        return
    formulas = output.get("formulas", [])
    if not isinstance(formulas, list):
        formulas = []
    solver = str(output.get("solver") or "none")
    provenance = _external_provenance(output) or f"external solver ({solver})"
    if _attach_external_recheck(
        state,
        "fol_analysis_results",
        "consistent",
        "consistent_source",
        "fol_agent",
        formulas,
        output.get("consistent"),
        solver,
        provenance,
        displaced_cause_key="consistency_cause",
    ):
        return
    state.add_fol_analysis_result(
        formulas,
        output.get("consistent"),
        [],
        0.0,
        message=provenance,
    )


def _write_external_modal_solver_to_state(
    output: Any, state: Any, ctx: dict[str, Any]
) -> None:
    """Write external modal solver results to UnifiedAnalysisState (#504, #982, #1635).

    Canonical ``modal_analysis_results`` list entry via
    ``add_modal_analysis_result``, mirroring the FOL twin: the old
    ``external_modal_solver`` / ``external_valid`` dict writes were dead on a
    real run (no reader, wrong ``isinstance`` gate). ``valid`` stays tri-state
    (#1019/#1650): a degraded None appends, never collapses to False.

    #3121: when the checked formula list is one an entry already holds, this
    is a re-check of that KB, not a second analysis — it attaches through the
    SAME shared :func:`_attach_external_recheck` the FOL leg uses (#3106's
    rule; the modal sibling was missed because the rule lived in a FOL-only
    copy). Only a different formula set appends, and an appended entry
    carries ``decided_property`` — what the prover decided (KB consistency on
    every decided branch), so no reader has to guess it from the ``valid``
    key's name.
    """
    if not output or not isinstance(output, dict):
        return
    # #4454: the « not asked » answer is not a verdict — the lane decided
    # nothing (the base holds no modal operator), so the state gets nothing.
    # The sibling phase keeps its own record of the question that was not
    # asked; this writer stays silent and says why it wrote nothing.
    modal_status = output.get("modal_status")
    if isinstance(modal_status, str) and modal_status.startswith("not-asked:"):
        logger.info(
            "External modal solver: %s — no verdict was decided, nothing is "
            "written to the state (#4454).",
            modal_status,
        )
        return
    formulas = output.get("formulas", [])
    if not isinstance(formulas, list):
        formulas = []
    modalities = output.get("modalities", [])
    if not isinstance(modalities, list):
        modalities = []
    solver = str(output.get("solver") or "none")
    provenance = _external_provenance(output) or f"external solver ({solver})"
    if _attach_external_recheck(
        state,
        "modal_analysis_results",
        "valid",
        "valid_source",
        "modal_agent",
        formulas,
        output.get("valid"),
        solver,
        provenance,
    ):
        return
    state.add_modal_analysis_result(
        formulas,
        output.get("valid"),
        modalities,
        message=_external_provenance(output),
        decided_property=output.get("decided_property"),
    )


def _write_stakes_to_state(output: Any, state: Any, ctx: dict[str, Any]) -> None:
    """Write the Track TT #723 stakes & stakeholders extraction to state.

    ``_invoke_stakes_extractor`` landed with its state write inline — the
    only primary pipeline capability absent from ``CAPABILITY_STATE_WRITERS``,
    so the workflow executor did not recognise it as primary
    (``test_capability_duality_invariant`` red since #723; the integration
    suite is not in CI, so nothing flagged it). Extracted per the D1b
    precedent (#1167 ``_write_deep_synthesis_to_state``): the writer rebuilds
    ``state.stakes_and_stakeholders`` from the invoke output, which carries
    the four schema keys defined at ``shared_state`` init. An error output
    (direct call without shared state) leaves the honest empty default —
    never fabricate stakes (#1019).

    Double-write note: the invoke calls this writer inline so its direct
    callers (``conversational_orchestrator`` post-processing) persist the
    result without going through the executor; the executor then calls it
    again via this registration after the phase completes. The second write
    is an idempotent overwrite of the same four values — no guard added, the
    same-value disjointness argument as ``_write_deep_synthesis_to_state``.
    """
    if not output or not isinstance(output, dict) or "error" in output:
        return
    stakes = output.get("stakes", [])
    stakeholders = output.get("stakeholders", [])
    record: Dict[str, Any] = {
        "stakes": stakes,
        "stakeholders": stakeholders,
        "rhetorical_register": output.get("rhetorical_register", ""),
        "discursive_arena": output.get("discursive_arena", ""),
    }
    # #3989 — the confrontation's record, BESIDE the arena and only when it
    # ran: the same convention as ``historical_context.place`` (the key exists
    # only when it carries something). The four keys above keep their shape.
    raw_text = (
        str(state.get("raw_text") or "")
        if isinstance(state, dict)
        else str(getattr(state, "raw_text", "") or "")
    )
    check = confront_arena_place(raw_text, str(record["discursive_arena"] or ""))
    if check is not None:
        record[ARENA_PLACE_CHECK_KEY] = check.to_state()
    if isinstance(state, dict):
        state["stakes_and_stakeholders"] = record
    elif hasattr(state, "stakes_and_stakeholders"):
        state.stakes_and_stakeholders = record
        # #3747 — the speaker may be named here for the first time: a fallacy
        # record that names him as the third party he reports is re-read.
        settle_reported_moves(state)


def _persisted_status(output: dict[str, Any]) -> str:
    """R1142 (#3395) — the status a persona/reading writer persists.

    The old shared guard skipped every payload carrying ``error``, which made
    the failure branch unreachable: a read that ran and failed left the
    ``no_llm`` default on the state, and the render said "nobody read" about
    a read that did. A payload the producer discriminated carries its own
    ``status``; the invoke's own error dict (its one failure shape, e.g. no
    shared state) carries none and is coerced to ``llm_error`` — the only
    honest discrimination of "ran and failed". Callers skip only what is not
    a dict at all.
    """
    if "error" in output:
        return str(output.get("status") or "llm_error")
    return str(output.get("status") or "")


def _write_historical_context_to_state(
    output: Any, state: Any, ctx: dict[str, Any]
) -> None:
    """Persist the historian persona's read on ``state.historical_context`` (#3377).

    The write keeps the discriminated ``status`` so a render can say "no read"
    instead of showing an empty situation as a finding, and re-stamps ``basis``
    from the constant rather than trusting the payload: the one guarantee this
    producer exists for is that its output is model knowledge. R1142: a
    payload the invoke flagged as failed is PERSISTED (status ``llm_error``),
    not skipped — the state must not keep claiming nobody ran.
    """
    if not output or not isinstance(output, dict):
        return
    from argumentation_analysis.agents.core.context import MODEL_KNOWLEDGE_BASIS

    payload = {
        "situation": output.get("situation", ""),
        # #3432 ask 2 — the thesis's historical blind spot rides the read it
        # belongs to: a named field of the persona, labelled model knowledge
        # by the dict-level ``basis`` and by the Act III block that renders it.
        "blind_spot": output.get("blind_spot", ""),
        "items": output.get("items", []),
        "status": _persisted_status(output),
        "basis": MODEL_KNOWLEDGE_BASIS,
    }
    # #3479 — the deterministic dating degradation rides the read it belongs
    # to, present only when the confrontation fired (same convention as the
    # historian's own ``to_state``: absence of the key IS the not-degraded
    # state, so it is never written empty).
    if output.get("dating"):
        payload["dating"] = output["dating"]
    # #3555 — same convention for the venue: written only when the
    # deterministic confrontation fired, so an absent key is the consistent
    # state and nothing downstream has to read an empty dict as a finding.
    if output.get("place"):
        payload["place"] = output["place"]
    # #4442 — the country and the decade or the century, when the model gave
    # them in that form and the document's own dates allow them.
    if output.get("setting"):
        payload["setting"] = output["setting"]
    # #4442 — same convention: which fields lost a statement, and the details
    # the document does not hold. Never the withdrawn sentence.
    if output.get("withdrawn"):
        payload["withdrawn"] = output["withdrawn"]
    # #3576 — same convention for the second chance and the parse cause: each
    # key is written only when it carries something, so a first-try success
    # persists the pre-#3576 shape byte for byte.
    if output.get("attempts"):
        payload["attempts"] = output["attempts"]
    if output.get("error"):
        payload["error"] = output["error"]
    if output.get("parse_failure"):
        payload["parse_failure"] = output["parse_failure"]
    # #3599 — the failure marker rides the read it belongs to: the invoke
    # stamps ``degraded``/``degraded_reason`` on a read that ran and failed,
    # and the payload rebuild here used to drop both, so the state kept
    # nothing but the status. Same conditional convention as the keys above:
    # an absent key IS the not-degraded state.
    if output.get("degraded"):
        payload["degraded"] = True
    if output.get("degraded_reason"):
        payload["degraded_reason"] = output["degraded_reason"]
    if isinstance(state, dict):
        state["historical_context"] = payload
    elif hasattr(state, "historical_context"):
        state.historical_context = payload


def _write_strategic_read_to_state(
    output: Any, state: Any, ctx: dict[str, Any]
) -> None:
    """Persist the strategist persona's read on ``state.strategic_read`` (#3377).

    ``game`` travels with its computed content untouched — it is the engine's
    output, not the model's prose, and rewriting it here would break the
    provenance the render relies on to tell the two apart. R1142: a payload
    the invoke flagged as failed is PERSISTED (status ``llm_error``), not
    skipped — same father as the historian and first-reading writers.
    """
    if not output or not isinstance(output, dict):
        return
    from argumentation_analysis.agents.core.context import MODEL_KNOWLEDGE_BASIS

    payload = {
        "players": output.get("players", []),
        "options": output.get("options", []),
        "preferences": output.get("preferences", {}),
        # #3432 ask 2 — the thesis's strategic blind spot, same landing rule
        # as the historian's: a named field of the persona's read.
        "blind_spot": output.get("blind_spot", ""),
        "reading": output.get("reading", ""),
        "game": output.get("game", {}),
        "status": _persisted_status(output),
        "basis": MODEL_KNOWLEDGE_BASIS,
    }
    # #3576 — the second chance and the parse cause ride the read they belong
    # to, written only when they carry something (same convention as the
    # historian's ``dating``/``place``: an absent key is the pre-#3576 state).
    if output.get("attempts"):
        payload["attempts"] = output["attempts"]
    if output.get("error"):
        payload["error"] = output["error"]
    if output.get("parse_failure"):
        payload["parse_failure"] = output["parse_failure"]
    # #3599 — the failure marker rides the read it belongs to (same
    # convention, same father as the historian's): the invoke stamps
    # ``degraded``/``degraded_reason`` on a read that ran and failed, and the
    # rebuild above dropped both — the state kept the status and nothing
    # else, so the arm's health had no marker to read.
    if output.get("degraded"):
        payload["degraded"] = True
    if output.get("degraded_reason"):
        payload["degraded_reason"] = output["degraded_reason"]
    if isinstance(state, dict):
        state["strategic_read"] = payload
    elif hasattr(state, "strategic_read"):
        state.strategic_read = payload


def _write_first_reading_to_state(output: Any, state: Any, ctx: dict[str, Any]) -> None:
    """Persist the first reading on ``state.defining_moves`` (#3395).

    The moves are kept as the producer wrote them — each already verified
    against the document's text in memory, with its offset — and the payload is
    rebuilt here so the label and the empty default never depend on the model.
    The read scope travels untouched: ``whole_document`` is a measured claim the
    writers print, and recomputing it here would make it a second opinion.
    R1142: a failed read is PERSISTED with its discriminated status — the old
    ``"error" in output`` skip left the ``no_llm`` default, so the note's
    « lecture en échec » branch never fired in production.
    """
    if not output or not isinstance(output, dict):
        return
    from argumentation_analysis.agents.core.reading import FIRST_READING_BASIS

    moves = [m for m in (output.get("moves") or []) if isinstance(m, dict)]
    payload = {
        "moves": moves,
        "dropped_quotes": int(output.get("dropped_quotes") or 0),
        "status": _persisted_status(output),
        # Only when there IS one: the presence of the key is the failure
        # signal elsewhere (the #3377 convention this writer used to share).
        **({"error": output["error"]} if output.get("error") else {}),
        "read_scope": output.get("read_scope") or {},
        "basis": FIRST_READING_BASIS,
    }
    # #4037 — the producer's own optional keys cross when they carry
    # something, through the same presence convention: ``dropped_slots`` and
    # ``malformed_moves`` (#3415), the ``degraded`` cut marker (#3658) and
    # ``editorial_moves`` (#4037). The five recorded panel cycles of c24-c27b
    # carry none of them: the rebuild above dropped every one, so the note's
    # « thèse centrale : aucun geste retenu » line could not fire on a
    # recorded state — the producer wrote it and the writer lost it.
    malformed_moves = int(output.get("malformed_moves") or 0)
    if malformed_moves:
        payload["malformed_moves"] = malformed_moves
    dropped_slots = [
        dict(entry)
        for entry in (output.get("dropped_slots") or [])
        if isinstance(entry, dict)
    ]
    if dropped_slots:
        payload["dropped_slots"] = dropped_slots
    editorial_moves = int(output.get("editorial_moves") or 0)
    if editorial_moves:
        payload["editorial_moves"] = editorial_moves
    # #4037 review — the mixed-case count (a speaker move whose words a
    # bracketed note repeats too) crosses through the same presence
    # convention; the per-move ``quote_also_in_note`` flag rides in ``moves``
    # verbatim, like ``move_author``.
    quote_also_in_note_moves = int(output.get("quote_also_in_note_moves") or 0)
    if quote_also_in_note_moves:
        payload["quote_also_in_note_moves"] = quote_also_in_note_moves
    if output.get("degraded"):
        payload["degraded"] = True
        if output.get("degraded_reason"):
            payload["degraded_reason"] = output["degraded_reason"]
    if isinstance(state, dict):
        state["defining_moves"] = payload
    elif hasattr(state, "defining_moves"):
        state.defining_moves = payload


def _write_cross_passage_to_state(output: Any, state: Any, ctx: dict[str, Any]) -> None:
    """Persist the cross-passage consistency check (#3432 ask 6b).

    The producer's payload is kept as computed: the solver's verdict, the
    located pair (two verbatim quotes, two offsets), and the named absence
    when the check was not reached. No re-derivation here — the writer
    never re-decides a verdict, it only labels the record.
    """
    if not output or not isinstance(output, dict):
        return
    # #3488 item 113 — the producer's whole payload crosses, key for key:
    # ``candidate_pairs`` is the count that tells a ``checked`` record with
    # nothing to oppose from one with pairs opposed and none inconsistent.
    # A producer that never computed the count wrote no key (or ``None``):
    # the state says unknown, it never invents a measured zero.
    # #4062 — the retired fields: ``batches`` and
    # ``cross_batch_pairs_not_decided`` name a plan of several translation
    # lots that no longer exists (ONE call per document), and
    # ``single_passage_unsat`` made a translation failure a finding. They
    # are NOT written any more; a state recorded before the change still
    # carries them, and the note reads those. ``solo_unsat`` only COUNTS a
    # passage set aside, and ``pairs_not_decided`` names what no pair
    # verdict decided — the counts a ``checked`` status rests on.
    candidates = output.get("candidate_pairs")

    def _count_or_none(key: str) -> Optional[int]:
        """A count the producer did not compute stays unknown (``None``):
        the state never invents a measured zero (#3488 item 113)."""
        value = output.get(key)
        return None if value is None else int(value)

    payload = {
        "status": str(output.get("status") or "unreachable"),
        "reason": str(output.get("reason") or ""),
        "checked": int(output.get("checked") or 0),
        "dropped_formulas": int(output.get("dropped_formulas") or 0),
        "unquoted_slots": list(output.get("unquoted_slots") or []),
        "pairs_decided": int(output.get("pairs_decided") or 0),
        "findings": [f for f in (output.get("findings") or []) if isinstance(f, dict)],
        "solo_unsat": [str(i) for i in (output.get("solo_unsat") or [])],
        "pairs_not_decided": _count_or_none("pairs_not_decided"),
        "passages_left_out": _count_or_none("passages_left_out"),
        "links_count": _count_or_none("links_count"),
        "links_satisfiable": output.get("links_satisfiable"),
        "links_legible": output.get("links_legible"),
        "reply_cut": _count_or_none("reply_cut"),
        "candidate_pairs": None if candidates is None else int(candidates),
        "basis": "cross_passage_consistency",
    }
    if isinstance(state, dict):
        state["cross_passage_consistency"] = payload
    elif hasattr(state, "cross_passage_consistency"):
        state.cross_passage_consistency = payload


def _write_coverage_review_to_state(
    output: Any, state: Any, ctx: dict[str, Any]
) -> None:
    """Persist the coverage review (#3492).

    The producer's payload is kept as computed: which passages were named,
    each with its verified quote, its offset and what its lens answered. No
    re-derivation here — a writer that re-decided a routing verdict would be
    a second producer.
    """
    if not output or not isinstance(output, dict):
        return
    dropped = output.get("dropped")
    payload = {
        "status": str(output.get("status") or "no_llm"),
        "items": [i for i in (output.get("items") or []) if isinstance(i, dict)],
        "examined": int(output.get("examined") or 0),
        "candidates": int(output.get("candidates") or 0),
        "briefed": int(output.get("briefed") or 0),
        "dropped": dict(dropped) if isinstance(dropped, dict) else {},
        "reason": str(output.get("reason") or ""),
        "basis": "coverage_review",
    }
    if isinstance(state, dict):
        state["coverage_review"] = payload
    elif hasattr(state, "coverage_review"):
        state.coverage_review = payload


def _write_read_first_to_state(output: Any, state: Any, ctx: dict[str, Any]) -> None:
    """Persist the passages a reader is warned about first (#4138), as computed.

    An arm that is off leaves the constructor's record alone.
    """
    if not isinstance(output, dict) or output.get("status") in (None, "", "off"):
        return
    _write_record(state, "read_first", dict(output))


CAPABILITY_STATE_WRITERS: Dict[str, Any] = {
    "historical_context": _write_historical_context_to_state,
    "strategic_read": _write_strategic_read_to_state,
    "first_reading": _write_first_reading_to_state,
    "cross_passage_consistency": _write_cross_passage_to_state,
    "coverage_review": _write_coverage_review_to_state,
    "read_first": _write_read_first_to_state,
    "argument_quality": _write_quality_to_state,
    "counter_argument_generation": _write_counter_argument_to_state,
    "belief_maintenance": _write_jtms_to_state,
    "atms_reasoning": _write_atms_to_state,
    "adversarial_debate": _write_debate_to_state,
    "governance_simulation": _write_governance_to_state,
    "neural_fallacy_detection": _write_camembert_to_state,
    "semantic_indexing": _write_semantic_index_to_state,
    "speech_transcription": _write_speech_to_state,
    "ranking_semantics": _write_ranking_to_state,
    "aspic_plus_reasoning": _write_aspic_to_state,
    "belief_revision": _write_belief_revision_to_state,
    "dialogue_protocols": _write_dialogue_to_state,
    "probabilistic_argumentation": _write_probabilistic_to_state,
    "bipolar_argumentation": _write_bipolar_to_state,
    "aba_reasoning": _write_aba_to_state,
    "adf_reasoning": _write_adf_to_state,
    "asp_reasoning": _write_asp_to_state,
    "fact_extraction": _write_fact_extraction_to_state,
    "propositional_logic": _write_propositional_to_state,
    "fol_reasoning": _write_fol_to_state,
    "modal_logic": _write_modal_to_state,
    "dung_extensions": _write_dung_extensions_to_state,
    "dung_arbitration": _write_dung_arbitration_to_state,
    "formal_synthesis": _write_formal_synthesis_to_state,
    "hierarchical_fallacy_detection": _write_hierarchical_fallacy_to_state,
    "fallacy_winner_reading": _write_fallacy_winner_reading_to_state,
    "description_logic": _write_dl_to_state,
    "conditional_logic": _write_cl_to_state,
    "sat_solving": _write_sat_to_state,
    "setaf_reasoning": _write_setaf_to_state,
    "weighted_argumentation": _write_weighted_to_state,
    "social_argumentation": _write_social_to_state,
    "epistemic_argumentation": _write_eaf_to_state,
    "defeasible_logic": _write_delp_to_state,
    "qbf_reasoning": _write_qbf_to_state,
    "collaborative_analysis": _write_collaborative_analysis_to_state,
    "nl_to_logic_translation": _write_nl_to_logic_to_state,
    "narrative_synthesis": _write_narrative_synthesis_to_state,
    "deep_synthesis": _write_deep_synthesis_to_state,
    "act2_narrative": _write_act2_narrative_to_state,
    "act1_framing": _write_act1_framing_to_state,
    "act3_conclusion": _write_act3_conclusion_to_state,
    "nl_extraction": _write_text_to_kb_to_state,
    "stakes_extraction": _write_stakes_to_state,
    "kb_to_tweety": _write_kb_to_tweety_to_state,
    "formal_result_interpretation": _write_tweety_interpretation_to_state,
    "external_fol_solving": _write_external_fol_solver_to_state,
    "external_modal_solving": _write_external_modal_solver_to_state,
}
