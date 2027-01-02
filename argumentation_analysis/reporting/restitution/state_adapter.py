"""Adapt a ``UnifiedAnalysisState`` to the appendix mapping (file-disjoint wiring).

The renderer's appendix wants a plain ``dict`` (see :mod:`.appendix`). The
spectacular shared-state is a dataclass (:class:`UnifiedAnalysisState`); this
adapter reads the spec §2 keys off it via ``getattr`` with honest ``None``
defaults — it does **not** import the state class (avoids coupling the renderer
to the dataclass, and avoids touching ``shared_state.py`` which is on the R3
serialized lane). Any object exposing the named attributes works.

Privacy: this adapter never copies ``raw_text``. The appendix layer strips
leak keys defensively regardless; this adapter simply does not list them.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any, Dict

if TYPE_CHECKING:
    from argumentation_analysis.agents.core.context.arena_place import ArenaPlaceCheck


def _confront_vote(
    value: Any, check: ArenaPlaceCheck | None, protected_players: set[str]
) -> Any:
    """Confront names without merging distinct ballot labels or their references."""
    from argumentation_analysis.agents.core.context.arena_place import _place_pattern

    strings: set[str] = set()
    identities: set[str] = set()

    def collect(item: Any) -> None:
        if isinstance(item, str):
            strings.add(item)
        elif isinstance(item, list):
            for child in item:
                collect(child)
        elif isinstance(item, dict):
            for key, child in item.items():
                collect(key)
                if isinstance(key, str):
                    identities.add(key)
                collect(child)

    collect(value)

    def confront(text: str) -> str:
        if not check or not check.contradicted or text.casefold() in protected_players:
            return text
        for place in check.places:
            pattern = re.compile(_place_pattern(place).pattern, re.IGNORECASE)
            protected_spans = [
                match.span()
                for name in protected_players
                if name
                for match in re.finditer(
                    r"(?<!\w)" + re.escape(name) + r"(?!\w)", text, re.IGNORECASE
                )
            ]

            def replace_place(match: re.Match[str]) -> str:
                if any(
                    match.start() < end and start < match.end()
                    for start, end in protected_spans
                ):
                    return match.group()
                return check.document_place

            text = pattern.sub(replace_place, text)
        return text

    corrected = {text: confront(text) for text in strings}
    # Dictionary keys and profile identities need disambiguation; ballot
    # spellings and explanatory values are not additional identities.
    if isinstance(value, dict):
        preferences = value.get("preferences")
        if isinstance(preferences, dict):
            identities.update(key for key in preferences if isinstance(key, str))
        game = value.get("game")
        if isinstance(game, dict):
            for field in ("players", "options"):
                entries = game.get(field)
                if isinstance(entries, list):
                    identities.update(
                        entry for entry in entries if isinstance(entry, str)
                    )
    groups: dict[str, list[str]] = {}
    for original in identities:
        groups.setdefault(corrected[original], []).append(original)
    used = set(corrected.values())
    labels = dict(corrected)
    for label, originals in sorted(groups.items()):
        if len(originals) > 1:
            for original in sorted(originals):
                number = 1
                candidate = f"{label} [référence {number}]"
                while candidate in used:
                    number += 1
                    candidate = f"{label} [référence {number}]"
                used.add(candidate)
                labels[original] = candidate

    def replace(item: Any) -> Any:
        if isinstance(item, str):
            return labels[item]
        if isinstance(item, list):
            return [replace(child) for child in item]
        if isinstance(item, dict):
            out: dict[Any, Any] = {}
            for key, child in item.items():
                if key == "declared" and isinstance(child, str):
                    # A spelling variant is not another calculated option.
                    out[key] = confront(child)
                elif key == "preferences" and isinstance(child, dict):
                    out[key] = {
                        replace(player): (
                            [
                                (
                                    confront(entry)
                                    if isinstance(entry, str)
                                    else replace(entry)
                                )
                                for entry in ranking
                            ]
                            if isinstance(ranking, list)
                            else replace(ranking)
                        )
                        for player, ranking in child.items()
                    }
                else:
                    out[replace(key)] = replace(child)
            return out
        return item

    return replace(value)


# The spec §2 block→state-key mapping, as attribute names. Honest default is
# "absent" (None) — the appendix renders an honest "indisponible" for any
# missing axis rather than fabricating one.
_STATE_KEYS = (
    "identified_arguments",
    "identified_fallacies",
    "counter_arguments",
    "argument_quality_scores",
    "propositional_analysis_results",
    "fol_analysis_results",
    "modal_analysis_results",
    "dung_frameworks",
    "aspic_results",
    # #4420 — what the semantic lens did: ``ran`` or ``skipped`` with its
    # cause. Carried so the provenance annex can name the lens that was not
    # pointed at the text (the visit of row 409 refused every embedding and
    # both pages said nothing). The key holds a status and a cause, never a
    # passage of the document.
    "semantic_index_status",
    # #4419 — the lens's spans, as the evidence of a run whose outcome was
    # written before the lens kept one: the states of the last cycle carry
    # the spans and no outcome, and « indisponible » on them was false.
    # Offsets only, never a passage of the document.
    "semantic_priority_spans",
    # #1646 — belief revision reaches the Acte III conclusion: the minimal-
    # retraction insight is NAMED by ``_belief_revision_finding`` (act3). The
    # appendix attests the axis so a report whose conclusion rests on "the one
    # belief to give up" carries that provenance in its own coverage table.
    # Mirrors the #1667 carry of ``bipolar_results`` when that axis reached prose.
    "belief_revision_results",
    # #1624 — three axes the PROSE mobilises that the appendix could not attest
    # at all, not even as "indisponible": a report whose conclusion rests on the
    # deliberation, on the governance vote and on the bipolar support relation
    # carried no trace of any of them in its own coverage table. Carried here so
    # the table can name them; the omission was the asymmetry, not a choice.
    # ``bipolar_results`` reached the prose in #1667 (act3 presence channel) and
    # was flagged there as owed to this issue.
    "bipolar_results",
    "debate_transcripts",
    "governance_decisions",
    # Deliberately NOT carried: ``deanonymized``. The prose reads it in all three
    # acts, so it is on the prose surface — but it is a rendering *flag* (are
    # entity names shown in clear?), not an analytical dimension. The appendix
    # table attests what backs the narrative; a boolean about how names are
    # printed has no "disponible / mobilisée" reading. Its absence from this
    # tuple is the justification required by #1624 item 3, recorded at the site.
    "structured_arg_status",
    "narrative_synthesis",
    # #1620 — not a spec §2 axis of its own. The *synthesis* axis has two
    # writers: the pipeline files it under ``narrative_synthesis``, while on the
    # conversational voie the PM is instructed (``pm/prompts.py`` l.95) to copy
    # its synthèse into ``set_final_conclusion``. This projection is what the
    # appendix reader receives, so a key absent here is invisible downstream no
    # matter what the reader tries to resolve — the two-lane resolver in
    # ``appendix._provenance_counts`` was inert until this key was carried.
    # Kept under its own name rather than aliased onto ``narrative_synthesis``:
    # the opt-in full-state dump renders mapped content verbatim, and filing one
    # field's text under the other's name would misattribute it.
    "final_conclusion",
    "formal_synthesis_reports",
    # #1676 — decision at this site. The three keys below are carried here so
    # the opt-in full-state dump stays their traceability; only one gets an
    # annexe row. ``stakes_and_stakeholders`` is attested (the ``enjeux`` row,
    # by cardinality) because the Acte I framing mobilises it and a live writer
    # fills it (``invoke_callables._invoke_stakes_extractor``, measured
    # populated on real runs, #1604 R751).
    "stakes_and_stakeholders",
    # #1676 privacy decision (HARD): NO annexe row. The values are nominative
    # (``{genre, speaker_role, channel, title, ...}`` — a title is a source name
    # per CLAUDE.md privacy), and a count of metadata fields informs nobody.
    # The prose reads it for the Acte I framing; its values are opacified on the
    # export boundary (``sanitize_state._OPAQUE_DICT_VALUES``), and carrying the
    # key here keeps the opt-in dump traceable without surfacing content.
    "source_metadata",
    # #1676 decision: NO annexe row of its own. Distinct case — a generic bag
    # of phase/workflow results (and value-gate ledgers) with no informative
    # count. The ``synthese_globale`` row says whether the deep synthesis left
    # its value gates; the acts do not read them (#4322).
    "workflow_results",
    # #2046 decision: NO annexe table row — carried so the appendix's
    # fabrication-notes section can archive the pipeline's self-diagnosis
    # motifs (per-act readability self-checks, the historical repair note)
    # that ``pipeline_adapter._read_act_degraded`` drops from the reader
    # blockquote. Provenance stays complete; the reader surface stays clean.
    "restitution_acts_degraded",
)


def state_to_appendix_mapping(state: Any) -> Dict[str, Any]:
    """Read the spec §2 keys off ``state`` into a plain dict for the appendix.

    Works on a dataclass, a dict, or any object exposing the named attributes.
    Missing keys are simply omitted (the appendix reports them as "indisponible").
    """
    out: Dict[str, Any] = {}
    for key in _STATE_KEYS:
        value: Any = None
        if isinstance(state, dict):
            value = state.get(key)
        else:
            value = getattr(state, key, None)
        if value is not None:
            out[key] = value
    # Carry only named arbitration passages, not the document or reading record.
    frameworks = out.get("dung_frameworks")
    targets: set[str] = set()
    if isinstance(frameworks, dict):
        for framework in frameworks.values():
            if (
                not isinstance(framework, dict)
                or framework.get("name") != "dung_arbitration"
            ):
                continue
            extensions = framework.get("extensions")
            if isinstance(extensions, dict):
                for candidate in extensions.get("candidates_provenance") or []:
                    if isinstance(candidate, dict) and isinstance(
                        candidate.get("target_argument"), str
                    ):
                        targets.add(candidate["target_argument"])
    if targets:
        from argumentation_analysis.agents.core.reading import defining_moves
        from argumentation_analysis.orchestration.selection import _read_first_passages

        passages = {
            f"reading_{i}": str(move.get("quote") or "")
            for i, move in enumerate(defining_moves(state))
        }
        passages.update(
            {f"warned_{i}": words for i, _, words in _read_first_passages(state)}
        )
        out["arbitration_passages"] = {
            key: passages[key] for key in targets if passages.get(key)
        }
    # The experimental arm relocates just the voting record, never the whole
    # strategist response (which can carry document quotations).
    from .act1_vote_setting import act1_vote_appendix_enabled

    if act1_vote_appendix_enabled():
        strategic = (
            state.get("strategic_read")
            if isinstance(state, dict)
            else getattr(state, "strategic_read", None)
        )
        if isinstance(strategic, dict):
            game = strategic.get("game")
            # Never copy unknown model/state keys into the report.
            game_keys = (
                "players",
                "options",
                "capped",
                "excluded_players",
                "unmatched",
                "completed",
                "winner",
                "single_player",
                "coalitions",
                "dropped_against_interest",
                "status",
                "engine",
                "borda",
            )
            preferences = strategic.get("preferences", {})
            # Keep the declared ballot and explicitly connect its entries to
            # the options the engine matched before place names were corrected.
            from argumentation_analysis.agents.core.context.strategist import _match_key

            options = game.get("options", []) if isinstance(game, dict) else []
            option_by_key = (
                {_match_key(option): option for option in options}
                if isinstance(options, list)
                else {}
            )
            ballot_matches = (
                {
                    player: [
                        {
                            "declared": entry,
                            "matched_option": option_by_key.get(_match_key(entry)),
                        }
                        for entry in ranking
                    ]
                    for player, ranking in preferences.items()
                    if isinstance(ranking, list)
                }
                if isinstance(preferences, dict)
                else {}
            )
            from argumentation_analysis.agents.core.context.arena_place import (
                confront_state_places,
                is_audience,
            )

            players = strategic.get("players")
            protected_players = (
                {
                    player["name"].casefold()
                    for player in players
                    if isinstance(player, dict)
                    and isinstance(player.get("name"), str)
                    and not is_audience(player)
                }
                if isinstance(players, list)
                else set()
            )
            out["strategic_vote"] = _confront_vote(
                {
                    "preferences": preferences,
                    "ballot_matches": ballot_matches,
                    "game": (
                        {key: game[key] for key in game_keys if key in game}
                        if isinstance(game, dict)
                        else {}
                    ),
                },
                confront_state_places(state),
                protected_players,
            )
    # Carry only the derived count: the appendix's opt-in full-state dump must
    # not receive raw_text or source quotes merely to compute a passage count.
    from argumentation_analysis.core.passage_groups import passage_groups
    from .lens_convergence import unit_passages

    arguments = out.get("identified_arguments")
    if isinstance(arguments, dict):
        out["distinct_passages"] = len(
            passage_groups((str(unit) for unit in arguments), unit_passages(state))
        )
    return out
