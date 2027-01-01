"""Narrative Synthesis Plugin for Spectacular Analysis Pipeline (#351).

.. warning::
    **TEMPLATE-BASED (non-LLM) SUMMARY — NOT the analytical spectacular
    synthesis.** FB-31 #1108: this plugin weaves f-strings over state
    counts ("N arguments, M fallacies…") and so emits near-identical prose
    regardless of the input model — it is a *determinization residue*
    (#1109) that kills both richness and variance. It must NOT be mistaken
    for the LLM-conducted analysis. The reference analytical synthesis is
    ``DeepSynthesisAgent.grounded_transversal_synthesis`` (FB-18 #1039,
    fail-loud, value-gated) and Section 9 ``final_synthesis`` (FB-31,
    fail-loud ``final_synthesis_status``). This plugin stays for backward
    compatibility as a *template summary* only; do not wire it as the
    pipeline's "spectacular" deliverable.

Produces 1-2 paragraphs of human-readable narrative weaving together
results from all analysis KBs (fallacies, JTMS, ATMS, Dung, quality,
counter-arguments). Reads from UnifiedAnalysisState and generates
prose without LLM calls — purely template-based for reliability.

Track CC's ``narrate_convergence`` LLM prose layer was **retired** (#3266). It
had no production caller through the mounted path: ``_PLUGIN_REGISTRY`` builds
this plugin with no argument, so ``_kernel`` was always ``None`` and the layer
fell back to the template on every call anyway. Its grounded prompt builder
``_build_prose_prompt`` **stays** — it is the prompt a live path uses,
``DeepSynthesisAgent._llm_convergence_prose`` (#644), and the two prose
constants travel with it.
"""

from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from argumentation_analysis.core.modal_axis import modal_results_readable  # #4301
from argumentation_analysis.services.jtms.belief_names import is_discourse_belief

from argumentation_analysis.reporting.restitution.native_dung import (
    decode_native_dung,  # #1912: single shared native-Dung decoder (re-exported
)  # for traceability — same object the two act plugins delegate to)
from argumentation_analysis.reporting.restitution.unit_labels import (
    label_writer_prompt,  # #3296: the convergence block's ids ride the per-act
)  # letter table like every other writer-facing block

try:
    from semantic_kernel.functions import kernel_function

    SK_AVAILABLE = True
except ImportError:

    def kernel_function(name=None, description=None):
        def decorator(func):
            func._sk_function_name = name or func.__name__
            func._sk_function_description = description or func.__doc__
            return func

        return decorator

    SK_AVAILABLE = False


