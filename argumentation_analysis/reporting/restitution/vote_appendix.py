"""Recorded deliberation vote, presented in the folded appendix (#4322)."""

from __future__ import annotations

import html
from typing import Any, Mapping


def vote_appendix_section(state: Mapping[str, Any]) -> list[str]:
    """Describe the last recorded vote, without inventing its population."""
    decisions = state.get("governance_decisions")
    if not isinstance(decisions, list):
        return []
    decision = next(
        (
            item
            for item in reversed(decisions)
            if isinstance(item, dict)
            and str(item.get("method", "")).strip()
            and str(item.get("winner", "")).strip() not in ("", "N/A")
        ),
        None,
    )
    if decision is None or decision.get("winner_provenance") != "vote_aggregate":
        return []
    arguments = state.get("identified_arguments")
    arguments = arguments if isinstance(arguments, dict) else {}

    def passage(option: str) -> str:
        value = arguments.get(option)
        text = value.get("text") if isinstance(value, dict) else value
        if isinstance(text, str) and text.strip():
            words = " ".join(text.split())
            return f"« {words[:160]}{'…' if len(words) > 160 else ''} »"
        return "passage non retrouvé"

    winner = str(decision["winner"])
    population = decision.get("vote_population")
    population = population if isinstance(population, dict) else {}
    k, n = population.get("k"), population.get("N")
    size = (
        f" parmi {k} passages sur {n}"
        if isinstance(k, int)
        and not isinstance(k, bool)
        and isinstance(n, int)
        and not isinstance(n, bool)
        and 0 <= k <= n
        else (
            f" parmi {k} passages (population totale non enregistrée)"
            if isinstance(k, int) and not isinstance(k, bool) and k >= 0 and n is None
            else " (population absente ou incohérente)"
        )
    )
    outside = population.get("outside_population")
    if isinstance(outside, list) and outside:
        size += f" ; {len(outside)} option(s) hors population enregistrée"
    methods = decision.get("n_methods_decided")
    count = (
        f" ; {methods} méthodes ont décidé"
        if isinstance(methods, int) and not isinstance(methods, bool) and methods > 0
        else " ; nombre de méthodes non enregistré"
    )
    rows = [f"Passage placé en tête : {passage(winner)}{size}{count}."]
    from .cited_units import qualitative_support_band

    support = decision.get("support_by_option")
    support = support if isinstance(support, dict) else {}
    if isinstance(methods, int) and not isinstance(methods, bool) and methods > 0:
        for option, n_support in support.items():
            if (
                not isinstance(n_support, int)
                or isinstance(n_support, bool)
                or not 0 < n_support <= methods
            ):
                continue
            band = qualitative_support_band(
                n_support, methods, decision.get("winner_basis")
            )
            if band:
                rows.append(f"Soutien de {passage(str(option))} : {band}.")
    by_option = decision.get("methods_by_option")
    if isinstance(by_option, dict):
        for option, names in by_option.items():
            if not isinstance(names, list):
                continue
            names = [name for name in names if isinstance(name, str) and name.strip()]
            if names:
                label = (
                    "Méthodes pour le passage en tête"
                    if str(option) == winner
                    else "Autre préférence"
                )
                rows.append(f"{label} : {passage(str(option))} ({', '.join(names)}).")
    protocols = decision.get("consensus_protocols")
    if isinstance(protocols, dict):
        for protocol, option in protocols.items():
            if isinstance(option, str) and option.strip():
                rows.append(f"Protocole de consensus {protocol} : {passage(option)}.")
    from argumentation_analysis.agents.core.governance.coalition_play import (
        coalition_note,
    )

    coalition = coalition_note(decision)
    if coalition:
        rows.append(coalition)
    return ["### Vote de la délibération", "", *[html.escape(row) for row in rows], ""]
