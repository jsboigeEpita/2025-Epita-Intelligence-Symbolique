# -*- coding: utf-8 -*-
"""The named convergence of the discriminating lenses on one argument (#3884).

Track A (#3885) measures, per lens, what the judge credited on the panel: a
lens that discriminates — that tells two arguments apart — but whose own
sentence the judge never credited has no form the reader sees. This resolver
reads that ledger and gathers, for one argument, the lenses that discriminate
on the same passage.

The sentence that tells it is WRITTEN BY THE CODE, after the writer. The
first form asked the writer to say it (a prompt block, a consigne, one
exception to the no-method-name rule): on the paired Haiku increment the
block reached the prompt on 3/3 draws and the writer carried none of it —
one named lens out of three per passage, no figure. A rule the writer does
not follow is not a rule, and a harder consigne is not the repair. So the
prompt no longer asks (:func:`apply_convergence_sentences` writes), and the
reader receives the convergence whatever the writer did with it.

The rules the issue sets, and where each one is held:

* a lens whose discriminating finding the judge never credited travels in this
  convergence sentence — it has no other carrier (``ROUTE_CONVERGENCE``);
* a lens that never discriminates, and that no judge family credits, is not
  presented as a finding: it stays in the coverage statement
  (``ROUTE_COVERAGE``); a lens a judge credits keeps its own form even when
  it discriminates nothing — the credit decides, not the hope (``ROUTE_OWN_FORM``);
* the sentence says what it is — a passage other arguments lean on, and that is
  itself cracked — never « l'analyse établit » (the figure is the wording);
* the passage is designated by what it says (#3296): its own words, exactly
  as the document carries them, never an id or a letter
  (:func:`verbatim_anchor`); a passage whose words cannot be found that way
  gets no sentence, and the motif counts it;
* the sentence enters the act only where the reading guards let it
  (:func:`apply_convergence_sentences`): in the beat that designates the
  passage when there is one, else in one closing paragraph.

The threshold is three lenses on one passage. Two instruments agreeing is a
coincidence of readings; three named methods on one point is what the grid's
S3 credits.

The DeLP lens (#3906) reaches a passage through the derivation join of #3855
(``orchestration.delp_derivation``): each program line carries the inventory
ids it was derived from (#3845), and the stricter quote join takes them to
the units. A decided query settles a literal; the lines whose head unifies
with it are its support, the lines whose head unifies with its complement are
the side the dialectic overturns. A query that strict knowledge decides (its
literal or complement heads a fact or a strict rule) names no passage: the
dialectic weighed nothing. A line whose join is ambiguous names no passage,
and an ``UNKNOWN`` answer decides nothing.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from argumentation_analysis.agents.core.logic.bipolar_insight import (
    detect_multi_dependent_supports,
)
from argumentation_analysis.core.fallacy_attribution import is_speaker_move
from argumentation_analysis.reporting.restitution.aspic_attack_origin import (
    is_report_authored_attack,
)
from argumentation_analysis.orchestration.delp_derivation import (
    COVER_PARTIAL_JOIN,
    delp_head,
    delp_literal,
    delp_unifies,
    derivation_view,
    program_lines,
    query_results,
    read_delp_record,
    strict_knowledge_decides,
    strict_program_heads,
)
from argumentation_analysis.utils.taxonomy_loader import generic_fallacy_name
from .cited_units import CUT_MARKER, truncate_at_boundary
from .fr_accord import accord
from .movement_render_contract import _runs
from .native_dung import (
    decode_accepted_members,
    decode_native_dung,
    grounded_labelling,
    is_native_dung_framework,
    sourced_rejection_attacks,
)
from .quote_fidelity import (
    citation_fragments,
    folded_with_offsets,
    normalise_for_citation,
)
from .readability_gate import ReadabilityGate
from .reader_vocabulary_check import check_reader_vocabulary

#: The tracked credit ledger (Track A, #3885). Its counts are per lens and
#: per judge family — no document id, no quote.
LEDGER_PATH = (
    Path(__file__).resolve().parents[2] / "evaluation" / "lens_credit_ledger.json"
)

#: The routes a lens can take, read from the ledger.
ROUTE_CONVERGENCE = "convergence"
ROUTE_OWN_FORM = "own_form"
ROUTE_COVERAGE = "coverage"

#: The roles a lens plays on a passage.
ROLE_PORTEUR = "porteur"
ROLE_FRAGILE = "fragile"

#: The figures the sentence may use. Each says what the passage IS; none of
#: them says that the analysis established anything.
FIGURE_KEYSTONE = "clef de voûte fissurée"
FIGURE_SUPPORT = "appui partagé"
FIGURE_CRACKED = "point fragile"

#: What each figure is called in the sentence (article included) and what it
#: says in plain words — the closing gloss a non-specialist reads.
_FIGURE_PHRASES: Dict[str, Tuple[str, str]] = {
    FIGURE_KEYSTONE: (
        "une clef de voûte fissurée",
        "un passage sur lequel d'autres arguments s'appuient, et qui est lui-même fissuré",
    ),
    FIGURE_SUPPORT: (
        "un appui partagé",
        "un passage sur lequel d'autres arguments s'appuient",
    ),
    FIGURE_CRACKED: ("un point fragile", "un passage qui tient mal"),
}

#: How a count of lenses is said at the head of the sentence.
_COUNT_WORDS: Dict[int, str] = {3: "Trois", 4: "Quatre", 5: "Cinq", 6: "Six"}

#: The lenses this resolver reads, and the name the prose gives them.
LENS_BIPOLAR = "bipolar"
LENS_JTMS = "jtms"
LENS_ASPIC = "aspic"
LENS_DELP = "delp"
LENS_DUNG = "dung"
LENS_FALLACY = "fallacy"

#: The DeLP name carries « DeLP » and never « argumentation défaisable »: that
#: stem credits ASPIC+ in the credit tracer (#3885), so a DeLP sentence named
#: that way would be credited to the wrong lens (#3906).
LENS_NAMES_FR: Dict[str, str] = {
    LENS_BIPOLAR: "argumentation bipolaire",
    LENS_JTMS: "maintenance des croyances (JTMS)",
    LENS_ASPIC: "argumentation défaisable (ASPIC+)",
    LENS_DELP: "logique défaisable (DeLP)",
    LENS_DUNG: "argumentation abstraite (Dung)",
    LENS_FALLACY: "détection de sophismes",
}

#: Each lens as the sentence names it: with its article, so the sentence reads
#: as French and not as a list of labels. The name stays whole in it — the
#: credit tracer reads a stem (#3885).
LENS_WITH_ARTICLE_FR: Dict[str, str] = {
    LENS_BIPOLAR: "l'argumentation bipolaire",
    LENS_JTMS: "la maintenance des croyances (JTMS)",
    LENS_ASPIC: "l'argumentation défaisable (ASPIC+)",
    LENS_DELP: "la logique défaisable (DeLP)",
    LENS_DUNG: "l'argumentation abstraite (Dung)",
    LENS_FALLACY: "la détection de sophismes",
}

#: The order the lines take, so the block never depends on a dict's order.
LENS_ORDER: Tuple[str, ...] = (
    LENS_BIPOLAR,
    LENS_JTMS,
    LENS_ASPIC,
    LENS_DELP,
    LENS_DUNG,
    LENS_FALLACY,
)

#: What a DeLP signal says the dialectic did to the conclusion the passage's
#: rule supports (``LensSignal.kind`` under the DeLP lens). ``mixed``: the
#: passage feeds both camps; ``contested``: it feeds conclusions the dialectic
#: overturns or leaves open, and none that holds.
DELP_WARRANTED = "warranted"
DELP_DEFEATED = "defeated"
DELP_UNDECIDED = "undecided"
DELP_MIXED = "mixed"
DELP_CONTESTED = "contested"

#: The answers that decide something. ``UNKNOWN`` (the literal is not in the
#: program's language) decides nothing and yields no signal.
_DELP_DECIDED = ("YES", "NO", "UNDECIDED")

#: How many lenses must land on the same passage for a convergence to be told.
#: Two instruments agreeing is a coincidence of readings; three named methods
#: on one point is what the grid's S3 credits.
MIN_NAMED_LENSES = 3

#: The formal findings' kinds, mapped to the ledger's lens names. A finding
#: whose lens never discriminates is coverage, not a finding.
FORMAL_KIND_TO_LENS: Dict[str, str] = {
    "pl": "propositional",
    "fol": "fol",
    "modal": "modal",
}


@dataclass(frozen=True)
class LensRoute:
    """What the ledger says about one lens's credit."""

    lens: str
    route: str
    discriminates: int
    credited_passes: int