def build_narrative(state: Any) -> str:
    """Build a narrative synthesis paragraph from UnifiedAnalysisState.

    Weaves together results from quality, fallacies, counter-arguments,
    JTMS beliefs, ATMS contexts, Dung extensions, and formal logic into
    1-2 readable paragraphs. Each referenced field is cited naturally.
    """
    parts: List[str] = []

    # ── Quality scores ─────────────────────────────────────────────
    quality = getattr(state, "argument_quality_scores", {})
    if quality:
        scores = [v.get("overall", 0) for v in quality.values() if isinstance(v, dict)]
        if scores:
            avg = sum(scores) / len(scores)
            quality_desc = (
                f"L'evaluation de la qualite argumentative couvre "
                f"{len(quality)} argument(s), avec une note moyenne de "
                f"{avg:.1f}/5."
            )
            weak = [
                k
                for k, v in quality.items()
                if isinstance(v, dict) and v.get("overall", 0) < 3
            ]
            if weak:
                quality_desc += f" {len(weak)} argument(s) presentent des faiblesses significatives."
            parts.append(quality_desc)

    # ── Fallacies ──────────────────────────────────────────────────
    fallacies = getattr(state, "identified_fallacies", {})
    neural_fallacies = getattr(state, "neural_fallacy_scores", [])
    total_fallacies = len(fallacies) + len(neural_fallacies)
    if total_fallacies:
        types = [
            v.get("type", "inconnu") for v in fallacies.values() if isinstance(v, dict)
        ]
        types_str = ", ".join(set(types)) if types else f"{total_fallacies} sophisme(s)"
        fallacy_text = (
            f"L'analyse a detecte {total_fallacies} sophisme(s) "
            f"({types_str}), ce qui fragilise la structure argumentative."
        )
        parts.append(fallacy_text)

    # ── Counter-arguments ──────────────────────────────────────────
    # #1668 conclusion-side: ``strategy`` is free text emitted by the
    # collaborative_debate producer (91 CAs measured, 100% distinct values, 0
    # from any closed vocabulary). Enumerating the values via set()/join() (the
    # former "via {labels}" prose) presented rich rhetorical moves as a list of
    # named strategies, and the ``"general"`` default fabricated a label for an
    # absent key (#1019). The conclusion reports the honest count of
    # contestation points; the observed moves live with the counter-arguments
    # themselves, not categorised in the narrative.
    # #4176 — an objection not aimed at the speaker is not a point of contest.
    # Local import (#3640): the package of the agents loads the model stack.
    from argumentation_analysis.agents.core.counter_argument.objection_aim import (
        printable_counters,
    )

    counters = printable_counters(getattr(state, "counter_arguments", []))
    if counters:
        parts.append(
            f"Des contre-arguments ont ete generes, "
            f"identifiant {len(counters)} point(s) de contestation."
        )

    # ── JTMS beliefs ───────────────────────────────────────────────
    jtms_beliefs = getattr(state, "jtms_beliefs", {})
    if jtms_beliefs:
        valid_count = sum(
            1
            for v in jtms_beliefs.values()
            if isinstance(v, dict) and v.get("valid") is True
        )
        invalid_count = sum(
            1
            for v in jtms_beliefs.values()
            if isinstance(v, dict) and v.get("valid") is False
        )
        jtms_text = (
            f"Le systeme JTMS maintient {len(jtms_beliefs)} croyance(s): "
            f"{valid_count} valide(s), {invalid_count} rejetee(s)."
        )
        retraction_chain = getattr(state, "jtms_retraction_chain", [])
        if retraction_chain:
            # The engine's contradiction sentinel is bookkeeping, not a claim.
            cascade_count = sum(
                1
                for r in retraction_chain
                for belief in r.get("cascaded", [])
                if is_discourse_belief(belief)
            )
            jtms_text += (
                f" {len(retraction_chain)} retraction(s) en cascade ont ete observee(s), "
                f"affectant {cascade_count} croyance(s) dependante(s)."
            )
        parts.append(jtms_text)

    # ── ATMS multi-context ─────────────────────────────────────────
    atms_contexts = getattr(state, "atms_contexts", [])
    if atms_contexts:
        # #1650 (item 1): three states on the ``coherent`` field, mirroring
        # pattern_mining — never ``len - coherent`` (that two-state arithmetic
        # folds absent keys onto ``False``, diluting unclassifiable contexts
        # into the incoherent count). True => coherent, False => incoherent,
        # absent (or non-bool) => unclassifiable.
        coherent = 0
        incoherent = 0
        unclassified = 0
        for c in atms_contexts:
            if not isinstance(c, dict):
                continue
            if c.get("coherent") is True:
                coherent += 1
            elif c.get("coherent") is False:
                incoherent += 1
            else:
                unclassified += 1
        parts.append(
            # #1650: the hypothesis count is the size of a predefined probe
            # battery (a fixed menu of reading-hypotheses, capped in code), NOT
            # a measurement of how many readings the text admits. Say so, rather
            # than implying the count characterizes the corpus.
            f"L'analyse ATMS a teste une batterie de {len(atms_contexts)} "
            f"hypothese(s) de lecture predefinie(s): {coherent} coherente(s), "
            f"{incoherent} incoherente(s)."
            + (
                f" {unclassified} non classifiable(s) " f"(cle 'coherent' absente)."
                if unclassified
                else ""
            )
            + " Ce compte reflete la taille de la batterie de sondes, non un"
            f" denombrement des lectures du texte."
        )

    # ── Dung frameworks ────────────────────────────────────────────
    dung = getattr(state, "dung_frameworks", {})
    if dung:
        ext_count = sum(
            len(v.get("extensions", [])) for v in dung.values() if isinstance(v, dict)
        )
        if ext_count:
            parts.append(
                f"L'argumentation abstraite (semantiques de Dung) a identifie "
                f"{ext_count} extension(s) parmi {len(dung)} cadre(s) d'attaque."
            )

    # ── Formal logic ───────────────────────────────────────────────
    # #3149 — the counting population is the DECIDED records. A verdict field
    # that is not a bool (``satisfiable`` / ``consistent`` / ``valid``) is the
    # #2970 « not evaluated » placeholder: it carries no verdict, so it is not
    # a « resultat ». The undecided records are named apart, never folded into
    # the count — the same per-axis verdict rule reading_record (#3190) holds.
    fol = getattr(state, "fol_analysis_results", [])
    pl = getattr(state, "propositional_analysis_results", [])
    # #4301 — a modal entry whose base holds no modal operator was never asked
    # a modal question: it is neither a result nor an « analysis non évaluée ».
    modal = modal_results_readable(getattr(state, "modal_analysis_results", []))
    formal_legs = (
        (fol, "consistent", "logique du premier ordre"),
        (pl, "satisfiable", "logique propositionnelle"),
        (modal, "valid", "logique modale"),
    )
    formal_parts = []
    formal_count = 0
    undecided = 0
    for records, verdict_key, label in formal_legs:
        decided = sum(
            1
            for r in records
            if isinstance(r, dict) and isinstance(r.get(verdict_key), bool)
        )
        undecided += len(records) - decided
        formal_count += decided
        if decided:
            formal_parts.append(f"{decided} en {label}")
    if formal_count or undecided:
        formal_str = (
            f"L'analyse formelle a produit {formal_count} resultat(s) "
            f"({', '.join(formal_parts)})."
            if formal_count
            else "L'analyse formelle n'a produit aucun resultat."
        )
        if undecided:
            formal_str += (
                f" {undecided} analyse(s) formelle(s) non evaluee(s)"
                " (aucun verdict enregistre, #2970)."
            )
        parts.append(formal_str)

    # ── Reading-window status (#1737) ───────────────────────────────
    # The reader side of the status contract: a status nobody reads is the
    # #1019 shape. This block sits BEFORE the empty-parts guard on purpose:
    # a non-prose head typically ALSO empties the analysis (everything is
    # extracted from the same head), so the warning must survive alone —
    # the "no data" fallback would otherwise swallow the very signal that
    # explains why there is no data.
    rw = getattr(state, "reading_window_status", {})
    flagged = {
        site: v
        for site, v in rw.items()
        if isinstance(v, dict) and v.get("status") != "selected"
    }
    moved = {
        site: v
        for site, v in rw.items()
        if isinstance(v, dict)
        and v.get("status") == "selected"
        and v.get("offset", 0) > 0
    }
    if flagged:
        detail = ", ".join(
            f"{site}={v.get('status')}" for site, v in sorted(flagged.items())
        )
        parts.append(
            f"Avertissement fenetre de lecture: {detail}. "
            f"Les sites concernes n'ont pas trouve de span ponctue de la "
            f"taille de leur fenetre — verifier la nature du document en tete."
        )
    if moved and not flagged:
        detail = ", ".join(
            f"{site} (offset {v.get('offset')})" for site, v in sorted(moved.items())
        )
        parts.append(
            f"Fenetre de lecture: la tete du document n'etait pas de la prose "
            f"analyisable; la lecture a ete deplacee pour {detail}."
        )

    if not parts:
        return (
            "L'analyse n'a pas produit suffisamment de donnees pour generer "
            "une synthese narrative. Seules des donnees partielles sont disponibles."
        )

    # ── Assemble into 1-2 paragraphs (ceil-split, never drops content) ──
    half = (len(parts) + 1) // 2
    paragraph_1 = " ".join(parts[:half])
    paragraph_2 = " ".join(parts[half:])

    if paragraph_2:
        return f"{paragraph_1}\n\n{paragraph_2}"
    return paragraph_1


