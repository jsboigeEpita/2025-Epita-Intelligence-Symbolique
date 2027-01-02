"""Reader-facing rendering of the recorded strategic vote, without recomputation."""

from __future__ import annotations

import html
from typing import Any, Mapping

_LABELS = {
    "preferences": "préférences déclarées",
    "ballot_matches": "correspondance des bulletins",
    "game": "résultat du calcul",
    "players": "participants",
    "options": "options",
    "capped": "calcul limité",
    "excluded_players": "participants écartés",
    "unmatched": "entrées sans correspondance",
    "completed": "classements complétés",
    "winner": "option retenue",
    "single_player": "déplacements individuels",
    "coalitions": "déplacements en coalition",
    "dropped_against_interest": "déplacements écartés contraires aux intérêts",
    "status": "état",
    "engine": "méthode de calcul",
    "borda": "calcul Borda",
    "declared": "entrée déclarée",
    "matched_option": "option correspondante",
    "player": "participant",
    "entries": "entrées",
    "reports": "option déclarée",
    "report": "option déclarée",
    "ballot": "bulletin",
    "ballots": "bulletins",
    "ballots_examined": "bulletins examinés",
    "bound": "limites du calcul",
    "cut": "arrêt",
    "exhaustive": "recherche exhaustive",
    "moved_not_kept": "déplacements individuels non retenus",
    "pairs_budget": "budget des paires",
    "pairs_examined": "paires examinées",
    "pairs_moved_not_kept": "déplacements de paires non retenus",
    "permutations_per_player": "permutations par participant",
    "ballots_required": "bulletins nécessaires",
}
_VALUES = {
    "ok": "calcul effectué",
    "ok_completed": "calcul effectué avec classements complétés",
    "insufficient_profile": "profil insuffisant",
    "no_condorcet_winner": "pas de vainqueur Condorcet",
    "no_borda_winner": "pas de vainqueur Borda",
    "capped": "limite atteinte",
    "entry": "à l'entrée",
    "pair_search": "pendant la recherche de paires",
    "governance.social_choice.condorcet_winner": "règle de Condorcet",
    "governance.social_choice.borda_winner": "règle de Borda",
}


