# -*- coding: utf-8 -*-
"""The named convergence of the discriminating lenses on one argument (#3884).

Track A (#3885) measures, per lens, what the judge credited on the panel: a
lens that discriminates — that tells two arguments apart — but whose own
sentence the judge never credited has no form the reader sees. This resolver
reads that ledger and gathers, for one argument, the lenses that discriminate
on the same passage; the act's evidence block carries the result as ONE
sentence that names each lens.

The rules the issue sets, and where each one is held:

* a lens whose discriminating finding the judge never credited travels in this
  convergence sentence — it has no other carrier (``ROUTE_CONVERGENCE``);
* a lens that never discriminates, and that no judge family credits, is not
  presented as a finding: it stays in the coverage statement
  (``ROUTE_COVERAGE``); a lens a judge credits keeps its own form even when
  it discriminates nothing — the credit decides, not the hope (``ROUTE_OWN_FORM``);
* the sentence says what it is — a passage other arguments lean on, and that is
  itself cracked — never « l'analyse établit » (the figure is the wording).

The threshold is three lenses on one passage. Two instruments agreeing is a
coincidence of readings; three named methods on one point is what the grid's
S3 credits.

The DeLP lens is read but never counted: its answers name no unit, so no DeLP
answer can be attached to a passage (measured on c23b's ten states). It is
named here so the gap is a decision and not a silence.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from argumentation_analysis.core.fallacy_attribution import is_speaker_move
from .native_dung import decode_native_dung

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

#: The lenses this resolver reads, and the name the prose gives them.
LENS_BIPOLAR = "bipolar"
LENS_JTMS = "jtms"
LENS_ASPIC = "aspic"
LENS_DUNG = "dung"
LENS_FALLACY = "fallacy"

LENS_NAMES_FR: Dict[str, str] = {
    LENS_BIPOLAR: "argumentation bipolaire",
    LENS_JTMS: "maintenance des croyances (JTMS)",
    LENS_ASPIC: "argumentation défaisable (ASPIC+)",
    LENS_DUNG: "argumentation abstraite (Dung)",
    LENS_FALLACY: "détection de sophismes",
}

#: The order the lines take, so the block never depends on a dict's order.
LENS_ORDER: Tuple[str, ...] = (
    LENS_BIPOLAR,
    LENS_JTMS,
    LENS_ASPIC,
    LENS_DUNG,
    LENS_FALLACY,
)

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
    """One lens, one passage, and what it saw there."""

    lens: str
    roles: Tuple[str, ...]
    detail: str
    related: Tuple[str, ...] = ()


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


def _bipolar_signals(state: Any, units: Set[str]) -> Dict[str, List[LensSignal]]:
    """The bipolar lens: the passages other arguments lean on.

    An articulation point is a passage whose removal detaches its dependents:
    it carries them, and it is itself fragile. A support cycle is a passage
    kept up by what it keeps up: fragile, and carrying nothing.
    """
    found: Dict[str, List[LensSignal]] = {}
    for entry in _read(state, "bipolar_results") or []:
        if not isinstance(entry, Mapping):
            continue
        for point in entry.get("articulation_points") or []:
            if not isinstance(point, Mapping):
                continue
            node = str(point.get("node") or "")
            if not node or node not in units:
                continue
            dependents = tuple(
                str(dependent)
                for dependent in (point.get("dependents") or [])
                if str(dependent) in units
            )
            roles = (ROLE_PORTEUR, ROLE_FRAGILE) if dependents else (ROLE_PORTEUR,)
            found.setdefault(node, []).append(
                LensSignal(
                    lens=LENS_BIPOLAR,
                    roles=roles,
                    detail=(
                        "point d'articulation : "
                        + (
                            f"{len(dependents)} argument(s) s'appuient sur ce "
                            "passage ; ils en dépendent"
                            if dependents
                            else "aucun argument ne s'y appuie"
                        )
                    ),
                    related=dependents,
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
                    )
                )
    return found


def _jtms_signals(state: Any, units: Set[str]) -> Dict[str, List[LensSignal]]:
    """The JTMS lens: the premises other arguments' justifications rest on."""
    found: Dict[str, List[LensSignal]] = {}
    for entry in _read(state, "jtms_counterfactual_withdrawals") or []:
        if not isinstance(entry, Mapping):
            continue
        premise = str(entry.get("premise_unit_id") or "")
        if not premise or premise not in units:
            continue
        falls = tuple(
            str(fall.get("unit_id") or "")
            for fall in (entry.get("falls") or [])
            if isinstance(fall, Mapping) and str(fall.get("unit_id") or "") in units
        )
        found.setdefault(premise, []).append(
            LensSignal(
                lens=LENS_JTMS,
                roles=(ROLE_PORTEUR,),
                detail=(
                    "prémisse : en la retirant, "
                    + (
                        f"{len(falls)} argument(s) perd(ent) sa (leur) justification"
                        if falls
                        else "un argument perd sa justification"
                    )
                ),
                related=falls,
            )
        )
    return found