# ════════════════════════════════════════════════════════════════════
# Convergent multidimensional synthesis (#634)
#
# The template synthesis above describes each KB in isolation. The real
# spectacular insight is *convergence*: when several independent methods
# (rhetorical fallacy detection, abstract argumentation, truth maintenance,
# quality scoring, counter-argumentation) flag the SAME argument as weak,
# that agreement is itself the finding — a verdict no single LLM pass
# produces. The functions below compute per-argument convergence and weave
# the convergent verdicts into the narrative.
# ════════════════════════════════════════════════════════════════════

QUALITY_WEAK_THRESHOLD = 5.0
# #1942: same /10 intent scale. Both thresholds are read as FRACTIONS of the
# applicable maximum (``quality_fraction`` below): 5.0/10 weak, 7.0/10 strong.
QUALITY_STRONG_THRESHOLD = 7.0
QUALITY_WEAK_FRACTION = QUALITY_WEAK_THRESHOLD / 10.0
QUALITY_STRONG_FRACTION = QUALITY_STRONG_THRESHOLD / 10.0


def quality_fraction(entry: Any) -> Optional[float]:
    """Normalize a STORED quality entry to the [0, 1] reader scale (#1942).

    ``overall`` is the SUM of per-virtue [0, 1] scores over the EVALUATED
    virtues — not a 0-1 average, not a note sur 10 (three unit contracts
    disagreed on this before #1942: the evaluator sums, two LLM-facing
    descriptions said 0-1). The denominator is ``len(scores)``: post-#1923
    the tri-state machinery leaves inapplicable virtues absent, so the
    ceiling varies by input unit ({2, 6, 8} measured on real texts). Same
    semantics as the trace-side ``_quality_fraction`` of #1907 — the share
    of the reachable ceiling that held; ``None`` = unmeasured, never 0.
    """
    if not isinstance(entry, dict):
        return None
    overall = entry.get("overall")
    scores = entry.get("scores")
    if (
        not isinstance(overall, (int, float))
        or not isinstance(scores, dict)
        or not scores
    ):
        return None
    return float(overall) / len(scores)


def independent_quality_fraction(entry: Any) -> Optional[float]:
    """The quality fraction with the #289 fallacy penalty undone (#3133).

    ``quality_fraction`` reads ``overall`` — the stored, fallacy-adjusted
    judgement (the #289 cross-KB feature, unchanged). But beside a
    ``"sophisme"`` signal that fraction double-counts the fallacy: the
    penalty is a function of the fallacy count, so "low quality" measured
    on the penalised score is not an independent witness. This variant
    divides the penalty's recorded ``original_score`` by the same
    ``len(scores)`` denominator; without an applied penalty record it is
    exactly ``quality_fraction``.
    """
    if not isinstance(entry, dict):
        return None
    penalty = entry.get("fallacy_penalty")
    if not (isinstance(penalty, dict) and penalty.get("applied")):
        return quality_fraction(entry)
    original = penalty.get("original_score")
    scores = entry.get("scores")
    if (
        not isinstance(original, (int, float))
        or not isinstance(scores, dict)
        or not scores
    ):
        return quality_fraction(entry)
    return float(original) / len(scores)


def _population_spans_weak(
    quality: Any, fraction_of: Callable[[Any], Optional[float]]
) -> bool:
    if not isinstance(quality, dict):
        return False
    return any(
        fraction is not None and fraction >= QUALITY_WEAK_FRACTION
        for fraction in (fraction_of(qs) for qs in quality.values())
    )