def strategic_vote_section(vote: Mapping[str, Any]) -> list[str]:
    """Present all recorded fields, referencing each recorded option by number."""
    game = vote.get("game")
    game = game if isinstance(game, dict) else {}
    options = game.get("options")
    options = options if isinstance(options, list) else []
    # First occurrence wins; distinct labels that became equal remain numbered.
    refs: dict[str, int] = {}
    for i, option in enumerate(options, 1):
        if isinstance(option, str):
            refs.setdefault(option, i)

    def cell(value: Any) -> str:
        return html.escape(str(value)).replace("|", "&#124;").replace("\n", " ")

    def scalar(value: Any, field: str = "") -> str:
        if value is None:
            return "non enregistré"
        if isinstance(value, bool):
            return "oui" if value else "non"
        if isinstance(value, str):
            if field in {"status", "engine", "cut"}:
                return cell(_VALUES.get(value, value))
            if value in refs and field not in {"player", "players"}:
                return f"option {refs[value]}"
            return cell(value)
        return cell(value)

    def describe(value: Any, field: str = "") -> str:
        if isinstance(value, dict):
            if not value:
                return "aucun"
            dynamic_keys = field in {"completed", "unmatched", "ballots"}
            details = "; ".join(
                f"{cell(str(k) if dynamic_keys else _LABELS.get(str(k), str(k)))} : "
                f"{describe(v, '' if dynamic_keys else str(k))}"
                for k, v in value.items()
            )
            return f"({details})"
        if isinstance(value, list):
            if not value:
                return "aucun"
            return " ; ".join(
                f"({describe(v, field)})" if isinstance(v, list) else describe(v, field)
                for v in value
            )
        return scalar(value, field)

    lines = [
        "### Calcul de gouvernance (préférences supposées)",
        "",
        "Données issues du modèle et du calcul, pas des faits vérifiés du texte. Les déplacements écartés ne sont conservés que sous forme de compte.",
        "Les options numérotées distinguent les libellés qui peuvent se ressembler après correction d'un lieu. Les correspondances relient les entrées aux options sans affirmer qu'un bulletin a été retenu pour le calcul.",
        "",
    ]
    if options:
        lines.extend(["| Option | Libellé enregistré |", "| --- | --- |"])
        lines.extend(
            f"| option {i} | {cell(option)} |" for i, option in enumerate(options, 1)
        )
        lines.append("")
    preferences = vote.get("preferences")
    matches = vote.get("ballot_matches")
    if isinstance(preferences, dict) or isinstance(matches, dict):
        lines.extend(
            [
                "| Participant | Préférences déclarées | Correspondances enregistrées |",
                "| --- | --- | --- |",
            ]
        )
        players = dict.fromkeys(
            [
                *(preferences if isinstance(preferences, dict) else {}),
                *(matches if isinstance(matches, dict) else {}),
            ]
        )
        for player in players:
            pref = preferences.get(player) if isinstance(preferences, dict) else None
            match = matches.get(player) if isinstance(matches, dict) else None
            if isinstance(match, list):
                exceptions = [
                    entry
                    for entry in match
                    if not (
                        isinstance(entry, dict)
                        and set(entry) == {"declared", "matched_option"}
                        and entry["matched_option"] is not None
                        and entry["declared"] == entry["matched_option"]
                    )
                ]
                matching = len(match) - len(exceptions)
                match_text = (
                    f"{matching} correspondance(s) identique(s)" if matching else ""
                )
                if exceptions:
                    match_text += (" ; " if match_text else "") + describe(exceptions)
                match_text = match_text or "aucune correspondance enregistrée"
            else:
                match_text = describe(match)
            lines.append(f"| {cell(player)} | {describe(pref)} | {match_text} |")
        lines.append("")
    # Unknown fields remain visible instead of being silently dropped.
    for key, value in vote.items():
        if key in ("preferences", "ballot_matches") and isinstance(value, dict):
            continue
        if key == "game" and isinstance(value, dict):
            lines.extend(["**Résultat du calcul**", ""])
            for field in ("winner", "engine"):
                if field in value:
                    lines.append(
                        f"- {cell(_LABELS[field])} : {describe(value[field], field)}"
                    )
            borda = value.get("borda")
            if isinstance(borda, dict) and "winner" in borda:
                lines.append(
                    f"- Borda — option retenue : {describe(borda['winner'], 'winner')}"
                )
            if "dropped_against_interest" in value:
                lines.append(
                    "- déplacements écartés contraires aux intérêts : "
                    + describe(
                        value["dropped_against_interest"], "dropped_against_interest"
                    )
                )
            details = []
            for field, result in value.items():
                if field in {"winner", "engine", "dropped_against_interest"} or (
                    field == "options" and options
                ):
                    continue
                if field == "borda" and isinstance(result, dict):
                    for subfield, detail in result.items():
                        if subfield == "winner":
                            continue
                        label = _LABELS.get(str(subfield), str(subfield))
                        details.append(
                            f"- Borda — {cell(label)} : {describe(detail, str(subfield))}"
                        )
                else:
                    label = _LABELS.get(str(field), str(field))
                    details.append(f"- {cell(label)} : {describe(result, str(field))}")
            if details:
                lines.extend(
                    [
                        "",
                        "<details>",
                        "<summary>Détails du calcul</summary>",
                        "",
                        *details,
                        "",
                        "</details>",
                    ]
                )
            lines.append("")
            continue
        lines.extend(
            [f"**{cell(_LABELS.get(str(key), str(key)))}** : {describe(value)}.", ""]
        )
    return lines