def _aspic_signals(state: Any, units: Set[str]) -> Dict[str, List[LensSignal]]:
    """The ASPIC+ lens: the passages whose inference an objection attacks."""
    found: Dict[str, List[LensSignal]] = {}
    for entry in _read(state, "aspic_results") or []:
        if not isinstance(entry, Mapping):
            continue
        for decision in entry.get("aspic_undercut_decisions") or []:
            if not isinstance(decision, Mapping):
                continue
            target = str(decision.get("target_unit") or "")
            if not target or target not in units:
                continue
            found.setdefault(target, []).append(
                LensSignal(
                    lens=LENS_ASPIC,
                    roles=(ROLE_FRAGILE,),
                    detail="une objection attaque l'inférence qui part de ce passage",
                )
            )
    return found


def _dung_signals(state: Any, units: Set[str]) -> Dict[str, List[LensSignal]]:
    """The Dung lens: the passages the grounded extension settles against."""
    found: Dict[str, List[LensSignal]] = {}
    for argument, _label in decode_native_dung(state).rejected_by_arg.items():
        unit = str(argument)
        if unit not in units:
            continue
        found.setdefault(unit, []).append(
            LensSignal(
                lens=LENS_DUNG,
                roles=(ROLE_FRAGILE,),
                detail="l'extension Dung retenue écarte ce passage",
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
    for record in fallacies.values():
        if not isinstance(record, Mapping):
            continue
        target = str(record.get("target_argument_id") or "")
        if not target or target not in units:
            continue
        if not is_speaker_move(record):
            continue
        kind = str(record.get("type") or "").strip()
        found.setdefault(target, []).append(
            LensSignal(
                lens=LENS_FALLACY,
                roles=(ROLE_FRAGILE,),
                detail=(
                    "un sophisme y est enregistré" + (f" ({kind})" if kind else "")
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
    articulation points and support cycles, the JTMS counterfactual
    withdrawals, the ASPIC+ undercut decisions, the native Dung decoder, and
    the speaker's own sophismes.
    """
    view = _state_view(state)
    units = _identified_units(view)
    if not units:
        return {}
    return _merge(
        _bipolar_signals(view, units),
        _jtms_signals(view, units),
        _aspic_signals(view, units),
        _dung_signals(view, units),
        _fallacy_signals(view, units),
    )


def _figure(load_bearing: bool, fragile: bool) -> str:
    """What the passage IS — never what the analysis established."""
    if load_bearing and fragile:
        return FIGURE_KEYSTONE
    if load_bearing:
        return FIGURE_SUPPORT
    return FIGURE_CRACKED


def resolve_convergences(
    state: Any,
    routes: Mapping[str, LensRoute],
    minimum: int = MIN_NAMED_LENSES,
) -> List[NamedConvergence]:
    """The passages several lenses discriminate on, told once each.

    A lens enters a convergence only when the ledger says it discriminates:
    a lens that never told two arguments apart cannot be part of a
    convergence on one, even when the judge credits its own sentence (its
    route is then ``own_form``, not ``coverage``).
    """
    signals = lens_signals(state)
    found: List[NamedConvergence] = []
    for unit in sorted(signals):
        kept: List[LensSignal] = []
        seen: Set[str] = set()
        for lens in LENS_ORDER:
            route = routes.get(lens)
            if route is None or route.route == ROUTE_COVERAGE:
                continue
            if not route.discriminates:
                continue
            for signal in signals[unit]:
                if signal.lens != lens or lens in seen:
                    continue
                kept.append(signal)
                seen.add(lens)
        if len(seen) < minimum:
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
        consistent_only = "consistante" in verdict and "inconsistante" not in verdict
        if route is not None and route.route == ROUTE_COVERAGE and consistent_only:
            coverage.append(finding)
            continue
        kept.append(finding)
    return kept, coverage


def render_convergence_block(
    convergences: Sequence[NamedConvergence],
    routes: Mapping[str, LensRoute],
) -> str:
    """The block the act's prompt carries.

    Each passage is one line of convergence and one line per lens. A lens
    whose own form the judge never credited says so: its finding must be told
    HERE, in this sentence, once.
    """
    if not convergences:
        return ""
    lines: List[str] = []
    for convergence in convergences:
        count = len(convergence.lenses)
        lines.append(
            f"  - {convergence.unit_id} : {count} lectures convergent sur ce "
            f"passage — {convergence.figure} :"
        )
        for signal in convergence.signals:
            route = routes.get(signal.lens)
            without_form = route is not None and route.route == ROUTE_CONVERGENCE
            marker = (
                " — cette lecture n'a pas d'autre forme dans le rapport : "
                "dis-la ICI, une seule fois"
                if without_form
                else ""
            )
            related = f" ({', '.join(signal.related)})" if signal.related else ""
            lines.append(
                f"      · {LENS_NAMES_FR.get(signal.lens, signal.lens)} : "
                f"{signal.detail}{related}{marker}"
            )
    return "\n".join(lines)