@dataclass(frozen=True)
class LensSignal:
    """One lens, one passage, and what it saw there.

    ``detail`` is the prompt register (never printed to the reader). ``kind``
    is the fallacy's taxonomy name under the fallacy lens, and what the
    dialectic did to the supported conclusion under the DeLP lens
    (``DELP_*``) — the one datum the sentence needs that the roles and the
    related units do not carry.
    """

    lens: str
    roles: Tuple[str, ...]
    detail: str
    related: Tuple[str, ...] = ()
    kind: str = ""
    records: Tuple[Tuple[str, str, str], ...] = ()


@dataclass(frozen=True)
class NamedConvergence:
    """A passage several lenses discriminate on, and what it is."""

    unit_id: str
    signals: Tuple[LensSignal, ...]
    load_bearing: bool
    fragile: bool
    figure: str

    @property
    def lenses(self) -> Tuple[str, ...]:
        """The distinct lenses, in the block's order."""
        return tuple(signal.lens for signal in self.signals)


class _StateView:
    """The mapping form of a state, read by attribute (#3560 item 25b)."""

    def __init__(self, data: Mapping[str, Any]) -> None:
        object.__setattr__(self, "_data", data)

    def __getattr__(self, name: str) -> Any:
        data = object.__getattribute__(self, "_data")
        try:
            return data[name]
        except KeyError:
            raise AttributeError(name) from None


def _state_view(state: Any) -> Any:
    """Accept the mapping form of a state; pass an object through."""
    if isinstance(state, Mapping):
        return _StateView(state)
    return state


def _read(state: Any, name: str, default: Any = None) -> Any:
    """Read one field off a state, in either form."""
    if isinstance(state, Mapping):
        return state.get(name, default)
    return getattr(state, name, default)


def load_credit_ledger(path: Optional[Path] = None) -> Mapping[str, Any]:
    """The tracked credit ledger (Track A, #3885).

    The file is a tracked asset of the repository: a checkout without it is a
    broken checkout, and the reader says so instead of quietly deciding that
    no lens is credited.
    """
    target = Path(path) if path is not None else LEDGER_PATH
    with open(target, encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, Mapping):
        raise ValueError(
            f"the credit ledger at {target} is not a table of counts "
            f"(got {type(payload).__name__})"
        )
    return payload


def _route_of(row: Mapping[str, Any]) -> str:
    """The route one lens row carries.

    A lens the judge credited keeps its own form, whether or not it
    discriminates: the ledger exists to route by what the judge credits, and
    moving a credited sentence out of its place spends a measured credit on a
    hope. Measured on c23b: the modal lens discriminates on no document, and
    the judge still credits its Act II sentence as a formal surplus (S1) in
    5 items under l6 and 7 under z2. Among the uncredited lenses, one the
    panel never read, or one that never told two arguments apart, is
    coverage; one that discriminates travels in the convergence sentence.
    """
    discriminates = int(row.get("discriminates") or 0)
    credited = int(row.get("credited_passes") or 0)
    unread = int(row.get("unread") or 0)
    if credited:
        return ROUTE_OWN_FORM
    if unread or not discriminates:
        return ROUTE_COVERAGE
    return ROUTE_CONVERGENCE


def credit_routes(
    ledger: Mapping[str, Any],
    cycle: Optional[str] = None,
    judge: Optional[str] = None,
) -> Dict[str, LensRoute]:
    """The routes the ledger gives, one per lens.

    The ledger holds one table per cycle and one per judge family. The last
    cycle is the most recent measurement. Its families are read together:
    a lens is credited when any family credits it, and travels in the
    convergence sentence only when every family leaves it latent — a lens
    latent under one judge only is that judge's blind spot, not the act's
    (#3882). The order the families were written in decides nothing. Either
    the cycle or one family can be named explicitly.
    """
    tags = ledger.get("tags")
    if not isinstance(tags, Mapping) or not tags:
        raise ValueError("the credit ledger carries no cycle")
    cycle_key = cycle if cycle is not None else next(reversed(list(tags)))
    families = tags.get(cycle_key)
    if not isinstance(families, Mapping) or not families:
        raise ValueError(f"the credit ledger carries no judge family for {cycle_key}")
    family_keys = [judge] if judge is not None else list(families)
    rows: Dict[str, Dict[str, int]] = {}
    for family_key in family_keys:
        payload = families.get(family_key)
        if not isinstance(payload, Mapping):
            raise ValueError(
                f"the credit ledger carries no reading for {cycle_key}/{family_key}"
            )
        lenses = payload.get("lenses")
        if not isinstance(lenses, Mapping):
            raise ValueError(
                f"the credit ledger carries no lens table for {cycle_key}/{family_key}"
            )
        for name, row in lenses.items():
            if not isinstance(row, Mapping):
                continue
            merged = rows.setdefault(
                str(name), {"discriminates": 0, "credited_passes": 0, "unread": 0}
            )
            # What the states carry (discriminates, unread) is the same under
            # every family; what the judges credit adds up.
            merged["discriminates"] = max(
                merged["discriminates"], int(row.get("discriminates") or 0)
            )
            merged["unread"] = max(merged["unread"], int(row.get("unread") or 0))
            merged["credited_passes"] += int(row.get("credited_passes") or 0)
    return {
        name: LensRoute(
            lens=name,
            route=_route_of(row),
            discriminates=row["discriminates"],
            credited_passes=row["credited_passes"],
        )
        for name, row in rows.items()
    }


