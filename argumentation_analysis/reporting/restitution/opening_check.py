"""Check what an act places at the opening of the document (#4090).

An act often says that the text « s'ouvre sur » a claim that sits in the middle
of it: 11 of 31 such sentences were false over cycles c24 to c27b. Handing the
writer the place of every argument, then taking the plan's words out of its
prompt, both left the share where it was. So the sentence is read after it is
written: one closed question confronts it with the start of the document.

A refused sentence loses its place and keeps its claim: « le texte s'ouvre sur
une concession » becomes « le texte présente une concession ». The change is
made by code, on the verb alone. The question is wrong on a few true sentences
(2 of 29 on the recorded cycle it was measured on); such an error costs one
true detail and never prints a false one. That is why nothing is sent back to
the writer: a finding handed to it gets relayed when it is wrong (#3748).

On by default: over four draws of the panel read by hand (#4090), 9 of the 20
sentences that said how the document opens were false without the check, 1 of 11
with it. ``ARGUMENTATION_OPENING_CHECK=off`` is the control. The switch is
resolved once at pipeline setup and carried by the state, like the arms around
it.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from typing import Any, Callable, Dict, List, Optional, Tuple

from argumentation_analysis.agents.core.context._json_reply import request_json_reply
from argumentation_analysis.core.wall_clock import scaled
from argumentation_analysis.reporting.restitution.llm_weaving import LlmCallable

logger = logging.getLogger(__name__)

OPENING_CHECK_ENV_VAR = "ARGUMENTATION_OPENING_CHECK"
OPENING_CHECK_OFF = "off"
OPENING_CHECK_WITHDRAW = "withdraw"
OPENING_CHECK_VALUES = (OPENING_CHECK_OFF, OPENING_CHECK_WITHDRAW)

#: What counts as the start of the document: its first tenth, and never less
#: than a paragraph's worth of a short one.
HEAD_SHARE = 10
HEAD_MIN_CHARS = 300

#: How many sentences of one act are asked about; the recorded acts hold one or
#: two. The ones after that stay as written, counted as ``unread``.
MAX_SENTENCES = 8
CHECK_ATTEMPTS = 2
#: The most calls the check can make on one report: three acts.
MAX_CALLS = 3 * MAX_SENTENCES * CHECK_ATTEMPTS
#: Room for a model that reasons before it answers a one-line object.
CHECK_MAX_TOKENS = 3000
#: Wall budget of one act's questions, asked side by side. It runs after the
#: act is written, inside the act's own phase.
CHECK_BUDGET_S = 30.0

#: The answer to « is it in this start? ». Only ``ELSEWHERE`` changes the text.
AT_START = "at_start"
ELSEWHERE = "elsewhere"
UNREAD = "unread"

#: The question as it was measured (#4090, 23/12): the document's start first,
#: the sentence after it, the question last.
QUESTION = """<debut_du_document>
{head}
</debut_du_document>

Le texte ci-dessus est le début d'un document : ses {shown} premiers caractères sur {total}.

Une phrase d'un rapport dit sur quoi le document s'ouvre :

« {sentence} »

Ce que la phrase place à l'ouverture figure-t-il dans ce début ? Compare l'idée, pas les mots : le document peut être dans une autre langue. Si la phrase place plusieurs choses à l'ouverture, réponds sur la première.

Réponds par un objet JSON et rien d'autre :
{{"passage": "les mots du début qui le disent, copiés tels quels, ou null", "figure": "oui" ou "non"}}"""

#: « s'ouvre sur un … », « ouvre son propos par la … », « commence par une … ».
#: The words after the preposition must start a noun phrase; the infinitives
#: are the next table's.
_PLACED = re.compile(
    r"(?<!n['’])(?<!ne )\b(?P<verb>(?i:s['’]ouvre|ouvre|commence|débute))"
    r"(?P<kept>\s+(?:donc|ainsi|alors|aussi))?"
    r"(?:\s+(?:d['’]abord|directement|(?:son|sa|le|la)\s+\w+|l['’]\w+))?"
    r"\s+(?:sur|par|avec)"
    r"(?=\s+(?:(?:une?|des|du|les?|la|cette|cet?|ces|son|sa|ses|leurs?|deux|trois"
    r"|quatre|plusieurs)\s|l['’]|d['’]|«|[A-ZÀ-Ý]))"
)
_REPLACEMENT = "présente"

#: « le texte commence par nier que … » loses its place as « le texte nie
#: que … ». The verbs of the recorded acts and their neighbours; another
#: infinitive has no form here, and its sentence stays as written.
_DOES = {
    "accuser": "accuse",
    "admettre": "admet",
    "affirmer": "affirme",
    "concéder": "concède",
    "constater": "constate",
    "contester": "conteste",
    "dire": "dit",
    "dresser": "dresse",
    "définir": "définit",
    "dénoncer": "dénonce",
    "déclarer": "déclare",
    "imputer": "impute",
    "nier": "nie",
    "opposer": "oppose",
    "poser": "pose",
    "présenter": "présente",
    "rappeler": "rappelle",
    "reconnaître": "reconnaît",
    "redéfinir": "redéfinit",
    "refuser": "refuse",
    "rejeter": "rejette",
    "reprendre": "reprend",
}
_BEGINS_BY = re.compile(
    r"(?<!n['’])(?<!ne )\b(?i:commence|débute)"
    r"(?P<kept>\s+(?:donc|ainsi|alors|aussi))?(?:\s+d['’]abord)?"
    rf"\s+par\s+(?P<infinitive>{'|'.join(_DOES)})\b"
)

#: Subjects that are a part of the text, or the report itself.
_NOT_THE_DOCUMENT = re.compile(
    r"\b(?:mouvements?|passages?|paragraphes?|séquences?|parties?|sections?|unités?"
    r"|extraits?|actes?|rapport|analyse|lecture|étapes?|arguments?|questions?"
    r"|soutiens|cela|ceci)\b",
    re.I,
)
_SENTENCE_END = re.compile(r"[.!?…](?=[\s»\"*)]|$)|\n")


# ---------------------------------------------------------------------------
# The arm
# ---------------------------------------------------------------------------


def parse_opening_check_value(raw: str, *, env_var: str = OPENING_CHECK_ENV_VAR) -> str:
    """The arm a raw value names; empty is the check, unknown raises."""
    value = (raw or "").strip().lower()
    if not value:
        return OPENING_CHECK_WITHDRAW
    if value not in OPENING_CHECK_VALUES:
        raise ValueError(
            f"{env_var}={raw!r}: expected one of {', '.join(OPENING_CHECK_VALUES)}"
        )
    return value


def opening_check_from_env(env_var: str = OPENING_CHECK_ENV_VAR) -> str:
    """The arm the environment names, read once at pipeline setup."""
    return parse_opening_check_value(os.environ.get(env_var, ""), env_var=env_var)


def opening_check_state_value(arm: str) -> str:
    """What the state records: empty under the control."""
    return arm if arm == OPENING_CHECK_WITHDRAW else ""


def opening_check_armed(state: Any) -> bool:
    """Whether this state's acts are checked."""
    return getattr(state, "opening_check_armed", "") == OPENING_CHECK_WITHDRAW