def quality_population_spans_weak(quality: Any) -> bool:
    """True when at least one measured entry of the run clears the weak bar.

    The non-vacuity gate for quality-derived verdicts (#1942): when EVERY
    evaluated argument of a run sits under the weak threshold, "weak" fires
    on 100% of the population and discriminates nothing — quality-derived
    corroboration and convergence signals are then suppressed and the axis
    renders non-discriminant instead. An empty or unmeasured population
    never spans.
    """
    return _population_spans_weak(quality, quality_fraction)


def independent_quality_population_spans_weak(quality: Any) -> bool:
    """The #1942 gate measured on the quantity convergence reads (#3133).

    The convergence signal reads the UNPENALISED fraction, so its
    population gate must too — a gate on penalised fractions would
    suppress genuine "qualite faible" signals whenever the penalties
    alone push the last strong unit under the bar.
    """
    return _population_spans_weak(quality, independent_quality_fraction)


def _resolve_dung_arg_id(text: str, identified_args: Dict[str, Any]) -> str:
    """Map a Dung framework argument (free text or canonical ID) to its canonical arg_id.

    Dung arguments are extracted as free text by _extract_arguments_from_context
    (e.g. "The policy increases unemployment...") while compute_argument_convergence
    iterates over identified_arguments whose keys are canonical IDs ("arg_1", "arg_2"
    etc.).  Without this resolution, signal 5 (Dung rejection) is a dead letter for
    text-labelled frameworks — same root-cause pattern as Track LL (JTMS beliefs
    named by raw text instead of prefixed canonical ID).
    """
    if not isinstance(identified_args, dict):
        return text
    # Direct canonical-ID match (when Dung was built with ID labels)
    if text in identified_args:
        return text
    # Text-based match against argument descriptions
    text_prefix = text[:60]
    for aid, desc in identified_args.items():
        if not desc:
            continue
        desc_str = str(desc)
        if (
            text == desc_str
            or text_prefix == desc_str[:60]
            or desc_str[:60] in text
            or text in desc_str
        ):
            return str(aid)
    # Unresolved: return as-is; won't match canonical lookup but causes no harm
    return text


def _native_dung_rejections(state: Any) -> Dict[str, str]:
    """#1912 (third site): native-only Dung rejections, canonicalized.

    The third copy of the generic resolver lived here (``_dung_rejected_args``,
    deleted): it iterated EVERY ``dung_frameworks`` entry with a lenient
    union decoder, so sidecar shapes (ABA/SetAF/weighted/social, each with
    its own extension key) fabricated "rejet Dung" convergence signals — the
    same contamination as Acts II/III (#1894: 221 false rejections). The
    rejection rule now lives in the shared decoder
    (``restitution.native_dung``): only ``verification_*`` entries are native
    evidence, sidecars are skipped whatever their shape. Free-text labels
    still resolve back to canonical arg ids so ``compute_argument_convergence``
    matches ``identified_arguments`` keys (track RR behavior preserved).
    """
    rejected: Dict[str, str] = {}
    identified_args: Dict[str, Any] = getattr(state, "identified_arguments", {}) or {}
    if not isinstance(identified_args, dict):
        identified_args = {}
    for arg, label in decode_native_dung(state).rejected_by_arg.items():
        # Don't overwrite a prior rejection from another framework
        rejected.setdefault(_resolve_dung_arg_id(arg, identified_args), label)
    return rejected


# #4439 — why a counter that exists is not counted beside the fallacy.
_COUNTER_FROM_FALLACY = (
    "il repond au sophisme releve sur cet argument : c'est la meme lecture, "
    "pas un temoin independant"
)


def _counter_axis_discriminates(state: Any) -> bool:
    """#3145: does the counter axis separate anything on THIS run?

    The counter phase reads the same stratified selection as the
    per-argument fallacy reading (``analysis_coverage['counter']['unit_ids']``
    on the measured run equalled ``fallacy_per_argument``'s), and produced a
    counter for 10 of 10 sampled units — a signal present on 100% of the
    measured population discriminates nothing (#1942 shape on the counter
    axis). The counter counts as an independent method only when some unit
    of the recorded sample got NO counter. A run without a recorded sample
    is unmeasured: the axis cannot be certified discriminating, so the
    counter is cited but never counted.

    #4439 — every counter the run WROTE is read, those the aim check sets
    aside included (#4176). Read after that check, a unit whose only counter
    was set aside looked like a unit that resisted objection: the gate opened
    on five of the ten recorded documents of c30, where each sampled unit had
    got its counter.
    """
    coverage = getattr(state, "analysis_coverage", {}) or {}
    entry = coverage.get("counter") if isinstance(coverage, dict) else None
    sample = entry.get("unit_ids") if isinstance(entry, dict) else None
    if not sample:
        return False
    written = getattr(state, "counter_arguments", []) or []
    answered = {
        str(ca["target_arg_id"])
        for ca in (written if isinstance(written, list) else [])
        if isinstance(ca, dict) and ca.get("target_arg_id")
    }
    return any(str(u) not in answered for u in sample)