def _identified_units(state: Any) -> Set[str]:
    """The unit ids the state identifies — a signal on any other id names
    nothing the reader could be shown."""
    arguments = _read(state, "identified_arguments") or {}
    if isinstance(arguments, Mapping):
        return {str(key) for key in arguments}
    return set()


def unit_passages(state: Any) -> Dict[str, str]:
    """The words each unit takes from the document, in comparison form (#3544).

    The recorded source_quote, else the unit's own text when the document
    carries it. A unit with neither has no entry: a paraphrase takes no words
    that could be shown to repeat another unit's.
    """
    provenance = _read(state, "argument_provenance") or {}
    arguments = _read(state, "identified_arguments") or {}
    if not isinstance(arguments, Mapping):
        return {}
    document = normalise_for_citation(str(_read(state, "raw_text") or ""))
    passages: Dict[str, str] = {}
    for unit, text in arguments.items():
        entry = provenance.get(unit) if isinstance(provenance, Mapping) else None
        quote = entry.get("source_quote") if isinstance(entry, Mapping) else None
        words = normalise_for_citation(str(quote or text or ""))
        if words and (quote or words in document):
            passages[str(unit)] = words
    return passages


def _bipolar_signals(state: Any, units: Set[str]) -> Dict[str, List[LensSignal]]:
    """The bipolar lens: the passages several other arguments rest on (#4060).

    Read from the recorded ``supports`` edges: a passage that at least two
    distinct others directly support carries them (``ROLE_PORTEUR`` only — a
    further support found elsewhere does not refute it, so it is never called
    fragile for carrying them). A support cycle is a passage kept up by what
    it keeps up: fragile, and carrying nothing.
    """
    found: Dict[str, List[LensSignal]] = {}
    passages = unit_passages(state)
    for entry in _read(state, "bipolar_results") or []:
        if not isinstance(entry, Mapping):
            continue
        supports = entry.get("supports") or []
        if not isinstance(supports, (list, tuple)):
            supports = []
        for point in detect_multi_dependent_supports(supports, passages):
            node = str(point.get("node") or "")
            if not node or node not in units:
                continue
            raw = point.get("dependents")
            raw_dependents = raw if isinstance(raw, (list, tuple)) else []
            dependents = tuple(
                str(dependent)
                for dependent in raw_dependents
                if str(dependent) in units
            )
            if not dependents:
                continue
            found.setdefault(node, []).append(
                LensSignal(
                    lens=LENS_BIPOLAR,
                    roles=(ROLE_PORTEUR,),
                    detail=(
                        accord(
                            len(dependents),
                            "argument s'appuie",
                            "arguments s'appuient",
                        )
                        + " sur ce passage"
                    ),
                    related=dependents,
                    records=tuple(
                        (f"unit:{node}", f"unit:{dependent}", "support")
                        for dependent in dependents
                    ),
                )
            )
        for cycle in entry.get("support_cycles") or []:
            if not isinstance(cycle, (list, tuple)):
                continue
            members = tuple(str(node) for node in cycle if str(node) in units)
            for node in members:
                found.setdefault(node, []).append(
                    LensSignal(
                        lens=LENS_BIPOLAR,
                        roles=(ROLE_FRAGILE,),
                        detail="appui circulaire : ce passage est soutenu par ce qu'il soutient",
                        related=tuple(other for other in members if other != node),
                        records=tuple(
                            sorted(
                                {
                                    (f"unit:{edge[0]}", f"unit:{edge[1]}", "support")
                                    for edge in supports
                                    if isinstance(edge, (list, tuple))
                                    and len(edge) == 2
                                    and edge[0] in members
                                    and edge[1] in members
                                }
                            )
                        ),
                    )
                )
    return found


def _jtms_signals(state: Any, units: Set[str]) -> Dict[str, List[LensSignal]]:
    """Invalid unit beliefs not already targeted by a recorded fallacy.

    ATMS beliefs use a different validity semantics. Counterfactual withdrawals
    do not establish exclusive support and are not convergence signals (#4060).
    """
    found: Dict[str, List[LensSignal]] = {}
    fallacies = _read(state, "identified_fallacies") or {}
    targeted = (
        {
            str(record.get("target_argument_id") or "")
            for record in fallacies.values()
            if isinstance(record, Mapping)
        }
        if isinstance(fallacies, Mapping)
        else set()
    )
    beliefs = _read(state, "jtms_beliefs") or {}
    if isinstance(beliefs, Mapping):
        for belief in beliefs.values():
            if not isinstance(belief, Mapping) or belief.get("valid") is not False:
                continue
            name = belief.get("name")
            if not isinstance(name, str) or name.startswith("ATMS:") or ":" not in name:
                continue
            unit = name.split(":", 1)[0]
            if unit in targeted:
                continue
            if unit not in units:
                continue
            found.setdefault(unit, []).append(
                LensSignal(
                    lens=LENS_JTMS,
                    roles=(ROLE_FRAGILE,),
                    detail="la croyance correspondant à ce passage a été retirée",
                )
            )
    return found


def _undercut_record(
    state: Any, decision: Mapping[str, Any], target: str
) -> Tuple[Tuple[str, str, str], ...]:
    """Resolve an undercut to its source, refusing ambiguous historical joins."""
    atom = decision.get("counter_atom")
    counter_id = decision.get("counter_id")
    if not atom:
        return (
            ((f"counter:{counter_id}", f"unit:{target}", "attack"),)
            if isinstance(counter_id, str)
            and counter_id.strip()
            and not counter_id.startswith("#")
            else ()
        )
    from argumentation_analysis.orchestration.invoke_callables import (
        FALLACY_TARGET_OPENINGS,
        _pl_atom,
    )

    from argumentation_analysis.agents.core.counter_argument.objection_aim import (
        printable_counters,
    )

    counters = printable_counters(_read(state, "counter_arguments") or [])
    matches = [
        c
        for c in counters
        if isinstance(c, Mapping)
        and isinstance(c.get("counter_content"), str)
        and c.get("target_arg_id") == target
        and _pl_atom(c["counter_content"], prefix="wk_ca") == atom
    ]
    if len(matches) != 1:
        return ()
    counter = matches[0]
    original = counter.get("original_argument")
    fallacies = _read(state, "identified_fallacies") or {}
    if not isinstance(fallacies, Mapping):
        fallacies = {}
    source_id = counter.get("source_fallacy_id")
    # A reply to a fallacy opens with "[FALLACY:" on a recorded state, with the
    # passage-and-reading form since #4176. Without an id, only the old form can
    # still be joined by its text; either way it is never an independent attack.
    if source_id or (
        isinstance(original, str)
        and original.startswith(("[FALLACY:",) + FALLACY_TARGET_OPENINGS)
    ):
        if source_id and not isinstance(source_id, str):
            return ()
        if source_id:
            ids = (
                [source_id]
                if source_id in fallacies
                and isinstance(fallacies[source_id], Mapping)
                and fallacies[source_id].get("target_argument_id") == target
                else []
            )
        else:
            ids = [
                key
                for key, value in fallacies.items()
                if isinstance(key, str)
                and key
                and isinstance(value, Mapping)
                and value.get("target_argument_id") == target
                and isinstance(value.get("justification"), str)
                and value["justification"]
                and isinstance(original, str)
                and original
                == f"[FALLACY: {value.get('type', '')}] {value['justification'][:100]}"
            ]
        return (
            ((f"fallacy:{ids[0]}", f"unit:{target}", "detection"),)
            if len(ids) == 1
            else ()
        )
    stored_id = counter.get("id")
    return (
        ((f"counter:{stored_id}", f"unit:{target}", "attack"),)
        if isinstance(stored_id, str) and stored_id.strip()
        else ()
    )


