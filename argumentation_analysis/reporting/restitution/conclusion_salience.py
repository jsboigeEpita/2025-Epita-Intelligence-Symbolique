"""#1914 (Acte III slice) — rank what carries the verdict, state the zero-shot surplus.

The Acte II slice (#1914, ``specialist_roles``) classified each specialist
result by its evidential role. The reader-chair reviews behind #1894 named
the conclusion-side defect this module closes: *coverage without salience* —
the conclusion enumerated every label at the same level, so a reader could
not tell the two findings that move the interpretation from the fourteen
that accompany them, and nothing in the report said what the multi-agent
pipeline had established that a strong single-pass reading could not.

Two deterministic derivations, both from lower-level state, neither ever
asked of the LLM (the dispatch anti-pendulum: piloting vocabulary is not
wiring — a prompt that ASKS for a hierarchy or a surplus proves nothing;
only a render whose structure CARRIES them is verifiable):

* **Salience ranking** — the role assignments become a small bounded
  hierarchy (P1 decisif → P2 tension → P3 corroboré / unchallenged
  strength, ``_MAX_RANKED`` total). Non-discriminating results are
  DELIBERATELY excluded from the ranking: a verified-everything axis moves
  no judgment, and ranking it anywhere would reintroduce the badge the
  issue condemns. Strengths earn a rank only when unchallenged (strong
  measured quality, no localized fallacy, not Dung-rejected) — a strength
  contested by another axis is a tension, and the classifier already
  carries it as one.
* **Zero-shot surplus** — what this run established that a strong zero-shot
  reading cannot: formal refutations and Dung exclusions (decisive roles),
  structural relations (the structured-argumentation findings — cycles,
  articulation points, minimal retractions, attack scopes, coalitions,
  contraries, weights), and convergences carrying at least one non-LLM
  signal (Dung/JTMS — see ``_NON_LLM_SIGNALS``: an agreement between two
  LLM labelling methods is convergence, not surplus). Distinct from
  ``procedural_only``: all-verified axes, generated counters and labels are
  matter the report may inventory but must not sell as interpretive
  surplus. When nothing qualifies, ``established`` is empty and the
  conclusion renders the honest refusal — the reader-chair acceptance
  criterion (a report whose only multi-agent surplus is counters/labels
  must not claim a changed interpretive conclusion).
* **Deliberation preference** (R1080 on #1914) — every route above is a
  TEST-STRENGTH property; « the move the deliberation put first » is a
  DISCOURSE property, and it had no route into the ranking at all (measured
  on every saved state whose ranking is non-empty: the governance winner is
  cited by no item). The vote winner now enters as its OWN kind — never
  above a ``decisif``, surviving the cap — and is never presented as
  established by a solver (see ``_deliberation_preference``).

Privacy HARD: opaque ids only. Every item cites its anchors (same
traceability contract as #1911's ``GlobalFinding`` and #1914's
``RoleAssignment``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Sequence, Tuple

from .fr_accord import accord
from argumentation_analysis.core.fallacy_attribution import is_speaker_move  # #3180
from .cited_units import governance_origin
from .specialist_roles import (
    ROLE_CONTRADICTOIRE,
    ROLE_CORROBORANT,
    ROLE_DECISIF,
    ROLE_NON_DISCRIMINANT,
    ROLE_ORDER,
    classify_specialist_roles,
)

# Bounded budgets, same discipline as the Acte II slice: the hierarchy and
# the surplus must not dominate the conducted prompt whatever the corpus.
_MAX_RANKED = 5
_MAX_STRENGTHS = 3
_MAX_SURPLUS = 6
_STATEMENT_CAP = 160

# Signals produced by the formal/structural machinery — the only methods a
# strong single-pass reading cannot replicate. A convergence of two LLM
# labelling methods (fallacy + counter, fallacy + weak quality) is genuine
# convergence and stays in the CONVERGENCES GLOBALES block, but it is NOT
# zero-shot surplus: the reader-chair acceptance criterion rejects a report
# whose claimed surplus is only counters and labels. Deep-synthesis value
# gates are excluded for the same reason the issue condemns gate
# self-assessment in the acts — a gate is the pipeline grading itself, not
# evidence it beat a reading.
_NON_LLM_SIGNALS = ("rejet dung", "jtms retracte")

# Evidential weights — P1 carries the verdict, P3 accompanies it. The
# deliberation preference shares the tension tier: directly under the
# decisive block, above the accompanying matter.
_WEIGHT_DECISIVE = 1
_WEIGHT_TENSION = 2
_WEIGHT_ACCOMPANYING = 3
_WEIGHT_PREFERENCE = 2

KIND_VULNERABILITY = "vulnerabilite"
KIND_TENSION = "tension"
KIND_STRENGTH = "force"
# R1080 on #1914 — the deliberation preference: the move the governance vote
# put first. Neither a strength nor a vulnerability — the only DISCOURSE
# property in the list, kept apart from what the solvers established.
KIND_PREFERENCE = "preference"
PREFERENCE_CITE = "deliberation"
#: What an item that already cites the winner is annotated with.
PREFERENCE_SUFFIX = (
    " — aussi le coup que la délibération a placé en tête par "
    "son vote (préférence de délibération, pas une force établie "
    "par un solveur)."
)

# #2298 — the established-surplus natures (the aggregation key of the
# persisted projection): how each item was established, not what it says.
NATURE_DECISIF_FORMEL = "decisif_formel"
NATURE_STRUCTURAL = "structural"
NATURE_CONVERGENCE_NON_LLM = "convergence_non_llm"


@dataclass(frozen=True)
class SalienceItem:
    """One ranked finding — what the conclusion may structure itself on.

    ``weight`` — 1 (decisive) to 3 (accompanying). ``kind`` — vulnerability,
    tension, or strength. ``cites`` — the opaque anchors, never empty.
    """

    weight: int
    kind: str
    statement: str
    cites: Tuple[str, ...]


@dataclass(frozen=True)
class SurplusItem:
    """One thing the run established beyond a strong zero-shot reading.

    ``nature`` — how it was established (``decisif_formel``, ``structural``,
    ``convergence_non_llm``), the aggregation key for the persisted
    projection (#2298).
    """

    statement: str
    cites: Tuple[str, ...]
    nature: str = ""


@dataclass(frozen=True)
class SurplusAssessment:
    """The zero-shot surplus split into its honest halves.

    ``established`` — findings a single-pass reading cannot produce (solver
    verdicts, graph-structural relations, cross-method convergences).
    ``procedural_only`` — code-authored French lines naming what remains
    procedural (all-verified axes, counters/labels inventory); the conclusion
    may inventory these but must not sell them as surplus.
    """

    established: List[SurplusItem]
    procedural_only: List[str]


@dataclass(frozen=True)
class ConclusionSalience:
    """The Acte III salience bundle: the ranked findings + the surplus."""

    ranked: List[SalienceItem]
    surplus: SurplusAssessment


_ELLIPSIS = " […]"


def _truncate(text: Any, cap: int) -> str:
    """Cap-respecting truncation: the marker is carved OUT of the budget,
    never appended past it (#2960 — a conflict pair in the decisive
    statement pushed an item past the cap the schema asserts)."""
    if not text:
        return ""
    s = str(text).strip()
    if len(s) <= cap:
        return s
    return s[: cap - len(_ELLIPSIS)].rstrip() + _ELLIPSIS


def _fallacy_target_ids(state: Any) -> set[str]:
    """Opaque ids of every argument the SPEAKER's localized fallacy sits on.

    #3180 — a reported detection (another party's move that the text merely
    denounces or cites) does not contest the unit that reports it, so it never
    makes an otherwise strong argument look contested.
    """
    fallacies = getattr(state, "identified_fallacies", None)
    out: set[str] = set()
    if isinstance(fallacies, dict):
        for _fid, fdata in fallacies.items():
            if (
                isinstance(fdata, dict)
                and fdata.get("target_argument_id")
                and is_speaker_move(fdata)
            ):
                out.add(str(fdata["target_argument_id"]))
    return out


def _unchallenged_strengths(state: Any) -> List[SalienceItem]:
    """Strong measured quality that no other axis contests (rank-3 strengths).

    A strength earns a rank only when unchallenged: quality fraction ≥
    7.0/10 of the applicable maximum (#1942 — ``overall`` is a sum whose
    denominator varies), no localized fallacy on the argument, and the Dung
    graph does not exclude it. A strong-quality argument carrying a fallacy
    is already classified ``contradictoire`` upstream (the tension IS the
    finding); a strong-quality argument Dung rejects is already ``decisif``.
    Ranking either here again would present a contested move as settled
    ground.

    #2975: « aucun axe ne la conteste » is established only for a unit the
    fallacy pass EXAMINED — for a never-examined unit the absence of a
    localized fallacy is an absence, not a signal (the #2966 class). The
    strengths restrict to the examined set; no coverage record at all → no
    strength claim (honest silence), per the record's own degradation rule.
    """
    args = getattr(state, "identified_arguments", None)
    quality = getattr(state, "argument_quality_scores", None)
    if not isinstance(args, dict) or not isinstance(quality, dict):
        return []
    # Lazy import: plugins import restitution modules, so package-init order
    # must not become load-bearing (same pattern as specialist_roles).
    from argumentation_analysis.plugins.narrative_synthesis_plugin import (
        QUALITY_STRONG_FRACTION,
        quality_fraction,
    )
    from .native_dung import decode_native_dung
    from .virtuous_identification import _fallacy_examined_ids

    examined = _fallacy_examined_ids(state)
    if examined is None:
        return []
    contested = _fallacy_target_ids(state)
    rejected = set(decode_native_dung(state).rejected_by_arg)
    out: List[SalienceItem] = []
    for arg_id in sorted(args):
        if arg_id not in examined:
            continue
        if arg_id in contested or arg_id in rejected:
            continue
        qs = quality.get(arg_id)
        fraction = quality_fraction(qs)
        if fraction is None or fraction < QUALITY_STRONG_FRACTION:
            continue
        out.append(
            SalienceItem(
                weight=_WEIGHT_ACCOMPANYING,
                kind=KIND_STRENGTH,
                statement=(
                    f"{arg_id} tient : qualité mesurée solide ({fraction:.0%} "
                    f"du maximum applicable) et aucun axe ne la conteste."
                ),
                cites=(arg_id, "qualite"),
            )
        )
        if len(out) >= _MAX_STRENGTHS:
            break
    return out


def _assess_surplus(
    roles: Sequence[Any],
    structured_findings: Iterable[Any],
    global_findings: Iterable[Any],
    counters_total: int,
) -> SurplusAssessment:
    """Split what the run established beyond a zero-shot from the procedural.

    Established = decisive roles (formal refutations, Dung exclusions) +
    structured-argumentation findings (relations no single reading derives) +
    convergences that carry at least one non-LLM signal (see
    ``_NON_LLM_SIGNALS`` — an LLM-only agreement is convergence, not
    surplus). Procedural = non-discriminating roles + the counters/labels
    inventory — matter the conclusion may cite as context, never as
    interpretive surplus.
    """
    established: List[SurplusItem] = []
    for role in roles:
        if role.role == ROLE_DECISIF:
            established.append(
                SurplusItem(
                    statement=_truncate(role.statement, _STATEMENT_CAP),
                    cites=tuple(role.cites),
                    nature=NATURE_DECISIF_FORMEL,
                )
            )
    for finding in structured_findings:
        statement = _truncate(getattr(finding, "statement", ""), _STATEMENT_CAP)
        if statement:
            # #2032: ``cites`` is a sequence of anchor labels. A bare
            # parenthesised string here made ', '.join(cites) iterate the
            # label character by character in the assembled Act III prompt.
            label = str(getattr(finding, "label", "")).strip()
            established.append(
                SurplusItem(
                    statement=statement,
                    cites=(label,) if label else ("cadre_structure",),
                    nature=NATURE_STRUCTURAL,
                )
            )
    for finding in global_findings:
        if str(getattr(finding, "kind", "")) != "convergence":
            continue
        cites = tuple(getattr(finding, "cites", ()) or ())
        methods = [str(c).lower() for c in cites[1:]]
        if not any(m in _NON_LLM_SIGNALS for m in methods):
            continue
        statement = _truncate(getattr(finding, "statement", ""), _STATEMENT_CAP)
        if statement:
            established.append(
                SurplusItem(
                    statement=statement,
                    cites=cites,
                    nature=NATURE_CONVERGENCE_NON_LLM,
                )
            )
    established = established[:_MAX_SURPLUS]

    procedural: List[str] = []
    for role in roles:
        if role.role == ROLE_NON_DISCRIMINANT:
            procedural.append(_truncate(role.statement, _STATEMENT_CAP))
    if counters_total:
        procedural.append(
            f"les {accord(counters_total, 'contre-argument généré', 'contre-arguments générés')} et les labels de "
            "sophisme localisés sont de la matière disponible — aucun n'a changé "
            "la conclusion interprétative par lui-même."
        )
    return SurplusAssessment(established=established, procedural_only=procedural)


def _deliberation_preference(
    state: Any, governance_verdict: Any
) -> "SalienceItem | None":
    """#1914 (R1080) — the deliberation's own entry into the ranking.

    Every other route into ``ranked`` is a TEST-STRENGTH property (a refuted
    axis, a corroborated weakness, an unchallenged strength). « The move the
    deliberation put first » is a DISCOURSE property, and the Act III
    contract asks it to be separated from what the solvers established —
    measured on every saved state whose ranking is non-empty, the vote
    winner had NO route into it.

    Enters ONLY when the origin kind is ``vote`` (``governance_origin``,
    #3000: the fallback origins write a strategy or a mediation type into
    ``winner``, not a ranked unit — excluded, each with a witness) AND the
    id resolves to an identified argument (``agent_1``-style designation
    ids never resolve). The verdict is PASSED IN by
    ``build_act3_evidence`` — this module never re-reads the
    ``governance_decisions`` leaf (#1633, one reader per state leaf).
    """
    if governance_verdict is None:
        return None
    winner = getattr(governance_verdict, "winner", None)
    prov = getattr(governance_verdict, "winner_provenance", None)
    mprov = getattr(governance_verdict, "method_provenance", None)
    _warning, _origin, _note, kind = governance_origin(prov, mprov)
    if kind != "vote":
        return None
    wid = str(winner or "").strip()
    args = getattr(state, "identified_arguments", None)
    if not wid or not isinstance(args, dict) or wid not in args:
        return None
    return SalienceItem(
        weight=_WEIGHT_PREFERENCE,
        kind=KIND_PREFERENCE,
        statement=_truncate(
            f"{wid} : le coup que la délibération a placé en tête par son "
            "vote — une préférence de délibération, pas une force établie "
            "par un solveur.",
            _STATEMENT_CAP,
        ),
        cites=(wid, PREFERENCE_CITE),
    )


def _apply_deliberation_preference(
    ranked: List[SalienceItem], pref: SalienceItem
) -> List[SalienceItem]:
    """Graft the deliberation preference onto the capped ranking.

    Never above a ``decisif`` — it inserts directly under the decisive
    block. It SURVIVES the cap: when the test-strength items fill
    ``_MAX_RANKED``, the preference displaces accompanying items from the
    tail, never a decisive one and never itself (the one corner where both
    cannot hold — a decisive block that alone saturates the cap — keeps the
    preference one bounded row over, rather than silently dropping the only
    discourse property). An item that already cites the winner is ANNOTATED
    in place: the annotation is carved OUT of the statement budget so
    truncation can never eat it (the #2960 discipline), and the
    ``deliberation`` anchor travels on that row — no duplicate.
    """
    wid = pref.cites[0]
    for idx, item in enumerate(ranked):
        if wid in item.cites:
            budget = max(0, _STATEMENT_CAP - len(PREFERENCE_SUFFIX))
            ranked[idx] = SalienceItem(
                weight=item.weight,
                kind=item.kind,
                statement=_truncate(item.statement, budget).rstrip()
                + PREFERENCE_SUFFIX,
                cites=tuple(item.cites) + (PREFERENCE_CITE,),
            )
            return ranked
    pos = sum(1 for i in ranked if i.weight == _WEIGHT_DECISIVE)
    ranked.insert(pos, pref)
    while len(ranked) > _MAX_RANKED:
        cut = next(
            (
                j
                for j in range(len(ranked) - 1, -1, -1)
                if ranked[j] is not pref and ranked[j].weight != _WEIGHT_DECISIVE
            ),
            None,
        )
        if cut is None:
            break
        del ranked[cut]
    return ranked


def assess_conclusion_salience(
    state: Any,
    structured_findings: Iterable[Any] = (),
    global_findings: Iterable[Any] = (),
    counters_total: int = 0,
    governance_verdict: Any = None,
) -> ConclusionSalience:
    """Derive the Acte III salience bundle (ranking + zero-shot surplus).

    Deterministic, no LLM, no JVM. ``structured_findings`` and
    ``global_findings`` are the components ``build_act3_evidence`` already
    derives (StructuredArgFinding / GlobalFinding) — passed in rather than
    recomputed so there is exactly one reader per state leaf (the #1633
    lesson). ``counters_total`` is the same honest count the evidence
    bundle carries. ``governance_verdict`` is the already-collected
    governance verdict (``_collect_governance``'s output), passed in for
    the deliberation-preference route (#1914 / R1080) — this module never
    re-reads the ``governance_decisions`` leaf itself.
    """
    roles = classify_specialist_roles(state)
    by_role = {role: [a for a in roles if a.role == role] for role in ROLE_ORDER}

    ranked: List[SalienceItem] = []
    for assignment in by_role[ROLE_DECISIF]:
        ranked.append(
            SalienceItem(
                weight=_WEIGHT_DECISIVE,
                kind=KIND_VULNERABILITY,
                statement=_truncate(assignment.statement, _STATEMENT_CAP),
                cites=tuple(assignment.cites),
            )
        )
    for assignment in by_role[ROLE_CONTRADICTOIRE]:
        ranked.append(
            SalienceItem(
                weight=_WEIGHT_TENSION,
                kind=KIND_TENSION,
                statement=_truncate(assignment.statement, _STATEMENT_CAP),
                cites=tuple(assignment.cites),
            )
        )
    for assignment in by_role[ROLE_CORROBORANT]:
        ranked.append(
            SalienceItem(
                weight=_WEIGHT_ACCOMPANYING,
                kind=KIND_VULNERABILITY,
                statement=_truncate(assignment.statement, _STATEMENT_CAP),
                cites=tuple(assignment.cites),
            )
        )
    ranked.extend(_unchallenged_strengths(state))
    ranked = ranked[:_MAX_RANKED]
    # R1080 on #1914 — the deliberation preference, grafted AFTER the cap so
    # it survives it (never above a decisif; annotate-not-duplicate when the
    # winner is already cited — see ``_apply_deliberation_preference``).
    pref = _deliberation_preference(state, governance_verdict)
    if pref is not None:
        ranked = _apply_deliberation_preference(ranked, pref)

    surplus = _assess_surplus(
        roles, structured_findings, global_findings, counters_total
    )
    return ConclusionSalience(ranked=ranked, surplus=surplus)


def surplus_projection(surplus: SurplusAssessment) -> Dict[str, Any]:
    """#2298 — the structured, privacy-safe projection of the surplus split.

    Categories and counts, never prose: each established item persists its
    NATURE and its opaque anchors — its ``statement`` is deliberately dropped
    (a decisive statement can carry a source excerpt; the projection must
    not open a bypass around the signature scrub). The procedural half is
    counts only. ``carries_non_procedural_surplus`` makes a measured-thin
    document distinguishable from an unwired instrument (non-vacuity).
    """
    items: List[Dict[str, Any]] = [
        {"nature": item.nature, "cites": list(item.cites)}
        for item in surplus.established
    ]
    by_nature: Dict[str, int] = {}
    for item in items:
        by_nature[item["nature"]] = by_nature.get(item["nature"], 0) + 1
    return {
        "established_items": items,
        "established_by_nature": by_nature,
        "procedural_items": len(surplus.procedural_only),
        "carries_non_procedural_surplus": bool(items),
    }


def projection_from_state(state: Any) -> Dict[str, Any]:
    """#2298 — derive the persisted projection from a live state object.

    Re-derives exactly what the Acte III render derived (same deterministic
    reader, no LLM, no JVM), so the persisted aggregate and the rendered
    prose cannot drift. Three-valued on absence (#1019): a run without a
    state object (partial) is named, never conflated with a measured-empty
    surplus.
    """
    if state is None:
        return {
            "established_items": [],
            "established_by_nature": {},
            "procedural_items": 0,
            "carries_non_procedural_surplus": False,
            "unavailable_reason": "no state object (partial run)",
        }
    # Lazy import: the plugin imports this module, so the reverse import
    # must stay inside the function (same pattern as _unchallenged_strengths).
    from .act3_conclusion_plugin import build_act3_evidence

    evidence = build_act3_evidence(state)
    if evidence.salience is None:
        return {
            "established_items": [],
            "established_by_nature": {},
            "procedural_items": 0,
            "carries_non_procedural_surplus": False,
            "unavailable_reason": "salience not derived on this run",
        }
    return surplus_projection(evidence.salience.surplus)