def _restates_a_fallacy_of(arg_id: str, counter: Any, fallacies: Any) -> bool:
    """Whether this counter was written from a fallacy found on the same unit.

    #4439 — the counter phase hands the model the findings of the fallacy
    reading, and the record keeps which one each counter answers
    (``source_fallacy_id``). On the unit that finding targets, the two are one
    reading told twice: 62 of the 63 units of c30 that carry both.
    """
    source = counter.get("source_fallacy_id") if isinstance(counter, dict) else None
    finding = fallacies.get(source) if isinstance(fallacies, dict) and source else None
    return isinstance(finding, dict) and finding.get("target_argument_id") == arg_id


def quality_lowered_by_a_fallacy(entry: Any) -> bool:
    """Whether the run applied the fallacy penalty to this argument's quality.

    Such a score is not a second method beside the fallacy (#3394 ask 5): the
    only figure a reader sees for it is the one the fallacy lowered. One
    definition for the convergence count and for the corroborating role, which
    disagreed on 705 of the 868 corroborations of the recorded panel states.
    """
    record = entry.get("fallacy_penalty") if isinstance(entry, dict) else None
    return isinstance(record, dict) and bool(record.get("applied"))


def compute_argument_convergence(state: Any) -> Dict[str, Dict[str, Any]]:
    """Count INDEPENDENT method classes flagging each SIGNALLED argument weak.

    #3145: ``score`` counts independent classes only. ``sophisme``,
    ``qualite faible`` (unpenalised AND unpenalised-by-record, #3133/#3394)
    and ``rejet Dung`` are independent — the Dung handlers drop every
    fallacy-minted attack source (``fallacy_*`` nodes are never inventory
    members, #1698 measured), so a rejection that fires was not caused by a
    fallacy edge. ``JTMS retracte`` is DERIVED (``_invoke_jtms`` step 4
    retracts the fallacy's target because the fallacy targets it),
    ``contre-argument`` is gated on the axis discriminating and on one counter
    at least that does not restate a fallacy of the unit (#4439), and
    ``qualite faible`` on a unit whose record carries an APPLIED penalty is
    not readable as independent by the reader (the only quality figure the
    renders print for it is the penalised one) — all three stay in
    ``signals`` and ``cited_signals`` as content, never as witnesses.

    Only arguments flagged by at least one signal appear in the result — an
    unflagged argument cannot clear any threshold, so it is structurally
    absent, not scored zero (R882 review measurement). Reads raw state
    fields (works on both UnifiedAnalysisState and a namespace built from a
    state dict). Returns a mapping
    ``{arg_id: {"score": int, "signals": [(method, detail), ...],
                "independent_signals": [...], "cited_signals": [...]}}``.
    """
    args = getattr(state, "identified_arguments", {}) or {}
    if not isinstance(args, dict):
        return {}

    fallacies = getattr(state, "identified_fallacies", {}) or {}
    quality = getattr(state, "argument_quality_scores", {}) or {}
    from argumentation_analysis.agents.core.counter_argument.objection_aim import (
        printable_counters,
    )

    counters = printable_counters(getattr(state, "counter_arguments", []) or [])
    jtms = getattr(state, "jtms_beliefs", {}) or {}
    rejected_by_dung = _native_dung_rejections(state)
    # #1942 non-vacuity gate: "weak" only means something when the run's
    # population spans the bar — else it fires on 100% of arguments and
    # manufactures sophisme+faible convergences out of a uniform population.
    # #3133: the gate measures the same quantity the signal reads — the
    # UNPENALISED fraction (a penalised overall is a function of the fallacy
    # count, not an independent witness).
    quality_spans = independent_quality_population_spans_weak(quality)

    # Pre-index fallacies by target argument
    fallacy_by_arg: Dict[str, List[str]] = {}
    if isinstance(fallacies, dict):
        for _fid, fdata in fallacies.items():
            if not isinstance(fdata, dict):
                continue
            tid = fdata.get("target_argument_id")
            if tid:
                fallacy_by_arg.setdefault(tid, []).append(fdata.get("type", "inconnu"))

    # Pre-index counter-arguments by target (ID-based only — text matching is
    # handled by get_argument_profile elsewhere; here we stay strict/cheap)
    counter_by_arg: Dict[str, int] = {}
    own_counter: Set[str] = set()
    if isinstance(counters, list):
        for ca in counters:
            if isinstance(ca, dict):
                tid = ca.get("target_arg_id")
                if tid:
                    counter_by_arg[tid] = counter_by_arg.get(tid, 0) + 1
                    if not _restates_a_fallacy_of(tid, ca, fallacies):
                        own_counter.add(tid)
    counter_discriminates = _counter_axis_discriminates(state)

    result: Dict[str, Dict[str, Any]] = {}
    for arg_id in args:
        signals: List[Tuple[str, str]] = []
        independent: List[Tuple[str, str]] = []
        cited: List[Tuple[str, str]] = []

        def _witness(method: str, detail: str) -> None:
            signals.append((method, detail))
            independent.append((method, detail))

        def _cite(method: str, detail: str) -> None:
            signals.append((method, detail))
            cited.append((method, detail))

        # 1. Rhetorical fallacy targeting this argument
        if arg_id in fallacy_by_arg:
            ftypes = sorted(set(fallacy_by_arg[arg_id]))
            _witness("sophisme", ", ".join(ftypes))

        # 2. Low quality score (#1942: ``overall`` is a SUM over the evaluated
        # virtues — the verdict reads the normalized fraction of the applicable
        # maximum, never a false "/10"). #3133: the signal reads the
        # UNPENALISED fraction — reading the penalised ``overall`` here would
        # count the fallacy twice, once as "sophisme" and once as the quality
        # it lowered; a unit weak only through the penalty gains no signal.
        # #3394 ask 5: a unit the run PENALISED loses quality as an
        # independent witness altogether — the reader-visible figure for it
        # is the penalised one (the ranking prints « après pénalité »), so a
        # convergence counting it read "plusieurs méthodes indépendantes"
        # over a score the same fallacy had already moved. The judgement
        # stays as CITED content; it stops counting.
        qs = quality.get(arg_id) if isinstance(quality, dict) else None
        fraction = independent_quality_fraction(qs)
        if fraction is not None and fraction < QUALITY_WEAK_FRACTION and quality_spans:
            penalised = quality_lowered_by_a_fallacy(qs)
            detail = f"{fraction:.0%} du maximum applicable"
            if penalised:
                detail += " (hors penalite sophisme)"
            if penalised:
                _cite("qualite faible", detail)
            else:
                _witness("qualite faible", detail)

        # 3. Counter-argument generated against it — #3145: an independent
        # witness only when the counter axis discriminates on the run; on a
        # run where every sampled unit got one it is sample membership, and
        # is cited as content instead.
        if arg_id in counter_by_arg:
            if counter_discriminates and arg_id in own_counter:
                _witness("contre-argument", str(counter_by_arg[arg_id]))
            elif counter_discriminates:
                _cite(
                    "contre-argument",
                    f"{counter_by_arg[arg_id]} — {_COUNTER_FROM_FALLACY}",
                )
            else:
                _cite(
                    "contre-argument",
                    f"{counter_by_arg[arg_id]} — l'axe contre-argument a produit "
                    "un contre-argument sur chaque unite echantillonnee de cette "
                    "analyse : il ne discrimine rien, pas un temoin independant",
                )

        # 4. JTMS belief retracted / invalid — #3145: DERIVED from the
        # fallacy (step 4 of _invoke_jtms retracts the target because the
        # fallacy targets it). The retraction is real information, a
        # corroboration it is not. Beliefs are named "arg_N:<text_excerpt>"
        # (see _invoke_jtms). Use startswith for a precise match — substring
        # check would false-positive on defeat beliefs and other arg_id
        # occurrences in text.
        jtms_prefix = f"{arg_id}:"
        if isinstance(jtms, dict):
            invalid = 0
            for _bid, bdata in jtms.items():
                if not isinstance(bdata, dict):
                    continue
                name = bdata.get("name", "")
                if name.startswith(jtms_prefix) and bdata.get("valid") is False:
                    invalid += 1
            if invalid:
                _cite(
                    "JTMS retracte",
                    f"{invalid} — retracte par la chaine sophisme→JTMS "
                    "(derive du sophisme, pas un temoin independant)",
                )

        # 5. Rejected by Dung abstract argumentation — independent: every
        # fallacy-minted attack source is dropped before evaluation (#1698
        # measured: ``fallacy_*``/``CA:*`` nodes are never inventory
        # members), so a rejection that fires was caused by an edge the
        # fallacy did not mint.
        if arg_id in rejected_by_dung:
            _witness("rejet Dung", rejected_by_dung[arg_id])

        if signals:
            result[arg_id] = {
                "score": len(independent),
                "signals": signals,
                "independent_signals": independent,
                "cited_signals": cited,
            }

    return result


