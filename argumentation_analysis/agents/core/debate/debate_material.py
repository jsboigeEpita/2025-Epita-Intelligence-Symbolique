"""What the debate is handed: each argument with the records written for it (#4431).

The debate phase used to receive the first five counter-arguments and the first
five detections of the run. On nine recorded states, 7 of those 45 objections
and 2 of those 39 detections were about an argument it debated, when each of the
53 debated arguments had an objection of its own.

``debated_arguments`` joins the records by the argument's id. Nothing is asked
of a model here, and nothing is cut.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Mapping, Sequence, Tuple

from argumentation_analysis.agents.core.counter_argument.objection_aim import (
    is_set_aside,
)
from argumentation_analysis.core.fallacy_attribution import (
    is_reported_move,
    reported_position_qualifier,
)

#: The debate's instruction. It names no instrument: an exchange is printed in
#: the report, whose reader has the passage and none of our notes.
DEBATE_INSTRUCTION_FR = """Tu animes un débat contradictoire sur un discours. Ton lecteur a le passage sous les yeux, et aucune de nos notes. On te donne quelques arguments du discours, chacun avec ce qui a déjà été écrit sur lui.

Choisis-en trois ou quatre, ceux où l'échange apprend le plus sur ce que vaut l'argument (tous, s'il y en a moins). Pour chacun, écris en français, en une ou deux phrases par champ :
- agent_a_point : l'argument, défendu au mieux de ce que dit le passage ;
- agent_b_rebuttal : l'objection la plus forte contre lui, propre à ce passage. Pars de l'objection fournie quand il y en a une, et rends-la plus juste si tu le peux ;
- agent_a_reply : la meilleure réponse qu'un défenseur de bonne foi ferait à cette objection, ce qu'il doit concéder compris. C'est une réponse du débat, pas de l'auteur : n'écris jamais que le texte ou l'orateur répond ;
- judge_note : ce qui tient encore après l'échange, et ce qu'il faudrait savoir pour trancher.

N'invente ni fait, ni chiffre, ni citation ; recopie les noms et les nombres du passage tels quels. N'écris ni identifiant, ni note, ni nom de sophisme ou de type d'argument : dis la chose elle-même.

winner vaut "Agent A" si la plupart des arguments tiennent encore après l'échange, "Agent B" si la plupart cèdent, "draw" sinon. debate_quality dit, de 1 à 5, combien les échanges apprennent au lecteur.

Réponds par ce seul objet JSON :
{"key_exchanges": [{"argument_id": "l'identifiant donné en tête de l'argument", "agent_a_point": "…", "agent_b_rebuttal": "…", "agent_a_reply": "…", "judge_note": "…"}], "winner": "Agent A|Agent B|draw", "debate_quality": 1}"""


@dataclass(frozen=True)
class DebatedArgument:
    """One argument of the document, with what the other phases wrote on it."""

    unit_id: str
    text: str
    passage: str = ""
    reported: bool = False
    objections: Tuple[str, ...] = ()
    findings: Tuple[str, ...] = ()
    appreciation: str = ""
    falls_with_it: Tuple[str, ...] = ()
    rests_on: Tuple[str, ...] = ()


def _words(text: Any) -> str:
    return " ".join(str(text or "").split())


def _statement_and_passage(text: Any, passage: Any = "") -> Tuple[str, str]:
    """A unit's claim without its quotation tail, and the passage it reads."""
    from argumentation_analysis.reporting.restitution.cited_units import (
        unit_statement_and_quote,
    )

    statement, quoted = unit_statement_and_quote(text)
    return _words(statement), _words(passage) or _words(quoted)


def _rows(records: Any) -> List[Mapping[str, Any]]:
    values: Iterable[Any] = (
        records.values() if isinstance(records, Mapping) else records or ()
    )
    if isinstance(values, (str, bytes)):
        return []
    return [row for row in values if isinstance(row, Mapping)]


def _grouped(pairs: Iterable[Tuple[str, str]]) -> Dict[str, Tuple[str, ...]]:
    out: Dict[str, List[str]] = {}
    for unit_id, said in pairs:
        if unit_id and said and said not in out.setdefault(unit_id, []):
            out[unit_id].append(said)
    return {unit_id: tuple(said) for unit_id, said in out.items()}


def _objections(counters: Any) -> Dict[str, Tuple[str, ...]]:
    """The objections that hold on the text alone, by the argument they answer.

    One that is not aimed at the speaker is not printed by the report (#4176),
    and one that rests on an outside fact travels with a warning there: the
    exchange has no place for that warning.
    """
    return _grouped(
        (
            str(row.get("target_arg_id") or row.get("target_unit_id") or ""),
            _words(row.get("counter_content") or row.get("counter_argument")),
        )
        for row in _rows(counters)
        if not is_set_aside(row) and not _words(row.get("outside_fact"))
    )


def _findings(fallacies: Any) -> Dict[str, Tuple[str, ...]]:
    from argumentation_analysis.reporting.restitution.reference_map import reason_of

    return _grouped(
        (
            str(row.get("target_argument_id") or row.get("target_argument") or ""),
            reason_of(row.get("justification") or row.get("explanation")),
        )
        for row in _rows(fallacies)
        if not is_reported_move(row)
    )


def _support_links(
    withdrawals: Any, texts: Mapping[str, str]
) -> Tuple[Dict[str, Tuple[str, ...]], Dict[str, Tuple[str, ...]]]:
    """What falls with an argument, and what it rests on (#4225)."""
    falls: List[Tuple[str, str]] = []
    rests: List[Tuple[str, str]] = []
    for row in _rows(withdrawals):
        premise = str(row.get("premise_unit_id") or "")
        for fallen in _rows(row.get("falls")):
            claim = str(fallen.get("unit_id") or "")
            falls.append((premise, texts.get(claim, "")))
            rests.append((claim, texts.get(premise, "")))
    return _grouped(falls), _grouped(rests)


def debated_arguments(
    units: Sequence[Any],
    *,
    counters: Any = None,
    fallacies: Any = None,
    quality: Any = None,
    withdrawals: Any = None,
    state: Any = None,
) -> List[DebatedArgument]:
    """``units`` in their order, each with the records that name its id."""
    texts = getattr(state, "identified_arguments", None)
    texts = (
        {str(k): _statement_and_passage(v)[0] for k, v in texts.items()}
        if isinstance(texts, Mapping)
        else {}
    )
    objections = _objections(counters)
    findings = _findings(fallacies)
    falls, rests = _support_links(withdrawals, texts)
    marks = quality if isinstance(quality, Mapping) else {}
    out = []
    for unit in units:
        mark = marks.get(unit.unit_id)
        statement, passage = _statement_and_passage(unit.text, unit.source_quote)
        out.append(
            DebatedArgument(
                unit_id=unit.unit_id,
                text=statement,
                passage=passage,
                reported=bool(reported_position_qualifier(state, unit.unit_id)),
                objections=objections.get(unit.unit_id, ()),
                findings=findings.get(unit.unit_id, ()),
                appreciation=_words(
                    mark.get("llm_assessment") if isinstance(mark, Mapping) else ""
                ),
                falls_with_it=falls.get(unit.unit_id, ()),
                rests_on=rests.get(unit.unit_id, ()),
            )
        )
    return out


def render_material(arguments: Sequence[DebatedArgument]) -> str:
    """The user message of the debate: one block per argument."""
    blocks = []
    for arg in arguments:
        lines = [f"[{arg.unit_id}]"]
        if arg.passage and arg.passage != arg.text:
            lines += [f"Passage : « {arg.passage} »", f"Ce qu'il avance : {arg.text}"]
        else:
            lines.append(f"Passage : « {arg.text} »")
        if arg.reported:
            lines.append(
                "L'orateur rapporte cette position, il ne la prend pas à son compte."
            )
        lines += [f"Il s'appuie sur : {said}" for said in arg.rests_on]
        lines += [f"S'il cède, cède aussi : {said}" for said in arg.falls_with_it]
        lines += [f"Objection déjà écrite : {said}" for said in arg.objections]
        lines += [f"Défaut déjà relevé : {said}" for said in arg.findings]
        if arg.appreciation:
            lines.append(f"Appréciation : {arg.appreciation}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def keep_offered_ids(assessment: Any, arguments: Sequence[DebatedArgument]) -> None:
    """Drop an ``argument_id`` the debate was not offered; the exchange stays."""
    if not isinstance(assessment, dict):
        return
    offered = {arg.unit_id for arg in arguments}
    exchanges = assessment.get("key_exchanges")
    for exchange in exchanges if isinstance(exchanges, list) else []:
        if not isinstance(exchange, dict) or "argument_id" not in exchange:
            continue
        given = str(exchange["argument_id"] or "").strip().strip("[]")
        if given in offered:
            exchange["argument_id"] = given
        else:
            del exchange["argument_id"]