def _aspic_signals(state: Any, units: Set[str]) -> Dict[str, List[LensSignal]]:
    """Unit-anchored undercuts, rebuts and undermines; never unresolved attacks."""
    found: Dict[str, List[LensSignal]] = {}
    for entry in _read(state, "aspic_results") or []:
        if not isinstance(entry, Mapping):
            continue
        for attack in entry.get("attacks") or []:
            if not isinstance(attack, Mapping):
                continue
            if is_report_authored_attack(attack):
                continue
            scope = attack.get("scope")
            target = attack.get("target")
            if scope not in ("rebut", "undermine"):
                continue
            if not isinstance(target, str) or target not in units:
                continue
            premises = attack.get("attacker_premises")
            records = (
                tuple(
                    sorted(
                        {
                            (f"unit:{source}", f"unit:{target}", "attack")
                            for source in premises
                            if isinstance(source, str) and source in units
                        }
                    )
                )
                if isinstance(premises, (list, tuple))
                else ()
            )
            found.setdefault(target, []).append(
                LensSignal(
                    lens=LENS_ASPIC,
                    roles=(ROLE_FRAGILE,),
                    detail="une objection attaque ce passage dans le cadre ASPIC+",
                    records=records,
                )
            )
        for decision in entry.get("aspic_undercut_decisions") or []:
            if not isinstance(decision, Mapping):
                continue
            target = str(decision.get("target_unit") or "")
            if not target or target not in units:
                continue
            records = _undercut_record(state, decision, target)
            found.setdefault(target, []).append(
                LensSignal(
                    lens=LENS_ASPIC,
                    roles=(ROLE_FRAGILE,),
                    detail="une objection formulée par ce rapport attaque l'inférence qui part de ce passage",
                    records=records,
                )
            )
    return found


def _delp_outcome(outcomes: Set[str]) -> str:
    """One word for what the dialectic did to what the passage supports."""
    if len(outcomes) == 1:
        return next(iter(outcomes))
    if DELP_WARRANTED in outcomes:
        return DELP_MIXED
    return DELP_CONTESTED


def _delp_signals(state: Any, units: Set[str]) -> Dict[str, List[LensSignal]]:
    """The DeLP lens: the passages a decided query's rules come from (#3906).

    A decided query settles a literal. ``YES``: the literal is warranted, so
    the lines whose head unifies with it carry it (``porteur``) and the lines
    on its complement are the overturned side (``fragile``). ``NO``: the
    complement is warranted, the roles swap. ``UNDECIDED``: neither camp
    holds, both sides are ``fragile``. ``UNKNOWN`` decides nothing.

    The passages come through the STRICTER join of #3855 (``units_exact``: the
    unit's own provenance quote equals the argument's). A line whose join is
    ambiguous (``partial_join``: a source rejoins several units, or none)
    names no passage and is skipped — the text join would attach it to every
    unit that happens to contain the quote.

    The program line is looked up by its RAW index (:func:`program_lines`),
    blank lines included, the index the sources are aligned on.

    A query that STRICT knowledge decides names no passage, in either camp:
    its literal, or its complement, heads a fact or a strict rule (``<-``).
    Such a literal is warranted by construction, and no defeasible argument
    can even form against it, so the dialectic weighed nothing: « qu'aucune
    objection recensée ne renverse » or « que les objections recensées
    renversent » would say more than was computed. Measured on c24's recorded
    states, free: 5 of 16 decided queries are settled that way, and one of the
    first form's two new convergences rested on a strict fact alone, drawn by
    the translator from the very passage that denies it. Both judge families
    credited that sentence.
    """
    view = derivation_view(state)
    answers = query_results(view)
    if not answers:
        return {}
    lines = program_lines(view)
    strict_heads = strict_program_heads(lines)
    record = read_delp_record(view)
    roles_by_unit: Dict[str, Set[str]] = {}
    outcomes_by_unit: Dict[str, Set[str]] = {}
    records_by_unit: Dict[str, Set[Tuple[str, str, str]]] = {}
    for entry in answers:
        answer = str(entry.get("answer") or "").strip().upper()
        if answer not in _DELP_DECIDED:
            continue
        query = delp_literal(str(entry.get("query") or ""))
        if query is None:
            continue
        if strict_knowledge_decides(str(entry.get("query") or ""), strict_heads):
            continue
        for derivation in record.derivations:
            if derivation.coverage_exact == COVER_PARTIAL_JOIN:
                continue
            if not 0 <= derivation.line < len(lines):
                continue
            head = delp_head(lines[derivation.line].strip())
            if head is None or not delp_unifies(head, query):
                continue
            if answer == "UNDECIDED":
                role, outcome = ROLE_FRAGILE, DELP_UNDECIDED
            elif (head[0] == query[0]) == (answer == "YES"):
                role, outcome = ROLE_PORTEUR, DELP_WARRANTED
            else:
                role, outcome = ROLE_FRAGILE, DELP_DEFEATED
            for unit in derivation.units_exact:
                if unit not in units:
                    continue
                roles_by_unit.setdefault(unit, set()).add(role)
                outcomes_by_unit.setdefault(unit, set()).add(outcome)
                atom = query[1]
                if query[2]:
                    atom += "(" + ",".join(query[2]) + ")"
                records_by_unit.setdefault(unit, set()).add(
                    (f"delp:{atom}", f"unit:{unit}", "verdict")
                )
    found: Dict[str, List[LensSignal]] = {}
    for unit, roles in roles_by_unit.items():
        outcome = _delp_outcome(outcomes_by_unit[unit])
        found[unit] = [
            LensSignal(
                lens=LENS_DELP,
                roles=tuple(
                    role for role in (ROLE_PORTEUR, ROLE_FRAGILE) if role in roles
                ),
                detail=f"une règle tirée de ce passage soutient une conclusion ({outcome})",
                kind=outcome,
                records=tuple(sorted(records_by_unit[unit])),
            )
        ]
    return found