def _independent_reason(method: str, detail: str) -> str:
    """Why an INDEPENDENT method concurs (#3145: only these may concur)."""
    if method == "sophisme":
        return f"la detection rhetorique a identifie un probleme ({detail})"
    if method == "qualite faible":
        return f"le scoring de qualite signale une faiblesse ({detail})"
    if method == "contre-argument":
        return "un contre-argument solide a ete oppose"
    if method == "rejet Dung":
        return f"l'analyse argumentative abstraite (Dung) rejette l'argument ({detail})"
    return f"{method} ({detail})"


def _cited_reason(method: str, detail: str) -> str:
    """A derived or gated signal rendered as WHAT IT IS, never as agreement."""
    if method == "JTMS retracte":
        return (
            "le systeme de maintenance de verite (JTMS) a retracte la croyance "
            "associee — derive du sophisme, pas un temoin independant"
        )
    if method == "contre-argument" and detail.endswith(_COUNTER_FROM_FALLACY):
        return f"un contre-argument a ete produit ; {_COUNTER_FROM_FALLACY}"
    if method == "contre-argument":
        return (
            "un contre-argument a ete produit ; l'axe contre-argument ne "
            "discriminait pas dans cette analyse, il n'est pas compte comme temoin"
        )
    return f"{method} ({detail}) — cite, pas un temoin independant"


def _independent_phrase(method: str, detail: str) -> str:
    if method == "sophisme":
        return f"detection rhetorique ({detail})"
    if method == "qualite faible":
        return f"score de qualite ({detail})"
    if method == "contre-argument":
        return "contre-argumentation"
    if method == "rejet Dung":
        return f"argumentation abstraite (Dung/{detail})"
    return method


