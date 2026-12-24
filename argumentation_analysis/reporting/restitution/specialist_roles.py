"""Classify specialist results by their evidential role (#1914, Acte II slice).

The #1894 real-corpus verdict: even with every other defect fixed, the acts
expose the machinery — solver badges without derivations, coverage without
salience. A reader cannot tell which specialist result CHANGES the judgment,
which one merely corroborates it, which one disagrees with another method,
and which one ran without distinguishing anything.

This module is the #1914 Acte II slice: a deterministic classifier that
assigns each derivable specialist result one of four roles — **decisif**,
**corroborant**, **contradictoire**, **non-discriminant**. The roles are
derived from lower-level state, never asked of the LLM (the anti-pendulum
named in the dispatch: piloting vocabulary is not wiring — a prompt that
ASKS for a hierarchy proves nothing; only a render whose structure CARRIES
it is verifiable).

Role semantics (what the report may claim):

* **decisif** — the result materially changes the judgment: a formal
  violation was established (PL/FOL/modal settled false) or the Dung graph
  built from the extracted arguments excludes an argument from its accepted
  extension. #3199: a refuted PL/FOL theory whose stated ``consistency_cause``
  does not sit inside one voice keeps the decisive role — the solver
  established it — but its statement names the cause instead of charging the
  speaker's content.
* **corroborant** — independent methods agree: a localized fallacy AND a
  weak measured quality on the same argument (the same agreement the
  synthesis convergence machinery counts; stated here at the evidence
  level, for the acts' citation hierarchy).
* **contradictoire** — methods disagree on the same argument: a localized
  fallacy BUT a strong measured quality. The tension is real and
  unresolved; the narrative must carry it as a tension, never silently
  pick a side.
* **non-discriminant** — the result ran and settled but cannot move the
  judgment either way: a formal axis whose every settled test passed, or a
  Dung extension shape that could not be decoded. Citing such a result as
  a strength ("N theories verified consistent") is exactly the badge
  without derivation the issue condemns.

Absent axes are NOT non-discriminating — an axis that never ran has no
role at all; its honest absence stays in the existing channels
(#1278/#1279). Privacy HARD: opaque ids only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from argumentation_analysis.orchestration.fol_cause import cause_short_label

from .fr_accord import accord
from argumentation_analysis.core.fallacy_attribution import is_speaker_move  # #3180
from .formal_derivation import extract_tested_content

ROLE_DECISIF = "decisif"
ROLE_CORROBORANT = "corroborant"
ROLE_CONTRADICTOIRE = "contradictoire"
ROLE_NON_DISCRIMINANT = "non_discriminant"

# Descending evidential weight — the order the acts render the roles in.
ROLE_ORDER = (
    ROLE_DECISIF,
    ROLE_CONTRADICTOIRE,
    ROLE_CORROBORANT,
    ROLE_NON_DISCRIMINANT,
)

# #2046 — reader-facing leads, no bracket tags: the « [NON-DISCRIMINANT] »
# notation read as machine output in the middle of a narrative. The label is
# plain French now; the acts render it as a dash lead, never bracketed.
ROLE_LABELS = {
    ROLE_DECISIF: "Décisif",
    ROLE_CORROBORANT: "Corroborant",
    ROLE_CONTRADICTOIRE: "Contradictoire",
    ROLE_NON_DISCRIMINANT: "Non discriminant",
}

# Bounded budget, same discipline as #1911: the hierarchy section must not
# dominate the conducted prompt whatever the corpus size. #1914 : raised from
# 160 so a decisive statement can carry its tested-content derivation without
# being sliced mid-quote (an untruncated « à l'épreuve : … » beats a badge).
_MAX_PER_ROLE = 3
_STATEMENT_CAP = 240

# Quality verdicts read the NORMALIZED fraction of the applicable maximum
# (#1942): ``overall`` is a sum over the evaluated virtues, and post-#1923
# the denominator varies ({2, 6, 8} measured on real texts) — under the
# fraction scale a perfect argument on 6 virtues sums to 6.0 and the
# absolute 7.0 strong bar would be mathematically unreachable. Single
# source of truth in the synthesis plugin: ``quality_fraction``,
# ``QUALITY_WEAK_FRACTION`` (5.0/10), ``QUALITY_STRONG_FRACTION`` (7.0/10).
# Between the two fractions the quality axis neither corroborates nor
# contradicts the fallacy signal — it says nothing either way, no role.


@dataclass(frozen=True)
class RoleAssignment:
    """One specialist result classified by its evidential role.

    ``cites`` — the opaque anchors a reader can follow back to lower-level
    state: the axis + solver for a formal verdict, the argument id + method
    names for a per-argument classification. Never empty (schema-level
    traceability, same contract as #1911's ``GlobalFinding``).
    """

    role: str
    statement: str
    cites: Tuple[str, ...]


def _pl_verdict(result: Dict[str, Any]) -> Optional[bool]:
    """Tri-state PL verdict (canonical ``satisfiable`` then legacy
    ``consistent``). None = unverified — never collapsed to False (#1019)."""
    sat = result.get("satisfiable")
    if sat is None:
        sat = result.get("consistent")
    return sat if isinstance(sat, bool) else None


def _settled_counts(
    results: Any, verdict_reader: Callable[[Dict[str, Any]], Optional[bool]]
) -> Dict[str, int]:
    """Count settled-true / settled-false entries of one formal axis."""
    counts = {"true": 0, "false": 0}
    if isinstance(results, list):
        for r in results:
            if not isinstance(r, dict):
                continue
            verdict = verdict_reader(r)
            if verdict is True:
                counts["true"] += 1
            elif verdict is False:
                counts["false"] += 1
    return counts


def _fallacy_targets(fallacies: Any) -> Dict[str, List[str]]:
    """Index the SPEAKER's fallacy types by target argument id (opaque).

    #3180 — a reported detection is another party's move that the text merely
    reports; it gives the reporting unit no fallacy role.
    """
    by_arg: Dict[str, List[str]] = {}
    if isinstance(fallacies, dict):
        for _fid, fdata in fallacies.items():
            if not isinstance(fdata, dict):
                continue
            if not is_speaker_move(fdata):
                continue
            tid = fdata.get("target_argument_id")
            if tid:
                by_arg.setdefault(str(tid), []).append(
                    str(fdata.get("type", "inconnu"))
                )
    return by_arg


def _refuted_non_speaker_causes(
    records: Any,
    verdict_reader: Callable[[Dict[str, Any]], Optional[bool]],
) -> List[str]:
    """#3199 — the cause classes stated by the REFUTED records that do not
    pin the conflict inside one voice, in first-seen order.

    ``self_contradiction`` is the one class of the fol_cause vocabulary that
    attributes a conflict to a single known voice; every other stated class
    (``between_voices`` — two voices disagree, neither one's own reasoning
    is invalidated; ``between_sources``; ``batch_attribution``;
    ``unattributed_side``; ``undetermined``) refuses that pin. A refuted
    record that stated no cause is the pre-#3107/#3122 artifact shape: this
    reader cannot qualify what was never stated, and the caller renders the
    unqualified statement — the acts' own rule (they append a cause phrase
    only when one was stated).
    """
    classes: List[str] = []
    if isinstance(records, list):
        for r in records:
            if not isinstance(r, dict) or verdict_reader(r) is not False:
                continue
            cause = r.get("consistency_cause")
            if not (isinstance(cause, dict) and cause.get("cause")):
                continue
            kind = str(cause["cause"])
            if kind != "self_contradiction" and kind not in classes:
                classes.append(kind)
    return classes


_QUOTE_RE = re.compile(r"«\s*([^«»]*?)\s*»")
_EXTRA_QUOTES_RE = re.compile(r"\(\+(\d+)\s+[^)]*\)\s*$")


def _render_quotes(atoms: List[str], extra: int) -> str:
    """The rendering ``formal_derivation`` produces, rebuilt here so the
    budget is spent on whole atoms rather than on a character count."""
    rendered = ", ".join(f"« {a} »" for a in atoms)
    if extra > 0:
        rendered += f" (+{accord(extra, 'autre formule', 'autres formules')})"
    return rendered


def _fit_quotes(rendered: str, budget: int) -> str:
    """The whole quotes of ``rendered`` that fit ``budget``, or nothing.

    #3199 review — the first version sliced the rendered string, and on the
    real record that slice landed INSIDE a word after 27 characters and left
    the quote open (« … », then « …. »). #1914's rule for this cap already
    says why: a half-anchor invites the conductor to echo broken prose.
    ``cited_units.truncate_at_boundary`` cuts at a word boundary; here the
    unit of the boundary is the **quote**, because an atom is the anchor.

    Quotes that do not fit are dropped, and their number joins the honest
    ``(+N autres formules)`` count — the reader is told what is missing
    rather than shown a fragment that pretends to be the whole.
    """
    quotes = _QUOTE_RE.findall(rendered)
    if not quotes:
        return ""
    extra_match = _EXTRA_QUOTES_RE.search(rendered)
    extra = int(extra_match.group(1)) if extra_match else 0
    kept: List[str] = []
    for quote in quotes:
        trial = kept + [quote]
        if len(_render_quotes(trial, extra + (len(quotes) - len(trial)))) > budget:
            break
        kept.append(quote)
    if not kept:
        return ""
    return _render_quotes(kept, extra + (len(quotes) - len(kept)))


def classify_specialist_roles(state: Any) -> List[RoleAssignment]:
    """Derive the bounded role classification from lower-level state.

    Deterministic, no LLM, no JVM. Returns assignments grouped in
    ``ROLE_ORDER`` (descending evidential weight), each role capped at
    ``_MAX_PER_ROLE``. Empty list when nothing classifiable emerges
    (honest absence — an axis that never ran has no role).
    """
    collected: Dict[str, List[RoleAssignment]] = {role: [] for role in ROLE_ORDER}

    def _add(role: str, statement: str, cites: Tuple[str, ...]) -> None:
        if len(statement) > _STATEMENT_CAP:
            # #1914 : cut at the last sentence boundary, never mid-word — a
            # half-sentence anchor invites the conductor to echo broken prose.
            cut = statement[:_STATEMENT_CAP]
            dot = cut.rfind(". ")
            statement = cut[: dot + 1] if dot > 0 else cut.rstrip() + "…"
        collected[role].append(
            RoleAssignment(role=role, statement=statement, cites=cites)
        )

    # --- decisif: a formal violation was established -------------------------
    # #1914 (constat 1) : the decisive statement carries WHAT was tested —
    # the refuted records' formulas — so the citation is a derivation, not a
    # badge. #2307 (tri-state #1019): a refutation whose tested content is
    # unavailable (placeholder-only records — the dead-JVM shape) is not a
    # refutation; the axis earns no role, the same honest absence as an axis
    # that never ran. Before, the role stayed decisive while the statement
    # apologized for its missing content — an outage flattered the #1644
    # surplus gate.
    def _decisif_statement(
        axis: str,
        noun_sg: str,
        noun_pl: str,
        n_false: int,
        tested: str,
        non_speaker_causes: Optional[List[str]] = None,
    ) -> str:
        # #3199 — the refutation keeps the decisive role (the solver
        # established it; #1019 forbids suppressing the verdict), but when
        # its stated cause does not pin the conflict inside one voice, the
        # speaker-charging sentence (« établit que ce contenu testé ne tient
        # pas ») is replaced by one that names the cause class: the reader
        # of the acts must not charge the speaker for a conflict the cause
        # locates elsewhere. The readable cause phrase rides in the acts'
        # findings lines (appended by the #3107/#3122 readers); this bounded
        # statement names the class in prose (``cause_short_label``), never
        # the raw enum token — a reader cannot charge anyone from
        # « (unattributed_side) ».
        if non_speaker_causes:
            # #3199 review — the first wording ran to 161 characters and ate
            # the budget the quotes need (240 − 46 lead − 161 − 1 = 32), so
            # the render kept a 27-character slice of one atom. The sentence
            # says the same thing in a third of the room.
            causes = " ; ".join(cause_short_label(kind) for kind in non_speaker_causes)
            qualifier = f" Cause : {causes} — non imputable au locuteur."
        else:
            qualifier = (
                " La mise à l'épreuve formelle établit que ce contenu testé "
                "ne tient pas."
            )
        # #3199 rework — the qualifier is the MEASUREMENT, the tested content
        # is the quotation: when _STATEMENT_CAP cannot hold both, the quote
        # gives way. Measured on the doc_A state: 155 chars of tested content
        # + a 130-char qualifier came to 285 > 240, and the cap's
        # last-sentence-boundary cut dropped the qualifier whole — the
        # Décisif line then charged the speaker again, the exact defect this
        # issue repairs. Shrinking the quote keeps every reader's claim
        # bounded and the attribution honest.
        lead = (
            f"L'axe {axis} a réfuté {accord(n_false, noun_sg, noun_pl)} — à "
            f"l'épreuve : "
        )
        budget = _STATEMENT_CAP - len(lead) - 1 - len(qualifier)
        if len(tested) > budget:
            # Whole quotes or nothing — never a slice inside one (#3199
            # review: the raw slice cut mid-word and left the quote open).
            tested = _fit_quotes(tested, budget)
        if tested:
            return f"{lead}{tested}.{qualifier}"
        return (
            f"L'axe {axis} a réfuté " f"{accord(n_false, noun_sg, noun_pl)}.{qualifier}"
        )

    def _refuted_tested_content(
        records: Any, verdict_reader: Callable[[Dict[str, Any]], Optional[bool]]
    ) -> Optional[str]:
        if not records:
            return None
        return extract_tested_content(
            records, verdict_reader, refuted=True, max_atoms=2
        )

    pl_records = getattr(state, "propositional_analysis_results", None)
    pl_counts = _settled_counts(pl_records, _pl_verdict)
    pl_tested = _refuted_tested_content(pl_records, _pl_verdict)
    if pl_counts["false"] and pl_tested:
        _add(
            ROLE_DECISIF,
            _decisif_statement(
                "PL",
                "inférence",
                "inférences",
                pl_counts["false"],
                pl_tested,
                _refuted_non_speaker_causes(pl_records, _pl_verdict),
            ),
            ("PL", "solveur Tweety"),
        )

    def _fol_verdict(r: Dict[str, Any]) -> Optional[bool]:
        return r.get("consistent") if isinstance(r.get("consistent"), bool) else None

    fol_records = getattr(state, "fol_analysis_results", None)
    fol_counts = _settled_counts(fol_records, _fol_verdict)
    fol_tested = _refuted_tested_content(fol_records, _fol_verdict)
    if fol_counts["false"] and fol_tested:
        _add(
            ROLE_DECISIF,
            _decisif_statement(
                "FOL",
                "théorie",
                "théories",
                fol_counts["false"],
                fol_tested,
                _refuted_non_speaker_causes(fol_records, _fol_verdict),
            ),
            ("FOL", "solveur Tweety"),
        )

    def _modal_verdict(r: Dict[str, Any]) -> Optional[bool]:
        return r.get("valid") if isinstance(r.get("valid"), bool) else None

    modal_records = getattr(state, "modal_analysis_results", None)
    modal_counts = _settled_counts(modal_records, _modal_verdict)
    modal_tested = _refuted_tested_content(modal_records, _modal_verdict)
    if modal_counts["false"] and modal_tested:
        _add(
            ROLE_DECISIF,
            _decisif_statement(
                "modal",
                "théorie",
                "théories",
                modal_counts["false"],
                modal_tested,
            ),
            ("modal", "solveur modal"),
        )

    # --- decisif: the Dung graph excludes an argument ------------------------
    # Lazy import (same pattern as global_projection): plugins import
    # restitution modules, so package-init order must not become load-bearing.
    from .native_dung import decode_native_dung, sourced_rejection_attacks
    from .cited_units import truncate_at_boundary

    sourced_attacks = sourced_rejection_attacks(state)
    for arg_id, label in sorted(decode_native_dung(state).rejected_by_arg.items()):
        attack = sourced_attacks.get(arg_id)
        if not attack:
            continue
        quote = truncate_at_boundary(attack[1], 120)
        target_quote = truncate_at_boundary(attack[3], 120)
        _add(
            ROLE_DECISIF,
            "Graphe de Dung : l'analyse met ces deux passages en opposition : "
            f"« {target_quote} » et « {quote} ».",
            (arg_id, f"Dung {label}"),
        )

    # --- corroborant / contradictoire: per-argument cross-axis verdicts -------
    args = getattr(state, "identified_arguments", {}) or {}
    if isinstance(args, dict):
        # Lazy import: the quality scale has a single source of truth in the
        # synthesis plugin (#1942 — fraction of the applicable maximum).
        # #3133: beside a fallacy signal the fraction read is the
        # UNPENALISED one — the #289 penalty is a function of the fallacy
        # count, so the penalised fraction would corroborate the fallacy
        # with itself on the weak branch, and bury a real tension under a
        # fallacy-adjusted number on the strong branch.
        from argumentation_analysis.plugins.narrative_synthesis_plugin import (
            QUALITY_STRONG_FRACTION,
            QUALITY_WEAK_FRACTION,
            independent_quality_fraction,
            independent_quality_population_spans_weak,
        )

        fallacy_by_arg = _fallacy_targets(getattr(state, "identified_fallacies", None))
        quality = getattr(state, "argument_quality_scores", None)
        # #1942 non-vacuity gate: weak corroborates nothing on a population
        # where 100% of the measured arguments are under the bar. #3133: the
        # gate measures the same quantity the branches read — unpenalised.
        quality_spans = independent_quality_population_spans_weak(quality)
        for arg_id in sorted(args):
            if arg_id not in fallacy_by_arg:
                continue  # a single method's result is an axis result, no role
            qs = quality.get(arg_id) if isinstance(quality, dict) else None
            fraction = independent_quality_fraction(qs)
            if fraction is None:
                continue  # unmeasured on this argument — no cross verdict
            if fraction >= QUALITY_STRONG_FRACTION:
                _add(
                    ROLE_CONTRADICTOIRE,
                    f"Tension non résolue sur {arg_id} : un sophisme y est "
                    f"localisé mais la qualité mesurée est solide ({fraction:.0%} "
                    f"du maximum applicable) — les axes se contredisent.",
                    (arg_id, "sophisme", "qualite"),
                )
            elif fraction < QUALITY_WEAK_FRACTION and quality_spans:
                _add(
                    ROLE_CORROBORANT,
                    f"Les axes sophisme et qualité corroborent la faiblesse de "
                    f"{arg_id} ({fraction:.0%} du maximum applicable) — deux "
                    f"méthodes indépendantes s'accordent.",
                    (arg_id, "sophisme", "qualite"),
                )

    # --- non-discriminant: ran, settled, moves nothing ------------------------
    if pl_counts["false"] == 0 and pl_counts["true"]:
        _add(
            ROLE_NON_DISCRIMINANT,
            f"L'axe PL a vérifié {accord(pl_counts['true'], 'inférence', 'inférences')}, toutes "
            f"satisfaisables — le test ne distingue rien ici.",
            ("PL", "solveur Tweety"),
        )
    if fol_counts["false"] == 0 and fol_counts["true"]:
        _add(
            ROLE_NON_DISCRIMINANT,
            f"L'axe FOL a vérifié {accord(fol_counts['true'], 'théorie', 'théories')}, toutes "
            f"cohérentes — le test ne distingue rien ici.",
            ("FOL", "solveur Tweety"),
        )
    if modal_counts["false"] == 0 and modal_counts["true"]:
        _add(
            ROLE_NON_DISCRIMINANT,
            f"L'axe modal a vérifié {accord(modal_counts['true'], 'théorie', 'théories')}, toutes "
            f"cohérentes — le test ne distingue rien ici.",
            ("modal", "solveur modal"),
        )
    # #1942: a quality axis whose ENTIRE measured population sits under the
    # weak bar has not discriminated anything — render that vacuity instead
    # of corroborating every fallacious argument for free. #3133: measured
    # on the unpenalised fractions, the quantity the cross-axis branches
    # read — penalties alone must not push the last spanning unit under the
    # bar and silence the axis.
    from argumentation_analysis.plugins.narrative_synthesis_plugin import (
        QUALITY_WEAK_FRACTION,
        independent_quality_fraction,
    )

    quality_entries = getattr(state, "argument_quality_scores", None)
    measured_fractions = [
        f
        for f in (
            independent_quality_fraction(qs)
            for qs in (
                quality_entries.values() if isinstance(quality_entries, dict) else []
            )
        )
        if f is not None
    ]
    if measured_fractions and not any(
        f >= QUALITY_WEAK_FRACTION for f in measured_fractions
    ):
        _add(
            ROLE_NON_DISCRIMINANT,
            f"L'axe qualité ne discrimine pas dans cette analyse : "
            f"{len(measured_fractions)}/{len(measured_fractions)} notes mesurées "
            f"sous le seuil faible ({QUALITY_WEAK_FRACTION:.0%} du maximum "
            f"applicable) — la faiblesse mesurée n'y distingue rien.",
            ("qualite", "évaluateur de vertus"),
        )
    for label in decode_native_dung(state).non_concluable:
        _add(
            ROLE_NON_DISCRIMINANT,
            f"L'extension Dung {label} n'est pas décodable — aucun rejet "
            f"dérivable, l'axe ne peut pas trancher.",
            (f"Dung {label}",),
        )

    out: List[RoleAssignment] = []
    for role in ROLE_ORDER:
        out.extend(collected[role][:_MAX_PER_ROLE])
    return out