# ---------------------------------------------------------------------------
# The sentences, and what a refusal does to them
# ---------------------------------------------------------------------------


def placed_sentences(text: str) -> List[Tuple[int, int, "re.Match[str]"]]:
    """The sentences that place something at the document's opening.

    ``(start, end, match)``, offsets in ``text``. One entry per sentence: its
    first match is the one the question is about.
    """
    found: List[Tuple[int, int, "re.Match[str]"]] = []
    matches = [*_PLACED.finditer(text), *_BEGINS_BY.finditer(text)]
    for match in sorted(matches, key=lambda one: one.start()):
        start = 0
        for end_mark in _SENTENCE_END.finditer(text, 0, match.start()):
            start = end_mark.end()
        subject = re.split(r"[,;:(—]", text[start : match.start()])[-1]
        if _NOT_THE_DOCUMENT.search(subject) or (found and found[-1][0] == start):
            continue
        after = _SENTENCE_END.search(text, match.end())
        found.append((start, after.end() if after else len(text), match))
    return found


def withdraw_place(match: "re.Match[str]") -> str:
    """What replaces the matched words: the claim is presented, not placed."""
    infinitive = match.groupdict().get("infinitive")
    verb = _DOES[infinitive] if infinitive else _REPLACEMENT
    return verb + (match["kept"] or "")


def document_start(document: str) -> str:
    """The part of the document an opening has to sit in."""
    return document[: max(HEAD_MIN_CHARS, len(document) // HEAD_SHARE)]


async def _place_of(sentence: str, document: str, ask: LlmCallable) -> str:
    """Where the sentence's opening sits; ``unread`` when no answer decides."""
    head = document_start(document)
    prompt = QUESTION.format(
        head=head, shown=len(head), total=len(document), sentence=sentence
    )

    async def _object(asked: str) -> str:
        reply = str(await ask(asked) or "")
        start, end = reply.find("{"), reply.rfind("}")
        return reply[start : end + 1] if 0 <= start < end else reply

    try:
        reply = await asyncio.wait_for(
            request_json_reply(_object, prompt, attempts=CHECK_ATTEMPTS),
            timeout=scaled(CHECK_BUDGET_S),
        )
    except Exception as exc:  # noqa: BLE001 — named, and the act is still printed
        logger.warning("Opening check failed: %s", type(exc).__name__)
        return UNREAD
    payload = reply.payload if reply.status == "ok" else None
    answer = payload.get("figure") if isinstance(payload, dict) else None
    return {"oui": AT_START, "non": ELSEWHERE}.get(
        str(answer or "").strip().lower(), UNREAD
    )


async def checked_act(
    state: Any,
    act: str,
    text: str,
    build_ask: Callable[[], Optional[LlmCallable]],
) -> str:
    """The act as printed: as written, minus the openings the document refutes.

    ``build_ask`` builds the question's own caller, only when the arm runs and
    a sentence is there to ask about. Never raises, on a failed call or on a
    state that holds no document: the sentence stays, and the state's record
    says ``unread``.
    """
    if not opening_check_armed(state) or not text:
        return text
    document = (getattr(state, "raw_text", "") or "").strip()
    placed = placed_sentences(text)
    ask = build_ask() if placed and document else None
    asked = placed[:MAX_SENTENCES] if ask is not None else []
    places = await asyncio.gather(
        *[_place_of(text[a:b].strip(), document, ask) for a, b, _ in asked if ask]
    )
    places = list(places) + [UNREAD] * (len(placed) - len(places))
    printed = text
    for (_, _, match), place in reversed(list(zip(placed, places))):
        if place == ELSEWHERE:
            printed = (
                printed[: match.start()]
                + withdraw_place(match)
                + printed[match.end() :]
            )
    record: Dict[str, Any] = getattr(state, "opening_checks", None) or {}
    record.setdefault("acts", {})[act] = {
        "sentences": len(placed),
        **{place: places.count(place) for place in (AT_START, ELSEWHERE, UNREAD)},
    }
    record["sentences"] = [
        kept for kept in record.get("sentences", []) if kept["act"] != act
    ] + [
        {"act": act, "sentence": text[a:b].strip(), "place": place}
        for (a, b, _), place in zip(placed, places)
    ]
    state.opening_checks = record
    logger.info("Opening check (%s): %s", act, record["acts"][act])
    return printed