def _dung_signals(state: Any, units: Set[str]) -> Dict[str, List[LensSignal]]:
    """The Dung lens: the passages the grounded extension settles against."""
    found: Dict[str, List[LensSignal]] = {}
    records_by_target: Dict[str, Set[Tuple[str, str, str]]] = {}
    frameworks = _read(state, "dung_frameworks") or {}
    if isinstance(frameworks, Mapping):
        for fw in frameworks.values():
            if not is_native_dung_framework(fw):
                continue
            labels = grounded_labelling(fw)
            if labels is None or decode_accepted_members(fw.get("extensions")) is None:
                continue
            for source, target in fw["attacks"]:
                if (
                    source in units
                    and target in units
                    and labels.get(source) == "in"
                    and labels.get(target) == "out"
                ):
                    records_by_target.setdefault(target, set()).add(
                        (f"unit:{source}", f"unit:{target}", "attack")
                    )
    for argument, _label in decode_native_dung(state).rejected_by_arg.items():
        unit = str(argument)
        if unit not in units:
            continue
        found.setdefault(unit, []).append(
            LensSignal(
                lens=LENS_DUNG,
                roles=(ROLE_FRAGILE,),
                detail="l'extension Dung retenue écarte ce passage",
                records=tuple(sorted(records_by_target.get(unit, set()))),
            )
        )
    return found


def _fallacy_signals(state: Any, units: Set[str]) -> Dict[str, List[LensSignal]]:
    """The fallacy lens: the passages a sophisme targets.

    Only the speaker's own sophismes count: a figure the text reports or
    denounces is not a crack in the text's own reasoning.
    """
    found: Dict[str, List[LensSignal]] = {}
    fallacies = _read(state, "identified_fallacies") or {}
    if not isinstance(fallacies, Mapping):
        return found
    for record_id, record in fallacies.items():
        if not isinstance(record, Mapping):
            continue
        if not is_speaker_move(record):
            continue
        target = str(record.get("target_argument_id") or "")
        if not target or target not in units:
            continue
        kind = str(record.get("type") or "").strip()
        found.setdefault(target, []).append(
            LensSignal(
                lens=LENS_FALLACY,
                roles=(ROLE_FRAGILE,),
                detail=(
                    "un sophisme y est enregistré" + (f" ({kind})" if kind else "")
                ),
                kind=kind,
                records=(
                    ((f"fallacy:{record_id}", f"unit:{target}", "detection"),)
                    if record_id is not None and str(record_id).strip()
                    else ()
                ),
            )
        )
    return found


def _merge(*readers: Dict[str, List[LensSignal]]) -> Dict[str, List[LensSignal]]:
    """Merge the readers' signals, one list per unit."""
    merged: Dict[str, List[LensSignal]] = {}
    for reader in readers:
        for unit, signals in reader.items():
            merged.setdefault(unit, []).extend(signals)
    return merged


def lens_signals(state: Any) -> Dict[str, List[LensSignal]]:
    """Every lens signal the state carries, by unit id.

    The readers are the ones the acts already use: the bipolar framework's
    multi-dependent supports and support cycles (#4060), the JTMS reader (its
    counterfactual withdrawals reader is gone, #4060), the ASPIC+ undercut
    decisions, the DeLP derivation joined to the units (#3855, #3906), the
    native Dung decoder, and the speaker's own sophismes.
    """
    view = _state_view(state)
    units = _identified_units(view)
    if not units:
        return {}
    return _merge(
        _bipolar_signals(view, units),
        _jtms_signals(view, units),
        _aspic_signals(view, units),
        _delp_signals(state, units),
        _dung_signals(view, units),
        _fallacy_signals(view, units),
    )


def lens_record_table(
    signals: Mapping[str, List[LensSignal]],
) -> Tuple[Dict[Tuple[str, str, str], Set[str]], Dict[str, int]]:
    """Index emitted observations by record and count signals without records.

    This is not a census of candidates filtered before signal emission.
    """
    readers: Dict[Tuple[str, str, str], Set[str]] = {}
    unidentified: Dict[str, int] = {}
    for unit_signals in signals.values():
        for signal in unit_signals:
            if not signal.records:
                unidentified[signal.lens] = unidentified.get(signal.lens, 0) + 1
            for record in signal.records:
                readers.setdefault(record, set()).add(signal.lens)
    return readers, unidentified


def _figure(load_bearing: bool, fragile: bool) -> str:
    """What the passage IS — never what the analysis established."""
    if load_bearing and fragile:
        return FIGURE_KEYSTONE
    if load_bearing:
        return FIGURE_SUPPORT
    return FIGURE_CRACKED


def _independent_signals(signals: Sequence[LensSignal]) -> List[LensSignal]:
    """Assign at most one distinct recorded observation to each named lens."""
    by_lens: Dict[str, List[LensSignal]] = {}
    for signal in signals:
        if signal.records:
            by_lens.setdefault(signal.lens, []).append(signal)
    table, _ = lens_record_table({"unit": list(signals)})
    record_owner: Dict[Tuple[str, str, str], str] = {}

    def assign(lens: str, visited: Set[Tuple[str, str, str]]) -> bool:
        for record, readers in table.items():
            if (
                lens not in readers
                or record in visited
                or (record[2] == "detection" and lens != LENS_FALLACY)
            ):
                continue
            visited.add(record)
            owner = record_owner.get(record)
            if owner is None or assign(owner, visited):
                record_owner[record] = lens
                return True
        return False

    for lens in by_lens:
        assign(lens, set())
    assigned = {lens: record for record, lens in record_owner.items()}
    return [
        next(signal for signal in by_lens[lens] if assigned[lens] in signal.records)
        for lens in by_lens
        if lens in assigned
    ]


def resolve_convergences(
    state: Any,
    routes: Mapping[str, LensRoute],
    minimum: int = MIN_NAMED_LENSES,
    signals: Optional[Mapping[str, List[LensSignal]]] = None,
) -> List[NamedConvergence]:
    """The passages several lenses discriminate on, told once each.

    A lens enters a convergence only when the ledger says it discriminates:
    a lens that never told two arguments apart cannot be part of a
    convergence on one, even when the judge credits its own sentence (its
    route is then ``own_form``, not ``coverage``).

    ``signals`` is for a caller that has already assembled the signal set —
    the free replay of #3903 rebuilds some lens outputs and holds the others
    to a replayed frame, which the record does not know about. Left out, the
    signals are read off ``state``, as every act does.
    """
    found_signals = lens_signals(state) if signals is None else signals
    found: List[NamedConvergence] = []
    for unit in sorted(found_signals):
        eligible: List[LensSignal] = []
        for lens in LENS_ORDER:
            route = routes.get(lens)
            if route is None or route.route == ROUTE_COVERAGE:
                continue
            if not route.discriminates:
                continue
            eligible.extend(
                signal for signal in found_signals[unit] if signal.lens == lens
            )
        kept = _independent_signals(eligible)
        if len(kept) < minimum:
            continue
        roles = {role for signal in kept for role in signal.roles}
        load_bearing = ROLE_PORTEUR in roles
        fragile = ROLE_FRAGILE in roles
        found.append(
            NamedConvergence(
                unit_id=unit,
                signals=tuple(kept),
                load_bearing=load_bearing,
                fragile=fragile,
                figure=_figure(load_bearing, fragile),
            )
        )
    found.sort(key=lambda item: (-len(item.lenses), item.unit_id))
    return found