def _build_substantive_insight(
    arg_id: str,
    score: int,
    independent_phrases: List[str],
    independent_reasons: List[str],
    cited_reasons: List[str],
) -> str:
    """Build a substantive insight paragraph for high-convergence verdicts (>=3 methods).

    Produces a conclusion anchored in the actual signals: names the argument,
    lists the converging INDEPENDENT methods (#3145 — derived signals never
    concur), and states WHY the cross-method agreement makes the argument's
    weakness over-determined rather than a single-method opinion — one reason
    per INDEPENDENT method after "perspective :", never a derived one (R1107
    rework: the clause explains the methods that count; the cited signals
    ride along as content after "Par ailleurs", labelled as what they are).
    """
    joined = ", ".join(independent_phrases)
    reasons_text = " ; ".join(independent_reasons)
    cited_text = " ; en outre, ".join(cited_reasons)

    return (
        f"**Insight convergent sur {arg_id}** : {score} methodes independantes "
        f"concourent a signaler cet argument comme faible ({joined}). "
        f"Cette faiblesse est sur-determinee, et non le produit d'une seule "
        f"perspective : {reasons_text}. "
        f"Un tel accord inter-methodes est inaccessible a une analyse "
        f"LLM monotone et constitue un insight emergent propre au systeme "
        f"multi-agents." + (f" Par ailleurs : {cited_text}." if cited_reasons else "")
    )


def build_convergent_synthesis(state: Any) -> Dict[str, Any]:
    """Build a spectacular synthesis surfacing cross-dimensional convergence.

    Returns a dict with:
      - ``narrative``: the base template narrative (backward-compatible)
      - ``convergent_verdicts``: per-argument list flagged by >=2 INDEPENDENT
        methods (#3145: derived and gated signals do not make a convergence)
      - ``emergent_insights``: human-readable convergence statements
      - ``conclusion``: a one-line verdict suitable for ``final_conclusion``
    """
    base_narrative = build_narrative(state)
    convergence = compute_argument_convergence(state)

    # Convergent verdicts = arguments flagged by >=2 independent methods
    verdicts = {aid: data for aid, data in convergence.items() if data["score"] >= 2}
    # Sort by descending convergence score (strongest agreement first)
    ordered = sorted(verdicts.items(), key=lambda kv: kv[1]["score"], reverse=True)

    insights: List[str] = []
    for arg_id, data in ordered:
        independent_phrases = [
            _independent_phrase(m, d) for m, d in data["independent_signals"]
        ]
        independent_reasons = [
            _independent_reason(m, d) for m, d in data["independent_signals"]
        ]
        cited_reasons = [_cited_reason(m, d) for m, d in data["cited_signals"]]
        joined = ", ".join(independent_phrases)
        score = data["score"]
        if score >= 3:
            insight = _build_substantive_insight(
                arg_id, score, independent_phrases, independent_reasons, cited_reasons
            )
            insights.append(insight)
        else:
            insights.append(
                f"**Verdict convergent sur {arg_id}** : {score} methodes "
                f"independantes concourent a le signaler ({joined}). "
                f"Cette convergence inter-perspectives est inaccessible a une passe "
                f"LLM unique."
                + (
                    f" Par ailleurs : {' ; '.join(cited_reasons)}."
                    if cited_reasons
                    else ""
                )
            )

    # Build the conclusion line
    if ordered:
        strongest_id, strongest = ordered[0]
        conclusion = (
            f"Synthese convergente : {len(ordered)} argument(s) signale(s) par "
            f"au moins deux methodes formelles independantes. "
            f"Convergence maximale sur {strongest_id} "
            f"({strongest['score']} methodes)."
        )
    elif convergence:
        single = len(convergence)
        conclusion = (
            f"Aucune convergence multi-methodes : {single} argument(s) signale(s) "
            f"par une seule methode. La structure argumentative resiste a "
            f"l'examen croise."
        )
    else:
        conclusion = (
            "Aucun argument signale comme faible par les methodes d'analyse. "
            "Structure argumentative robuste sur toutes les dimensions testees."
        )

    # Assemble the full narrative
    full_parts = [base_narrative]
    if insights:
        full_parts.append("## Insights emergents (convergence inter-methodes)\n")
        full_parts.append("\n\n".join(insights))
    full_parts.append(f"\n**Conclusion** : {conclusion}")
    full_narrative = "\n\n".join(full_parts)

    return {
        "narrative": full_narrative,
        "base_narrative": base_narrative,
        "convergent_verdicts": verdicts,
        "emergent_insights": insights,
        "conclusion": conclusion,
        # Epic #1258 / Track 1 #1259 — thread the deanonymization flag so
        # _build_prose_prompt can drop the opaque-ID rule when True.
        "deanonymized": bool(getattr(state, "deanonymized", True)),
    }


_PROSE_INSTRUCTIONS = (
    "You are an expert argumentation analyst. Transform the structured convergence "
    "evidence below into polished analytical prose in French. "
    "Rules: (1) Only reference arguments, fallacies, and methods listed in the evidence. "
    "(2) Name every concordant method explicitly (e.g. 'detection rhetorique', "
    "'argumentation abstraite', 'maintenance de verite', 'scoring de qualite'). "
    "(3) Do not invent claims or details absent from the evidence. "
    "(4) Each paragraph covers one argument; cite at least two methods by name. "
    "(5) For arguments flagged by 3+ methods, produce a SUBSTANTIVE CONCLUSION: "
    "state WHY the cross-method agreement makes the weakness over-determined — "
    "not just list methods, but articulate the insight that emerges from their "
    "concordance (e.g. 'the argument combines X AND Y AND Z, making its weakness "
    "structural rather than circumstantial'). "
    "(6) Maximum 400 words. "
)

