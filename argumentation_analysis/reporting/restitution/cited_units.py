"""#2967 — the units a writer is asked to DISCUSS reach it whole.

A fixed 220-character head cut showed the Act II narrative and the
deep-synthesis briefing the *setup* of a long unit and dropped what it
*concludes*: on the 06/10 authorized pass, the governance winner kept 31 %
of its text and its operative clause (past character 340) never reached any
writer (#1914).

The budget becomes an ALLOCATION: cited units (the ones a writer is asked
to discuss — attack targets, counter-argument targets, the governance
winner) get their full text up to ``CITED_UNIT_TEXT_CAP``; every other unit
keeps the short cap, so the prompt does not grow with N.

Calibration of the cap (doc_A, 94 units, measured by the coordinator on
the saved state — no saved state lives on a worker seat): median 422,
71/94 longer than 220 (the 75th percentile sits above 220), longest 2 142.
The exact p90 is pending (asked of the coordinator); 2 000 covers the
issue's witness (a cited 700-character unit, whole) with wide margin and
stays under the observed max.

This module carries no heavy imports on purpose: ``deep_synthesis_agent``
imports it, and it must not pull the narrative plugins in.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from .native_dung import is_native_dung_framework  # #3214 — light decoder, no cycle
from .figure_scales import vote_count_phrase  # #3394 — stdlib-only, stays light

# Budget for a CITED unit's text — see the module docstring for the
# calibration and what remains pending.
CITED_UNIT_TEXT_CAP = 2000

# #4417 — budget for a sentence one of OUR instruments wrote (an objection, the
# reason of a detection, a debate reply, a persona's read). It is a guard
# against a runaway answer, not a cut: the longest of the 1,000 recorded on two
# cycles of ten documents holds 696 characters. At the 200 it replaces, 250
# objections of 282 reached the writers without their end.
OWN_SENTENCE_CAP = 1200

# Visible cut marker — the same convention the Act II plugin already used,
# so a reader of either surface meets one marker, and no cut is silent
# (#2967 Expected 3: the briefing used to cut with a bare slice).
CUT_MARKER = " […]"

# A sentence boundary is only used when it preserves at least this share of
# the budget — otherwise a lone early period would throw away almost the
# whole budget to honour the boundary.
_MIN_BOUNDARY_SHARE = 0.5

_SENTENCE_ENDS = (".", "!", "?", "…")

#: The head of the passage a unit quotes. The state writer stores every
#: extracted unit as ``{statement} [quote: "{quote}"]``
#: (``state_writers._write_fact_extraction_to_state``).
_QUOTE_HEAD = '[quote: "'


def unit_statement_and_quote(unit_text: Any) -> Tuple[str, str]:
    """A unit's own statement and the passage it quotes, apart.

    A unit is stored as ``{statement} [quote: "{quote}"]``. The split is at
    the LAST quote head (a statement may itself hold the notation), and the
    quote's closing ``"]`` is not part of the quote. Text without the
    notation is a statement and carries no quote.

    One home for the split: the report's anchor candidates (#4115) and the
    « Spectacular » tab's reader (#4347) read the same notation, so a
    notation that changes changes here. This module stays light on purpose
    (#2967): a reader must not pay for the report's imports.
    """
    text = str(unit_text or "")
    statement, sep, quote = text.rpartition(_QUOTE_HEAD)
    if not sep:
        return text, ""
    if quote.endswith('"]'):
        quote = quote[:-2]
    return statement, quote


def truncate_at_boundary(text: Any, cap: int, marker: str = CUT_MARKER) -> str:
    """Cap length, cutting at a boundary — never mid-word (#2967 Expected 4).

    Preference order: the last sentence boundary inside the head (if it
    keeps at least half the budget), then the last word boundary, then a
    hard cut when the head carries no boundary at all. Every cut carries
    the visible marker; text within the cap is returned untouched.
    """
    if not text:
        return ""
    s = str(text).strip()
    if len(s) <= cap:
        return s
    head = s[:cap]
    sent = max(head.rfind(end) for end in _SENTENCE_ENDS)
    if sent >= int(cap * _MIN_BOUNDARY_SHARE):
        # keep the sentence delimiter — cutting AT it must not swallow it
        return head[: sent + 1].rstrip() + marker
    word = head.rfind(" ")
    if word > 0:
        return head[:word].rstrip() + marker
    return head.rstrip() + marker


def _final_sentence_start(s: str) -> int:
    """Where the final sentence starts: right after the last sentence end
    that is followed by more prose (a delimiter at the very end closes the
    final sentence itself; a decimal point is followed by a digit, not a
    space, so it never splits a number)."""
    for i in range(len(s) - 1, -1, -1):
        if s[i] in _SENTENCE_ENDS:
            rest = s[i + 1 :]
            if rest[:1] in (" ", "\t", "\n") and any(ch.isalnum() for ch in rest):
                return i + 1
    return 0


def truncate_head_and_tail(
    text: Any, head_cap: int, tail_cap: int, marker: str = CUT_MARKER
) -> str:
    """#3231 — head cap, plus the final sentence: a producer states its hedge
    at the END of its reasoning.

    A detector justifies, then qualifies (« this match is tentative ») — the
    qualifier lives in the last sentence, past any head cap: on the stored
    R1110 states every speaker justification runs longer than 200 characters,
    and the renders cut at 200 presented a detection its producer called
    tentative as an established fault. The head keeps the reasoning's setup
    (``truncate_at_boundary``, visible marker), the tail keeps the producer's
    own standing, and both stay bounded: the final sentence is itself capped
    on a boundary with the same visible marker. Text within the head cap is
    returned untouched, as ever.
    """
    if not text:
        return ""
    s = str(text).strip()
    if len(s) <= head_cap:
        return truncate_at_boundary(s, head_cap, marker)
    head = truncate_at_boundary(s, head_cap, marker)
    start = _final_sentence_start(s)
    if start > 0:
        tail_source = s[start:]
    else:
        # One sentence, no boundary: the qualifier lives at the text's END —
        # the tail is the end, not a repetition of the head's first words.
        tail_source = s[-tail_cap:]
    tail = truncate_at_boundary(tail_source, tail_cap, marker)
    return f"{head} {tail}" if tail else head


def governance_winner_id(state: Any) -> Optional[str]:
    """The last non-trivial governance decision's winner.

    Mirrors act2's ``_collect_governance`` for the single question "who
    wins" (same trivial guard: a winner needs a method, a value, and not
    the placeholder). Kept here so consumers that must not import the
    narrative plugins (the deep-synthesis briefing) read the same answer.
    """
    decisions = getattr(state, "governance_decisions", None)
    if not isinstance(decisions, list):
        return None
    winner: Optional[str] = None
    for d in decisions:
        if not isinstance(d, dict):
            continue
        method = str(d.get("method", "")).strip()
        w = str(d.get("winner", "")).strip()
        if not method or not w or w == "N/A":
            continue
        winner = w
    return winner


def divergent_winner_texts(
    winners: Sequence[str],
    unit_texts: Mapping[str, Any],
    cap: int = CITED_UNIT_TEXT_CAP,
) -> List[Tuple[str, str]]:
    """``(winner_id, text)`` for each divergent winner, text ``""`` untracked.

    Why the pair travels instead of the bare id (#2965/#2980): the R1071
    replays measured that a writer does not join an id to its unit across a
    long prompt — a divergence line carrying only ``arg_16``, ``arg_23``
    leaves it two bad choices (copy the raw id, and the readability gate
    flags the render; or say "the methods disagree" without saying what
    each winner argues, the role-only form that measured 1/5 attribution).
    Resolution mirrors ``governance_winner_text``: the unit's text through
    ``truncate_at_boundary``; a winner absent from the map keeps ``""`` so
    its id can stay on the line.
    """
    pairs: List[Tuple[str, str]] = []
    for w in winners:
        wid = str(w).strip()
        if not wid:
            continue
        text = unit_texts.get(wid) if isinstance(unit_texts, Mapping) else None
        pairs.append((wid, truncate_at_boundary(text, cap) if text else ""))
    return pairs


def render_divergence_clause(
    winner_texts: Sequence[Tuple[str, str]],
    cap: int = CITED_UNIT_TEXT_CAP,
    support_by_option: Optional[Mapping[str, int]] = None,
    methods_by_option: Optional[Mapping[str, Sequence[str]]] = None,
    n_methods_decided: Optional[int] = None,
    examination_by_unit: Optional[Mapping[str, str]] = None,
) -> str:
    """The divergent-vote clause: each winner by its TEXT, an id only when no
    text was localized (#2965/#2980 — « ne recopie NI un identifiant
    technique brut »). Empty string when fewer than two winners: the clause
    is earned by the record, never unconditional.

    #3001 (a′) — each winner's QUALITATIVE support band travels next to its
    text (#2989): in a divergence the aggregate number says nothing about
    which winner is solid, and the band stays qualitative (#1914 — never a
    counter). Absent population → no band (honest absence).

    The renderer bounds its OWN text (#2908 census, rework 3): the census
    reads an interpolation of a doc-text name with no bound as a
    whole-document read — it cannot see that ``divergent_winner_texts``
    already capped the pair, and a future caller may hand this renderer raw
    unit text. Each surface carries its own bound; ``truncate_at_boundary``
    is idempotent, so a pair already cut upstream is returned untouched.
    """
    if len(winner_texts) < 2:
        return ""
    parts = []
    for wid, text in winner_texts:
        if text:
            fragment = f"celui qui dit : « {truncate_at_boundary(text, cap)} »"
        else:
            fragment = f"l'option d'identifiant « {wid} » (texte non localisé)"
        band = qualitative_support_band(
            support_by_option.get(wid) if support_by_option else None,
            n_methods_decided,
            supporting_methods=(
                methods_by_option.get(wid) if methods_by_option else None
            ),
        )
        if band:
            fragment += f" — soutenu {band}"
        # #3308 — the winner's fallacy-examination status rides the line that
        # names it (R1127a: the methods' divergent winners were told to carry
        # « pas de défaut net » while the pass had never looked at them).
        status = examination_by_unit.get(wid) if examination_by_unit else None
        if status:
            fragment += f" — {status}"
        parts.append(fragment)
    joined = " et ".join(parts)
    return (
        f" Le vote DIVERGE entre les méthodes : {joined} sortent gagnants selon "
        "la méthode consultée — la conclusion doit le dire (nomme ce que "
        "défend chacun), pas le réduire à un gagnant unique."
    )


GOVERNANCE_MODEL_WARNING = (
    "ATTENTION : ce verdict governance est une RECOMMANDATION DE STRATÉGIE "
    "(issue d'un seul appel LLM, pas d'une délibération multi-agent réelle, "
    "pas un classement d'arguments). Présente-la comme une stratégie de "
    "résolution recommandée par le modèle, PAS comme une caution de "
    "légitimité procédurale indépendante."
)


def governance_origin(
    winner_provenance: Any,
    method_provenance: Any = None,
) -> Tuple[str, Optional[str], str, str]:
    """How a governance winner was designated, and the warning it earns.

    The origin is ``winner_provenance`` — written by
    ``state_writers._write_governance_to_state`` (#2969) — **never**
    ``extraction_method``. Since GE-4 #1462 an LLM assessment can run *and* a
    formal vote decide the winner: ``extraction_method == "llm"`` says only
    that an assessment happened, so framing the verdict on it made Act II tell
    the reader a vote was a model ranking (R1077 paid pass on ``doc_A``,
    ``llm`` + ``vote_aggregate`` — the wording was false).

    Returns ``(warning, origin, note, kind)``. ``kind`` says WHAT THE ORIGIN'S
    PRODUCER WRITES INTO ``winner`` — measured on the real producers (R1078
    review of #3000): the two fallback paths do not write a ranked unit at
    all, and framing their winners as ranked arguments was the R1078 blocker.

    * ``vote_aggregate`` → no warning, ``"le vote de la délibération"``
      (#3238 — the label used to be ``"le vote social-choice"``, a
      code-written English token both acts' prompts carried and the writer
      copied onto the reader surface; a model-recommended *method* is
      carried in ``note``, not the verdict);
      ``kind="vote"`` — ``winner`` is a ranked unit id;
    * ``llm_resolution`` → the model-recommendation warning; ``kind=
      "llm_strategy"`` — the writer stores the LLM's
      ``recommended_resolution`` (``"compromise"``/…), a STRATEGY, not an
      argument;
    * ``conflict_resolution`` → no warning, ``kind="mediation"`` — the writer
      stores the mediation's ``resolution_type`` (``"collaborative"``/…),
      an outcome TYPE, not a unit;
    * unrecorded/unknown → ``origin`` is ``None``, ``kind="unrecorded"``: the
      caller states the origin is unrecorded and does NOT guess it
      (anti-#1019 — absence is not a vote, and a vote is not an absence).
    """
    provenance = (
        winner_provenance.strip()
        if isinstance(winner_provenance, str) and winner_provenance.strip()
        else ""
    )
    if provenance == "vote_aggregate":
        note = (
            "méthode de vote recommandée par le modèle"
            if method_provenance == "llm_recommendation"
            else ""
        )
        return "", "le vote de la délibération", note, "vote"
    if provenance == "llm_resolution":
        return (
            GOVERNANCE_MODEL_WARNING,
            "une recommandation de stratégie du modèle",
            "",
            "llm_strategy",
        )
    if provenance == "conflict_resolution":
        return "", "une médiation de conflit", "", "mediation"
    return "", None, "", "unrecorded"


#: #3394 cycle 2 — the vote methods' reader-facing names. The aggregate's
#: ``winners_per_method`` keys are code identifiers ("majority", "stv");
#: the cycle-0 renders named NONE of them (« à l'unanimité des méthodes »),
#: so a reader could not tell which vote had run. An unknown key prints as
#: itself — never dropped, never guessed (anti-#1019).
VOTE_METHOD_LABELS_FR = {
    "majority": "majorité",
    "plurality": "pluralité",
    "borda": "Borda",
    "condorcet": "Condorcet",
    "quadratic": "vote quadratique",
    "byzantine": "consensus byzantin",
    "raft": "Raft",
    "approval": "vote par approbation",
    "stv": "vote unique transférable",
    "copeland": "Copeland",
    "schulze": "Schulze",
    "condorcet_winner": "vainqueur de Condorcet",
}


def _vote_method_names_fr(methods: Optional[Sequence[str]]) -> str:
    """The methods' names, in French, in the record's own order.

    Unknown identifiers print as themselves (a future method must not lose
    its name to this map); an empty input prints nothing.
    """
    if not methods:
        return ""
    return ", ".join(VOTE_METHOD_LABELS_FR.get(m, m) for m in methods)


def _protocols_apart(n: Optional[int]) -> str:
    """« , plus deux protocoles de consensus » — the protocols, named apart.

    #3394 (tranche R1145): a protocol is not a scrutin, so it never enters
    the vote's fraction — but a reader who only saw « 9 des 10 scrutins »
    would not know two other measured procedures ran. The clause names their
    COUNT as what they are. Nothing for zero: a protocol that did not decide
    (or did not run) is an honest absence, and the phrase would advertise a
    procedure the record does not carry.
    """
    if not n or n <= 0:
        return ""
    if n == 1:
        word = "un protocole de consensus"
    elif n == 2:
        word = "deux protocoles de consensus"
    else:
        # The population is two by construction (``CONSENSUS_PROTOCOLS``);
        # a third would print its count rather than borrow a word.
        word = f"{n} protocoles de consensus"
    return f", plus {word}"


def qualitative_support_band(
    support: Optional[int],
    n_methods_decided: Optional[int],
    winner_basis: Optional[str] = None,
    supporting_methods: Optional[Sequence[str]] = None,
    n_consensus_protocols: Optional[int] = None,
) -> Optional[str]:
    """The band of a vote's support, carrying its count (#3001 a′, #3394).

    The R1077 census found the support population was dropped before the
    record: "11 methods out of 12" and "the plurality fallback tier only"
    are two different verdicts the Acts rendered with the same sentence.

    #3394 — the band now carries the COUNT (« 9 des 12 méthodes » then,
    # « 9 des 10 scrutins » since the R1145 tranche), measured from the same
    # record. Cycle 0's renders read « une large majorité des méthodes de
    # vote » with no number behind it, and the panel's reader — a
    # non-specialist — could not tell 9 of 12 from 5 of 11. The word stays
    # (it is the honest characterisation); the count rides it. #1914's
    # no-digits clause is superseded ON THIS LINE for the counted form: what
    # it banned was a bare counter without its population, and
    # ``vote_count_phrase`` prints both sides of the fraction or nothing.

    The bands derive from the DEFINITION (R1080 rework): "majorité" is
    spoken only when 2s > n — strictly more than half of the deciding
    methods — so a tie (2s == n) and any support below half render the
    honest no-majority band (« par une partie seulement des scrutins »).
    The pre-rework else branch said « une majorité étroite » for every
    support below 2/3, which the coordinator's enumeration measured as 108
    affirmative false majorities on the grid n 1..12 — including every
    divergent vote's weakest winner.

    The broad-majority test deliberately precedes the plurality branch
    (cross-review #3006): this is a band of SUPPORT, and a fallback-tier
    winner carried by at least 2/3 of the deciding methods reads as broad
    support. ``winner_basis`` names the deciding tier only in the
    "de justesse" bands, where the narrowness of the decision is the fact
    being rendered — and the plurality branch never borrows the word
    "majorité": the fallback tier can decide while the winner holds no
    majority at all.

    ``None`` when the population is absent (no band without a measured
    support — honest absence, anti-#1019).
    """
    if not n_methods_decided or support is None or support <= 0:
        return None
    n = n_methods_decided
    s = support
    # #3394 (tranche R1145) — the population is the SCRUTINS: « 9 des 10
    # scrutins, plus deux protocoles de consensus ». The two protocols are
    # named apart — their count closes the band sentence, AFTER the named
    # scrutins, so the clause qualifies the population and never reads as one
    # more name in the list. They never enter the fraction.
    apart = _protocols_apart(n_consensus_protocols)
    count = vote_count_phrase(s, n)
    # #3394 cycle 2 — the names ride the count, but ONLY when they are
    # exactly as many as the counted support: a caller whose names and
    # counts disagree hands the reader a fraction and a list that do not
    # describe the same vote, so the names stay home (the count is the
    # measured half; the names are read, never recomputed here).
    names = _vote_method_names_fr(supporting_methods)
    if names and len(supporting_methods or ()) != s:
        names = ""
    if count and names:
        counted = f" ({count} : {names})"
    elif count:
        counted = f" ({count})"
    elif names:
        counted = f" ({names})"
    else:
        counted = ""
    if s >= n:
        return f"à l'unanimité des scrutins qui ont décidé{counted}{apart}"
    if 3 * s >= 2 * n:
        return f"par une large majorité des scrutins{counted}{apart}"
    if winner_basis == "plurality":
        if 2 * s > n:
            return (
                "de justesse, par une majorité étroite des scrutins, au "
                f"palier de repli{counted}{apart}"
            )
        return (
            "de justesse, au palier de repli — aucune option ne s'était "
            f"clairement imposée parmi les scrutins{counted}{apart}"
        )
    if 2 * s > n:
        return f"de justesse, par une majorité étroite des scrutins{counted}{apart}"
    return f"par une partie seulement des scrutins{counted}{apart}"


def render_governance_lead(
    method: str,
    winner: str,
    winner_text: str,
    winner_provenance: Any,
    method_provenance: Any = None,
    tail: str = "",
    support_by_option: Optional[Mapping[str, int]] = None,
    methods_by_option: Optional[Mapping[str, Sequence[str]]] = None,
    n_methods_decided: Optional[int] = None,
    winner_basis: Optional[str] = None,
    n_consensus_protocols: Optional[int] = None,
    examination: str = "",
) -> Tuple[str, str]:
    """The GOUVERNANCE line of both Acts' prompts — one renderer, no drift.

    Both Acts used to build this line independently (R1077: Act III said
    "vote social-choice" whatever the origin; R1078: both dressed a strategy
    as « l'argument arrivé en tête »). The framing keys on the origin AND on
    the KIND of value the origin's producer writes into ``winner`` (see
    :func:`governance_origin`): a strategy is named as a strategy, a mediation
    type as a mediation — the ranked-argument framing is reserved for the
    kinds whose ``winner`` IS a unit id (``vote``, ``unrecorded``).

    #3001 (a′) — for ``kind == "vote"`` ONLY, the lead carries a bounded
    robustness clause: the winner's qualitative support band (see
    :func:`qualitative_support_band`), with the instruction to keep it
    qualitative. It grafts onto the ``kind`` framing of #3000 and never
    fires for a fallback origin, whose winner is not a unit at all.

    Returns ``(warning, lead)`` — the caller appends the divergence clause
    (#2989, votes only) to the lead, then the warning and the lead to its
    deliberation lines.
    """
    warning, origin, note, kind = governance_origin(
        winner_provenance, method_provenance
    )
    if kind == "llm_strategy":
        lead = (
            f"  - GOUVERNANCE : sous la méthode interne « {method} », "
            f"l'évaluation d'un modèle RECOMMANDE la stratégie de résolution "
            f"« {winner} » — une STRATÉGIE recommandée, PAS un argument "
            "classé : ne la présente jamais comme « l'argument arrivé en "
            "tête » ni comme un vote. "
        )
    elif kind == "mediation":
        lead = (
            f"  - GOUVERNANCE : les conflits ont été résolus par une "
            f"MÉDIATION de type « {winner} » — une résolution de conflit, "
            "PAS un vote et pas un argument classé. "
        )
    elif winner_text:
        desig_arg = (
            f"désigné par {origin}{' (' + note + ')' if note else ''}"
            if origin is not None
            else "retenu par la gouvernance (origine non enregistrée)"
        )
        lead = (
            f"  - GOUVERNANCE : sous la méthode interne « {method} », "
            f"l'argument {desig_arg} est celui qui dit : « {winner_text} ». "
            "Présente-le par ce qu'il dit (paraphrase fidèle), ne recopie NI "
            "un identifiant technique brut NI le nom de méthode snake_case. "
        )
    else:
        desig_option = (
            f"désignée par {origin}{' (' + note + ')' if note else ''}"
            if origin is not None
            else "retenue par la gouvernance (origine non enregistrée)"
        )
        lead = (
            f"  - GOUVERNANCE : sous la méthode interne « {method} », "
            f"l'option d'identifiant interne « {winner} » a été "
            f"{desig_option}. DÉCRIS cette option par son RÔLE dans la "
            "prose (p.ex. « l'argument arrivé en tête »), ne recopie PAS "
            "l'identifiant technique brut ni le nom de méthode snake_case. "
        )
    if kind == "vote":
        # #3159 — the lead said WHO the vote designated, never WHAT it ranked.
        # R1107c's Act II turned « chosen by the vote » into « le mieux tenu de
        # tout le discours » — a quality verdict the vote never issued.
        lead += (
            "Ce vote classe des OPTIONS en concurrence (les arguments comme "
            "réponses possibles) — il ne mesure pas leur qualité : ne le "
            "présente jamais comme un classement de tenue. "
        )
        band = qualitative_support_band(
            support_by_option.get(str(winner).strip()) if support_by_option else None,
            n_methods_decided,
            winner_basis,
            supporting_methods=(
                methods_by_option.get(str(winner).strip())
                if methods_by_option
                else None
            ),
            # #3394 (tranche R1145) — the protocols are named apart, never
            # counted in the vote's fraction.
            n_consensus_protocols=n_consensus_protocols,
        )
        if band:
            # #3394 — the band itself now carries the counted support
            # (« 9 des 12 méthodes »), measured from the record. The old
            # instruction to render the support « jamais sous forme de
            # compteur » is removed with it: it existed to stop the writer
            # inventing a number; the number is now given, and a rule that
            # contradicts the given fact would only breed drift.
            lead += f"Le soutien de ce verdict : {band}."
    # #3308 — what the fallacy pass established about THIS unit's defects.
    # R1127a: Act III told the reader a divergent winner's units carried
    # « pas de défaut net » where the pass had never examined them — an
    # absence of examination read as an absence of defect (#2966/#1019).
    # The status travels on the line that designates the unit (#2965's rule),
    # and only for the origins whose ``winner`` IS a unit id: a strategy or a
    # mediation type has no fallacy record to report.
    if examination and kind in ("vote", "unrecorded"):
        lead += f"Statut d'examen des sophismes de cet argument : {examination}. "
    return warning, lead + tail


def act2_joined_unit_ids(
    state: Any, cited_order: Sequence[str]
) -> List[Tuple[str, str]]:
    """Units Act II weighs that an argument-map edge joins to a citation (#3214).

    Act III selects its units from populations the conclusion asks about
    (winner, salience, findings, ``cited_unit_ids``); Act II weighs EVERY
    unit. A reply the speaker makes — an attack edge in the graph built from
    the extracted arguments — reached Act III only when some citation
    population happened to include it, and on the measured state it did not:
    Act III then denied, in good faith, the reply Act II had weighed.

    The join is deliberately NARROW: only a unit ``identified_arguments``
    holds AND a map edge joins to a unit already in ``cited_order`` (either
    direction — a reply attacks the charge; a charge attacks what it
    answers). Sidecar frameworks are skipped (#1912: their extensions are
    not native evidence, and neither are their edges), and an edge whose
    other end the units table does not hold joins nothing. Support
    relations are read too (#3214 rework — #1645's relation, which the
    review measured wired in after all): ``bipolar_results[*].supports``
    carries unit-to-unit pairs on the measured states, joined under the
    same filters with its own wording. Older states write text-shaped
    support pairs; those ends match no key of the units table and join
    nothing, exactly like an attack edge to a lost id.

    Returns ``(unit_id, relation)`` pairs ordered by the cited neighbor's
    position in ``cited_order`` (a unit joined to an early citation first),
    ties by id — deterministic, and the joined population stays AFTER the
    citations it extends (#3214: the order of what Act III cites first does
    not change). The relation names that neighbor: ``attaque {cite}``,
    ``attaqué par {cite}``, ``soutient {cite}`` or ``soutenu par {cite}``.
    A unit both attacked and supported keeps its best edge under that same
    order (attack first on a tie).
    """
    args = getattr(state, "identified_arguments", None)
    if not isinstance(args, dict) or not args:
        return []
    cited = [str(u).strip() for u in cited_order if str(u or "").strip()]
    cited_set = set(cited)
    position = {u: i for i, u in enumerate(cited)}
    frameworks = getattr(state, "dung_frameworks", None)
    if not isinstance(frameworks, dict):
        return []
    # best edge per candidate: (neighbor position, unit id) then its relation
    best: Dict[str, Tuple[int, str, str]] = {}

    def _offer(cand: str, cite: str, rel: str) -> None:
        # only an edge between two WEIGHED units is a join — a method
        # name or a lost id on either end is not a relation between units
        if cand in cited_set or cite not in cited_set:
            return
        if cand not in args or cand == cite:
            return
        key = (position[cite], cand)
        current = best.get(cand)
        if current is None or key < (current[0], cand):
            best[cand] = (position[cite], cite, rel)

    for fw in frameworks.values():
        if not (isinstance(fw, dict) and is_native_dung_framework(fw)):
            continue
        attacks = fw.get("attacks")
        if not isinstance(attacks, list):
            continue
        for atk in attacks:
            if not (
                isinstance(atk, (list, tuple))
                and len(atk) == 2
                and all(isinstance(x, str) for x in atk)
            ):
                continue
            a, b = atk[0].strip(), atk[1].strip()
            _offer(a, b, f"attaque {b}")
            _offer(b, a, f"attaqué par {a}")
    # #3214 rework — the support edges (#1645): same shape (string pairs),
    # same filters, their own relation wording.
    bipolar = getattr(state, "bipolar_results", None)
    if isinstance(bipolar, list):
        for entry in bipolar:
            if not isinstance(entry, dict):
                continue
            supports = entry.get("supports")
            if not isinstance(supports, list):
                continue
            for sup in supports:
                if not (
                    isinstance(sup, (list, tuple))
                    and len(sup) == 2
                    and all(isinstance(x, str) for x in sup)
                ):
                    continue
                a, b = sup[0].strip(), sup[1].strip()
                _offer(a, b, f"soutient {b}")
                _offer(b, a, f"soutenu par {a}")
    return [
        (cand, rel)
        for cand, (_pos, _cite, rel) in sorted(
            best.items(), key=lambda item: (item[1][0], item[0])
        )
    ]


def cited_unit_ids(state: Any) -> Set[str]:
    """Ids of the units a writer is asked to DISCUSS (#2967 Expected 2).

    Three populations, all opaque ``arg_N`` ids already in the state:
    attack targets (a fallacy names its ``target_argument_id``),
    counter-argument targets (``target_arg_id``), and the governance
    winner. On doc_A the ranked-salience items overlap these three
    populations (issue #2965's measured table); #2965's Act III slice
    extends this set when it wires the excerpts to the citations.
    """
    ids: Set[str] = set()
    fallacies = getattr(state, "identified_fallacies", None)
    if isinstance(fallacies, dict):
        for fdata in fallacies.values():
            if isinstance(fdata, dict):
                tid = str(fdata.get("target_argument_id") or "").strip()
                if tid:
                    ids.add(tid)
    counters = getattr(state, "counter_arguments", None)
    if isinstance(counters, list):
        for ca in counters:
            if isinstance(ca, dict):
                tid = str(ca.get("target_arg_id") or "").strip()
                if tid:
                    ids.add(tid)
    winner = governance_winner_id(state)
    if winner:
        ids.add(winner)
    return ids