def split_coverage_findings(
    findings: Sequence[Any],
    routes: Mapping[str, LensRoute],
) -> Tuple[List[Any], List[Any]]:
    """Split the formal findings into findings and coverage.

    A lens on the ledger's ``coverage`` route — it never discriminates and no
    judge family credits it — and a finding that reports no inconsistency is
    not a finding: the act does not
    spend the reader's attention on « consistent, nothing further ». It goes
    to the coverage statement, which says what the lens examined.

    A finding that reports an inconsistency stays a finding whatever the
    ledger says, and so does one that reports an absence: «Modal
    indisponible» is not a coverage.

    Returns the findings that stay and the ones moved to the coverage
    statement — the finding objects themselves, so the coverage line carries
    what the lens examined (the derivation, or its honest absence) and not a
    bare verdict.
    """
    kept: List[Any] = []
    coverage: List[Any] = []
    for finding in findings:
        kind = str(getattr(finding, "kind", "") or "")
        lens = FORMAL_KIND_TO_LENS.get(kind)
        route = routes.get(lens) if lens else None
        verdict = str(getattr(finding, "verdict", "") or "")
        # #4207 — the PL consistent finding now says « jeu(x) de phrases
        # consistant(s) » (never « inférence »), the FOL twin keeps
        # « théories FOL consistantes »: one stem covers both spellings, and
        # « inconsistant… » still contains it — the negation keeps refuted
        # findings out of the coverage branch.
        consistent_only = "consistant" in verdict and "inconsistant" not in verdict
        if route is not None and route.route == ROUTE_COVERAGE and consistent_only:
            coverage.append(finding)
            continue
        kept.append(finding)
    return kept, coverage


# --- the sentence the code writes --------------------------------------------

#: The quoted stretch of the passage is bounded by the shared boundary cut
#: (:func:`truncate_at_boundary`): a first sentence that fits is kept whole.
ANCHOR_CAP = 140

#: Below this a stretch is a keyword, not a passage — nothing designates it.
ANCHOR_MIN_WORDS = 6
ANCHOR_MIN_CHARS = 24

#: The closing paragraph — where a convergence goes when no beat of the act
#: designates its passage. A paragraph an earlier application wrote is
#: recognised by this heading and by the sentences it holds: a heading of the
#: writer's own is never cut.
CONVERGENCE_HEADING = "### Lectures convergentes"

#: The classes the motif counts a convergence under when nothing, or not the
#: beat, was written.
NO_ANCHOR = "sans ancre exacte dans le document"
REFUSED_READING_LICENSE = "permis de lecture"
REFUSED_ACT = "garde de l'acte"

_QUOTE_HEAD = '[quote: "'
_GUILLEMETS_RE = re.compile(r"[«»]")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?…])\s+")
#: A sentence's end — a cut that lands there keeps a whole sentence, and the
#: marker that says a quote continues would say the opposite.
_TERMINAL_RE = re.compile(r"[.!?…][\"'»”’)\]]*$")
_PARAGRAPH_BREAK_RE = re.compile(r"(\n\s*\n)")


def _continues_a_word(char: str) -> bool:
    """A letter, or what joins the next one to the word before it: an
    apostrophe (man's), a hyphen (twelve-year)."""
    return bool(char) and (char.isalnum() or char in "'’‘ʼ´-")


def _located_on_word_edges(
    document: str, anchor: str, *, whole_words: bool = True
) -> Optional[Tuple[int, int]]:
    """Where the document carries ``anchor`` — ``(start, end)`` — or nothing.

    The citation rule's own fragments, in the rule's own fold (#3389, #3517):
    what decides whether a quote « occurs » decides whether a stretch may
    pass for the document's words, so a paraphrase never designates a
    passage. On top of the rule, both ends must sit on the edges of words:
    the extractor bounds its quote at one hundred characters and can stop
    inside one (« … against the adm »), and half a word designates nothing.
    Of several occurrences the first on word edges is kept.
    """
    fragments = citation_fragments(anchor)
    if not fragments or not document:
        return None
    haystack, offsets = folded_with_offsets(document)
    if not haystack:
        return None
    head = fragments[0]
    tried = 0
    while True:
        first = haystack.find(head, tried)
        if first < 0:
            return None
        cursor = first + len(head)
        for fragment in fragments[1:]:
            found = haystack.find(fragment, cursor)
            if found < 0:
                cursor = -1
                break
            cursor = found + len(fragment)
        if cursor >= 0:
            start, end = offsets[first], offsets[cursor - 1] + 1
            before = document[start - 1] if start else ""
            after = document[end] if end < len(document) else ""
            if not whole_words or not (
                _continues_a_word(before) or _continues_a_word(after)
            ):
                return start, end
        tried = first + 1


def _segments(source: str) -> List[str]:
    """The guillemet-free stretches of ``source`` that are long enough to be
    a passage, whitespace flattened."""
    found: List[str] = []
    for segment in _GUILLEMETS_RE.split(source):
        flat = " ".join(segment.split())
        if len(flat.split()) >= ANCHOR_MIN_WORDS:
            found.append(flat)
    return found


def _anchor_candidates(unit_text: str) -> List[str]:
    """The stretches of a unit's text that may be the document's own words.

    A unit is written ``{statement} [quote: "{quote}"]`` — the extractor's
    statement, then a quote of the source. Either may be the document's
    words: the statement when the producer copied the passage (measured on
    the c23b states: 716 of 1 331 units), the quote when it paraphrased
    (578). The statement comes first, then the quote, then the statement's
    own sentences — a paraphrase headed by one sentence and quoting in the
    next. A segment is cut at every guillemet, so the sentence's « … » never
    opens a second level.
    """
    text = str(unit_text or "")
    # A split at the LAST quote head, not a head window: both halves are read
    # (the statement and the quote are each candidate stretches), so nothing
    # is dropped here — which is also why the #2850 census must not read it as
    # a coverage site. ``rpartition`` says the operation; ``text[:at]`` made
    # the AST look like a truncation.
    statement, sep, quote = text.rpartition(_QUOTE_HEAD)
    if not sep:
        statement, quote = text, ""
    elif quote.endswith('"]'):
        quote = quote[:-2]
    whole = _segments(statement)
    sentences = [
        flat
        for sentence in _SENTENCE_SPLIT_RE.split(statement)
        for flat in _segments(sentence)
    ]
    return whole + _segments(quote) + [flat for flat in sentences if flat not in whole]


def _drop_last_word(text: str) -> str:
    # A one-word trim at a word edge, not a head window (same census reason as
    # ``_anchor_candidates``): the whole stretch is kept except its last word.
    head, sep, _tail = text.rpartition(" ")
    return head.rstrip() if sep else ""