# Epic #1258 / Track 1 #1259 — item (7) split out so it can be dropped when the
# working state is deanonymized (real names allowed in the prose).
_PROSE_OPAQUE_RULE = (
    # #3296 — the label list used to carry ``arg_1``, which ordered the machine
    # id into the prose while the readability gate (#2980) counts every
    # printed id as jargon. FB-34 forbids the source NAME; the id clause is
    # removed, the ban kept (R1126 arbitration).
    "(7) OPAQUE-ID DISCIPLINE (FB-34 #1118): refer to the source/speaker/states "
    "ONLY by opaque labels (Speaker_A, State_Q, doc_A) — never emit a real "
    "name, leader, country, party, or date. Characterize the argumentation "
    "abstractly; if a real name is needed to make a point, drop the point."
)


def _build_prose_prompt(synthesis_result: Dict[str, Any]) -> str:
    """Build a strictly-grounded LLM prompt from convergent synthesis evidence."""
    verdicts = synthesis_result.get("convergent_verdicts", {})
    conclusion = synthesis_result.get("conclusion", "")

    if verdicts:
        evidence_lines = []
        for arg_id, data in sorted(verdicts.items(), key=lambda kv: -kv[1]["score"]):
            sig_parts = [f"{m}: {d}" for m, d in data["signals"]]
            evidence_lines.append(
                f"- {arg_id} ({data['score']} methods): {'; '.join(sig_parts)}"
            )
        evidence_block = "\n".join(evidence_lines)
    else:
        evidence_block = "(no convergent arguments detected)"

    # Epic #1258 / Track 1 #1259 — drop the opaque-ID rule when deanonymized.
    deanonymized = bool(synthesis_result.get("deanonymized", True))
    instructions = _PROSE_INSTRUCTIONS + ("" if deanonymized else _PROSE_OPAQUE_RULE)

    # #3296 — the convergence block handed the writer bare ``arg_N`` keys
    # (the census's 15th block); the same per-act letter table as the two
    # acts applies here. Unit texts are read when the producer carries them
    # (``unit_texts``), else the legend states the honest absence — the same
    # rule as the acts (#2965).
    return label_writer_prompt(
        (
            f"{instructions}\n\n"
            f"## Convergence Evidence\n{evidence_block}\n\n"
            f"## Structural Conclusion\n{conclusion}\n\n"
            f"Write the analytical prose report:"
        ),
        synthesis_result.get("unit_texts", {}),
        insert_before="## Structural Conclusion",
    )


class NarrativeSynthesisPlugin:
    """Semantic Kernel plugin for narrative synthesis (#351).

    .. warning::
        **Template summary (non-LLM) — not the analytical synthesis** (FB-31
        #1108). Both kernel functions are f-string templates, and the LLM prose
        layer Track CC added (``narrate_convergence``) was retired (#3266):
        through the mounted path it was unreachable — ``_PLUGIN_REGISTRY``
        builds this plugin with no kernel, so it always returned the template
        behind a log line. Treat any narrative from this plugin as a
        *count-summary*, not the grounded analysis (see
        ``DeepSynthesisAgent.grounded_transversal_synthesis`` and Section 9
        ``final_synthesis`` for the fail-loud analytical path).

    Produces human-readable analysis summaries by weaving together
    outputs from all pipeline phases. Construction takes no argument: the
    class carries no per-instance state, so the registry and the factory both
    instantiate it bare.
    """

    @kernel_function(
        name="narrative_synthesis",
        description="Generate a narrative synthesis paragraph from all "
        "analysis results. Weaves quality scores, fallacy detection, "
        "counter-arguments, JTMS beliefs, ATMS contexts, and formal "
        "logic into readable prose.",
    )
    def synthesize(self, state_json: str = "{}") -> str:
        """Generate narrative synthesis from state JSON."""
        import json

        try:
            state_data = json.loads(state_json)
        except (json.JSONDecodeError, TypeError):
            state_data = {}

        # Build a simple namespace object from dict for build_narrative
        ns = type("State", (), state_data)()
        return build_narrative(ns)

    @kernel_function(
        name="convergent_synthesis",
        description="Generate a spectacular synthesis that surfaces "
        "cross-dimensional convergence: arguments flagged weak by several "
        "independent methods (fallacy detection, abstract argumentation, "
        "truth maintenance, quality scoring, counter-argumentation). "
        "Returns the full narrative plus convergent verdicts as JSON.",
    )
    def convergent_synthesize(self, state_json: str = "{}") -> str:
        """Generate convergent synthesis from state JSON, returned as JSON."""
        import json

        try:
            state_data = json.loads(state_json)
        except (json.JSONDecodeError, TypeError):
            state_data = {}

        ns = type("State", (), state_data)()
        result = build_convergent_synthesis(ns)
        return json.dumps(result, ensure_ascii=False)