def _goes_on(document: str, end: int) -> bool:
    """Whether the document runs on after ``end`` with no punctuation: the
    quote stops inside a clause, and the reader must be told (#4115 — the
    extractor's own bound ended one on half a proper name, unmarked)."""
    return re.match(r"\s+\w", document[end : end + 8]) is not None


def in_guillemets(anchor: str) -> str:
    """The quote inside our sentence, without its own full stop: « … . ». »
    closes twice. A question, an exclamation or an ellipsis stays."""
    closed = anchor.endswith(".") and not anchor.endswith("..")
    return f"« {anchor[:-1] if closed else anchor} »"


def verbatim_anchor(
    unit_text: str,
    document: str,
    admit: Optional[Callable[[str], bool]] = None,
    cap: int = ANCHOR_CAP,
) -> str:
    """The passage's own words as the document carries them — or ``""``.

    The longest stretch that is exact under the citation rule, both ends on
    word edges, inside ``cap``: a first sentence that fits is kept
    whole, a longer one is cut at a word and carries the marker that says so,
    as does a stretch that stops inside a clause of the document.
    A word that fails is dropped and the stretch tried again, so the
    extractor's mid-word bound costs one word and not the passage.
    ``admit`` receives the anchor as it will be printed and may refuse it —
    the reading guards do; a refused word is dropped like a misplaced one.

    Nothing verifies: ``""``. The passage is then not designated, and no
    sentence is written about it — the motif counts it.
    """
    for candidate in _anchor_candidates(unit_text):
        text = candidate
        while len(text.split()) >= ANCHOR_MIN_WORDS:
            cut = truncate_at_boundary(text, cap, marker="")
            located = _located_on_word_edges(document, cut)
            anchor = cut
            if not _TERMINAL_RE.search(cut) and (
                cut != text or (located is not None and _goes_on(document, located[1]))
            ):
                anchor = cut + CUT_MARKER
            if (
                len(cut) >= ANCHOR_MIN_CHARS
                and located is not None
                and (admit is None or admit(anchor))
            ):
                return anchor
            text = _drop_last_word(cut)
    return ""


def _related_others(
    convergence: NamedConvergence, signal: LensSignal
) -> Tuple[str, ...]:
    """The units a signal ties to the passage, the passage left out — a unit
    can cite itself (#3875), and it is not « another argument »."""
    return tuple(unit for unit in signal.related if unit != convergence.unit_id)


#: What the DeLP lens saw, by what the dialectic did to the conclusion the
#: passage's rule supports. « recensées »: the objections are the program's,
#: not every objection one could raise — never stronger than what was computed.
_DELP_READINGS: Dict[str, str] = {
    DELP_WARRANTED: (
        "trouve une règle à l'appui d'une conclusion "
        "qu'aucune objection recensée ne renverse"
    ),
    DELP_DEFEATED: (
        "trouve une règle à l'appui d'une conclusion "
        "que les objections recensées renversent"
    ),
    DELP_UNDECIDED: (
        "trouve une règle à l'appui d'une conclusion "
        "que les objections recensées laissent indécise"
    ),
    DELP_MIXED: (
        "trouve des règles dans les deux camps : l'une appuie une "
        "conclusion qui tient, l'autre une conclusion qui ne tient pas"
    ),
    DELP_CONTESTED: (
        "trouve des règles à l'appui de conclusions que les "
        "objections recensées renversent ou laissent indécises"
    ),
}


def _reading(
    convergence: NamedConvergence, signal: LensSignal, *, name_kind: bool
) -> str:
    """What one lens saw on the passage — what follows its name in the sentence.

    One proposition in the reader's words: no id, no score, no « (s) »
    (#2046), and each carries a narrative verb, so the line never reads as a
    framework name dropped without a story (the readability gate's bare
    reference). The Dung proposition is the shared meaning of a rejection
    (``dung_reader.REJECTED_MEANS``): a loss of footing in the graph, and
    nothing more.
    """
    others = _related_others(convergence, signal)
    if signal.lens == LENS_BIPOLAR:
        if ROLE_PORTEUR not in signal.roles:
            return "voit un appui circulaire, ce passage étant soutenu par ce qu'il soutient"
        if len(others) == 1:
            return "voit un passage sur lequel s'appuie un autre argument"
        if others:
            return (
                f"voit un passage sur lequel s'appuient {len(others)} autres arguments"
            )
        return "voit un passage sur lequel d'autres arguments s'appuient"
    if signal.lens == LENS_JTMS:
        return "voit une croyance retirée sur ce passage"
    if signal.lens == LENS_ASPIC:
        return (
            "isole une objection qui attaque l'enchaînement du raisonnement "
            "à partir de ce passage"
        )
    if signal.lens == LENS_DELP:
        return _DELP_READINGS.get(signal.kind, _DELP_READINGS[DELP_CONTESTED])
    if signal.lens == LENS_DUNG:
        return "révèle un argument qui perd son assise dans le graphe, rien de plus"
    kind = generic_fallacy_name(signal.kind) if signal.kind else ""
    if kind and name_kind:
        return f"révèle un sophisme du locuteur — {kind}"
    return "révèle un sophisme du locuteur"


def render_convergence_sentence(
    convergence: NamedConvergence, anchor: str, *, name_kind: bool = True
) -> str:
    """The sentence — one per passage, deterministic, written by the code.

    It names each lens (``LENS_NAMES_FR`` — the stems the credit tracer
    reads), says what each saw there, and names the figure. The passage is
    designated by its words only (#3296): no id, no letter. It says
    « convergent », never « indépendantes » — the lenses read one state, and
    their independence is not what was measured — and « dessinent », never
    « établit ».
    """
    figure, gloss = _FIGURE_PHRASES.get(convergence.figure, (convergence.figure, ""))
    count = len(convergence.lenses)
    readings = " ; ".join(
        LENS_WITH_ARTICLE_FR.get(
            signal.lens, LENS_NAMES_FR.get(signal.lens, signal.lens)
        )
        + " y "
        + _reading(convergence, signal, name_kind=name_kind)
        for signal in convergence.signals
    )
    return (
        f"{_COUNT_WORDS.get(count, str(count))} lectures convergent sur le "
        f"passage qui dit « {anchor} » : {readings} ; "
        f"prises ensemble, elles en dessinent {figure}"
        + (f" — {gloss}" if gloss else "")
        + "."
    )


def reads_clean(text: str) -> bool:
    """Neither reading guard says anything about ``text`` on its own."""
    return not (
        ReadabilityGate().check_body(text).reasons
        or check_reader_vocabulary(text).reasons
    )


def _sentence_and_anchor(
    convergence: NamedConvergence, unit_text: str, document: str
) -> Tuple[str, str]:
    """``(sentence, anchor)`` for one passage — both empty when no stretch of
    the passage is the document's words and reads clean.

    The fallacy's own name is printed only when it costs nothing: when the
    sentence is refused with it, it is built again without.
    """
    for name_kind in (True, False):
        anchor = verbatim_anchor(
            unit_text,
            document,
            admit=lambda printed: reads_clean(
                render_convergence_sentence(convergence, printed, name_kind=name_kind)
            ),
        )
        if anchor:
            sentence = render_convergence_sentence(
                convergence, anchor, name_kind=name_kind
            )
            return sentence, anchor
        if not any(signal.kind for signal in convergence.signals):
            break
    return "", ""


def _without_closing(narrative: str, sentences: Sequence[str]) -> str:
    """The act without the closing paragraph an earlier application wrote."""
    head = CONVERGENCE_HEADING + "\n\n"
    at = narrative.find(head)
    if at < 0 or (at and narrative[at - 1] != "\n"):
        return narrative
    if not any(sentence in narrative[at:] for sentence in sentences):
        return narrative
    return narrative[:at].rstrip("\n")


def _closing(text: str, sentences: Sequence[str]) -> str:
    head = text.rstrip("\n")
    return f"{head}\n\n{CONVERGENCE_HEADING}\n\n" + " ".join(sentences)


def _in_the_beat(text: str, sentence: str, anchor: str) -> Optional[str]:
    """The act with ``sentence`` closing the beat that designates the passage
    — or ``None`` when no beat does.

    A beat designates the passage when it repeats four consecutive words of
    it: the render contract's own window, on the anchor the citation rule
    verified. Anything looser would tie a convergence to a paragraph that
    speaks of another passage.
    """
    words = anchor[: -len(CUT_MARKER)] if anchor.endswith(CUT_MARKER) else anchor
    runs = set(_runs(words))
    pieces = _PARAGRAPH_BREAK_RE.split(text)
    for index in range(0, len(pieces), 2):
        paragraph = pieces[index]
        stripped = paragraph.strip()
        if not stripped or stripped.startswith(("#", "(")):
            continue
        if not runs.intersection(_runs(stripped)):
            continue
        kept = paragraph.rstrip()
        pieces[index] = kept + " " + sentence + paragraph[len(kept) :]
        return "".join(pieces)
    return None


def _raises_a_license_flag(sentence: str, state: Any) -> bool:
    """The reading-license check on the sentence alone. It reads sentence by
    sentence, so a flag the sentence raises here is a flag it would raise in
    the act."""
    from argumentation_analysis.agents.core.synthesis.reading_license import (
        check_reading_license,
    )

    return bool(check_reading_license(sentence, state)["flags"])


def convergence_motif(
    in_beat: int,
    closing: int,
    unanchored: int,
    refused: Mapping[str, int],
) -> str:
    """What the producer did, for the ``degraded`` map — empty when there was
    nothing to write and nothing was left out.

    Counts and class names only: never a passage, never a sentence (#3249) —
    the sentences ride the act.
    """
    parts: List[str] = []
    written = in_beat + closing
    if written:
        where: List[str] = []
        if in_beat:
            where.append(
                "dans le battement de son passage"
                if in_beat == 1
                else "dans le battement de leur passage"
            )
        if closing:
            where.append("dans le paragraphe de clôture")
        parts.append(
            accord(
                written,
                "phrase de convergence écrite par le code après le rédacteur",
                "phrases de convergence écrites par le code après le rédacteur",
            )
            + " ("
            + ", ".join(where)
            + ")"
        )
    if unanchored:
        parts.append(
            accord(
                unanchored,
                "passage convergent sans ancre exacte dans le document, aucune phrase",
                "passages convergents sans ancre exacte dans le document, aucune phrase",
            )
        )
    for name in sorted(refused):
        parts.append(
            accord(refused[name], "phrase refusée", "phrases refusées") + f" ({name})"
        )
    return "Acte II : " + " ; ".join(parts) + " (#3884)" if parts else ""


def apply_convergence_sentences(
    narrative: str, evidence: Any, state: Any
) -> Tuple[str, str]:
    """Write the convergences into the woven act — ``(narrative, motif)``.

    Called once the render contract is applied, on the prose the reader
    receives; the writer is not asked anything (the paired increment measured
    the block at zero effect on 3/3 draws). The section says what the state
    holds; the prose is neither rewritten nor judged, so a statement the
    writer distorted stays visible beside the measured one — the #3858 rule.

    Where a sentence goes, and when it does not:

    * in the beat that designates its passage, when the act has one, else in
      one closing paragraph after the count line (the #3858 precedent);
    * only when the reading guards let it: clean on its own, and the act with
      it reads exactly as without (band and reasons, readability gate and
      reader vocabulary) — a sentence that moves either is counted in the
      motif under its class and not written;
    * twice is once: a sentence already in the act is left where it is.

    Deterministic, no LLM.
    """
    convergences = list(getattr(evidence, "lens_convergences", None) or [])
    if not convergences:
        return narrative, ""
    units = _read(state, "identified_arguments")
    document = str(_read(state, "raw_text") or "")
    if not isinstance(units, Mapping) or not document:
        return narrative, ""
    sourced_attacks = sourced_rejection_attacks(_state_view(state))
    built = []
    for convergence in convergences:
        sentence, anchor = _sentence_and_anchor(
            convergence, str(units.get(convergence.unit_id, "")), document
        )
        if any(signal.lens == LENS_DUNG for signal in convergence.signals):
            attack = sourced_attacks.get(convergence.unit_id)
            if not attack:
                sentence = ""
            elif sentence:
                quote = truncate_at_boundary(attack[1], 120)
                target_quote = truncate_at_boundary(attack[3], 120)
                unsourced = "révèle un argument qui perd son assise dans le graphe, rien de plus"
                sentence = (
                    sentence.replace(
                        unsourced,
                        "montre que l'analyse met ces deux passages en opposition : "
                        f"« {target_quote} » et « {quote} »",
                    )
                    if unsourced in sentence
                    else ""
                )
        built.append((sentence, anchor))
    base = _without_closing(
        narrative, [sentence for sentence, _anchor in built if sentence]
    )
    gate = ReadabilityGate()
    verdict = gate.check_body(base)
    vocabulary = check_reader_vocabulary(base)

    def reads_the_same(text: str) -> bool:
        return (
            gate.check_body(text) == verdict
            and check_reader_vocabulary(text) == vocabulary
        )

    current = base
    in_beat = 0
    closing: List[str] = []
    unanchored = 0
    refused: Dict[str, int] = {}
    for convergence, (sentence, anchor) in zip(convergences, built):
        if not sentence:
            unanchored += 1
            continue
        if sentence in base:
            in_beat += 1  # an earlier application placed it: it stays
            continue
        if _raises_a_license_flag(sentence, state):
            refused[REFUSED_READING_LICENSE] = (
                refused.get(REFUSED_READING_LICENSE, 0) + 1
            )
            continue
        placed = _in_the_beat(current, sentence, anchor)
        if placed is not None and reads_the_same(placed):
            current = placed
            in_beat += 1
            continue
        if reads_the_same(_closing(current, closing + [sentence])):
            closing.append(sentence)
            continue
        refused[REFUSED_ACT] = refused.get(REFUSED_ACT, 0) + 1
    if closing:
        current = _closing(current, closing)
    return current, convergence_motif(in_beat, len(closing), unanchored, refused)
