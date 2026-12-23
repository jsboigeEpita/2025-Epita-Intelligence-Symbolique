"""A direct reading of the whole document, handed to the act writers (#4114).

The three acts are written from the recorded state. Their prompts never carry
the document, so a record that is wrong about it (how it opens, who speaks,
where) is repeated, and nothing in the prompt lets the writer notice.

``records`` is the control: each act's prompt goes out as it was built.
``reading`` adds one call per report. It reads the whole document and lists, in
order, what the document holds, each line with a passage copied from it. A line
whose passage is not in the document word for word is dropped. The first and
last words of the document are copied by code, not by the model. The result is
appended to every act's prompt as one more block of data.

Two forms were measured before this one and refused by the writer model: the
whole document in the prompt (acts missing on 2 documents of 7), and the
reading introduced by a paragraph of instructions (3 to 8 answers of 8 refused
on one of them). The same reading as a plain data block at the end of the
prompt: 0 of 16. The label therefore says what the block is, and argues
nothing.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from argumentation_analysis.reporting.restitution.quote_fidelity import (
    folded_with_offsets,
    normalise_for_citation,
    occurs_in_document,
)

logger = logging.getLogger(__name__)

ACTS_READ_ENV_VAR = "ARGUMENTATION_ACTS_READ"
ACTS_READ_RECORDS = "records"
ACTS_READ_READING = "reading"
ACTS_READ_VALUES = (ACTS_READ_RECORDS, ACTS_READ_READING)

#: The reading is one answer of 1,000 words or so; the cap leaves room for a
#: document in a verbose script and names a cut instead of hiding it.
READING_MAX_TOKENS = 6000

#: One call, and one more when the first answer is unusable or loses more than
#: a quarter of its lines to passages that are not in the document.
MAX_READING_CALLS = 2
_LOST_LINES_FOR_RETRY = 0.25

#: The words copied by code at each end of the document.
EDGE_WORDS = 30

#: Where a passage given as the opening (or the end) must sit.
_EDGE_SHARE = 0.1

OPENING, CLOSING, VOICES, SETTING, THESIS, COURSE, ANSWERS = HEADINGS = (
    "OUVERTURE",
    "FERMETURE",
    "VOIX",
    "CADRE",
    "THÈSE",
    "DÉROULÉ",
    "RÉPONSES",
)

READING_PROMPT = (
    "Tu viens de lire ce document en entier. Quelqu'un va rédiger un rapport "
    "d'analyse critique sur lui sans l'avoir sous les yeux. Donne-lui une "
    "lecture exacte, en français : ce que le document contient, dans l'ordre, "
    "sans le juger ni l'approuver.\n\n"
    "Réponds par un objet JSON et rien d'autre : "
    '{"lecture": [ … ]}. Chaque élément : '
    '{"rubrique": …, "constat": …, "citation": …}.\n'
    '- "constat" : une phrase simple, qui attribue ce qui est dit à celui qui '
    "le dit.\n"
    '- "citation" : le passage qui le montre, copié mot pour mot dans la '
    "langue du document, 25 mots au plus. Un constat sans passage à copier ne "
    "s'écrit pas, sauf dans la rubrique CADRE.\n\n"
    "Les rubriques, dans cet ordre :\n"
    '1. "OUVERTURE" (1 élément) : ce que disent les toutes premières phrases.\n'
    '2. "FERMETURE" (1 élément) : ce que disent les toutes dernières phrases.\n'
    '3. "VOIX" (1 à 5) : qui parle ou écrit, à qui il s\'adresse, et chaque '
    "autre personne qui intervient ou dont la parole est rapportée. Dis de qui "
    "est chaque parole.\n"
    '4. "CADRE" (1 à 4) : genre, lieu, date, occasion, tels que le document '
    "les donne. Ce qu'il ne donne pas : écris que le document ne le dit pas, "
    'citation "".\n'
    '5. "THÈSE" (1 ou 2) : ce que l\'auteur veut faire admettre.\n'
    '6. "DÉROULÉ" (6 à 12, dans l\'ordre du texte, du début à la fin) : les '
    "étapes du propos. Couvre tout le document, pas seulement son début.\n"
    '7. "RÉPONSES" (0 à 6) : ce que le document dit et qu\'un lecteur pressé '
    "croirait absent : une objection qu'il traite, une réserve qu'il fait, une "
    "source ou un chiffre qu'il donne, une solution qu'il propose.\n"
)

#: The block's only commentary. See the module's docstring before adding to it.
BLOCK_LABEL = (
    "[LE DOCUMENT, LU EN ENTIER — fait foi pour ce que tu dis du document : "
    "comment il s'ouvre et se ferme, qui parle, à qui, où, quand, son genre, ce "
    "qu'il contient ; citations vérifiées mot pour mot ; ce résumé ne dit pas "
    "tout]"
)

LlmCallable = Callable[[str], Awaitable[str]]


# ---------------------------------------------------------------------------
# The arm
# ---------------------------------------------------------------------------


def parse_acts_read_value(raw: str, *, env_var: str = ACTS_READ_ENV_VAR) -> str:
    """The arm a raw value names; empty is the control, unknown raises."""
    value = (raw or "").strip().lower()
    if not value:
        return ACTS_READ_RECORDS
    if value not in ACTS_READ_VALUES:
        raise ValueError(
            f"{env_var}={raw!r}: expected one of {', '.join(ACTS_READ_VALUES)}"
        )
    return value


def acts_read_from_env(env_var: str = ACTS_READ_ENV_VAR) -> str:
    """The arm the environment names, read once at pipeline setup."""
    return parse_acts_read_value(os.environ.get(env_var, ""), env_var=env_var)


def acts_read_state_value(arm: str) -> str:
    """What the state records: empty under the control."""
    return arm if arm == ACTS_READ_READING else ""


def acts_read_armed(state: Any) -> bool:
    """Whether this state's acts are written with the reading."""
    return getattr(state, "acts_read_armed", "") == ACTS_READ_READING


# ---------------------------------------------------------------------------
# The reading
# ---------------------------------------------------------------------------


def edge_words(document: str) -> Tuple[str, str]:
    """The first and the last words of the document, copied by code."""
    words = document.split()
    return " ".join(words[:EDGE_WORDS]), " ".join(words[-EDGE_WORDS:])


def _items(raw: str) -> Optional[List[Dict[str, Any]]]:
    """The lines of an answer, or ``None`` when it holds no readable list."""
    match = re.search(r"[\[{].*[\]}]", raw or "", re.S)
    if match is None:
        return None
    try:
        data = json.loads(match.group(0))
    except ValueError:
        return None
    if isinstance(data, dict):
        data = data.get("lecture")
    if not isinstance(data, list):
        return None
    return [item for item in data if isinstance(item, dict)]


def _sits_at_its_edge(heading: str, quote: str, document: str) -> bool:
    """An opening passage is near the start, a closing passage near the end."""
    folded, _offsets = folded_with_offsets(document)
    needle = normalise_for_citation(quote)
    if not folded or not needle:
        return False
    if heading == OPENING:
        at = folded.find(needle)
        return 0 <= at <= len(folded) * _EDGE_SHARE
    return folded.rfind(needle) >= len(folded) * (1 - _EDGE_SHARE) - len(needle)


def checked_lines(
    items: List[Dict[str, Any]], document: str
) -> Tuple[List[Dict[str, str]], int]:
    """The lines the document bears out, in heading order, and how many fell.

    A line falls when its heading is unknown, when it has nothing to say, when
    its passage is not in the document, when it has none (the setting excepted:
    "the document does not say" has no passage), or when an opening or closing
    passage sits elsewhere.
    """
    kept: List[Dict[str, str]] = []
    dropped = 0
    for item in items:
        heading = str(item.get("rubrique") or "").strip().upper()
        finding = " ".join(str(item.get("constat") or "").split())
        quote = str(item.get("citation") or "").strip().strip('«»" ')
        sound = heading in HEADINGS and bool(finding)
        if sound and quote:
            sound = occurs_in_document(quote, document)
            if sound and heading in (OPENING, CLOSING):
                sound = _sits_at_its_edge(heading, quote, document)
        elif sound:
            sound = heading == SETTING
        if not sound:
            dropped += 1
            continue
        kept.append({"heading": heading, "finding": finding, "quote": quote})
    kept.sort(key=lambda line: HEADINGS.index(line["heading"]))
    return kept, dropped


async def read_document(document: str, ask: Optional[LlmCallable]) -> Dict[str, Any]:
    """The record of one reading: ``status``, ``lines``, ``dropped``, ``calls``."""
    record: Dict[str, Any] = {"status": "", "lines": [], "dropped": 0, "calls": 0}
    if ask is None:
        record["status"] = "no_llm"
        return record
    prompt = (
        f"=== DÉBUT DU DOCUMENT ===\n{document}\n=== FIN DU DOCUMENT ===\n\n"
        f"{READING_PROMPT}"
    )
    failure = "unreadable"
    for _ in range(MAX_READING_CALLS):
        record["calls"] += 1
        try:
            items = _items(await ask(prompt))
        except Exception as exc:  # the acts are still written, from the records
            logger.warning("document reading: call failed (%s)", type(exc).__name__)
            failure = "call_failed"
            continue
        if items is None:
            failure = "unreadable"
            continue
        lines, dropped = checked_lines(items, document)
        if len(lines) > len(record["lines"]):
            record["lines"], record["dropped"] = lines, dropped
        if lines and dropped <= _LOST_LINES_FOR_RETRY * (len(lines) + dropped):
            break
    record["status"] = "ok" if record["lines"] else failure
    return record


def reading_block(record: Dict[str, Any], document: str) -> str:
    """The block of data appended to an act's prompt; empty without a reading."""
    lines = record.get("lines") or []
    if not lines:
        return ""
    first, last = edge_words(document)
    printed = [
        BLOCK_LABEL,
        f"  - premiers mots du document : « {first} … »",
        f"  - derniers mots du document : « … {last} »",
    ]
    heading = ""
    for line in lines:
        if line["heading"] != heading:
            heading = line["heading"]
            printed.append(heading)
        quote = f" « {line['quote']} »" if line["quote"] else ""
        printed.append(f"  - {line['finding']}{quote}")
    # The prompt is a Semantic Kernel template: ``{{`` opens a block in it.
    return "\n".join(printed).replace("{{", "{ {")


#: The readings being made, by state: two acts of one report run side by side,
#: and the second one waits for the first one's reading.
_RUNNING: Dict[int, "asyncio.Future[Dict[str, Any]]"] = {}


async def _reading_of(
    state: Any, document: str, build_ask: Callable[[], Optional[LlmCallable]]
) -> Dict[str, Any]:
    record = getattr(state, "document_reading", None)
    if record:
        return record
    key = id(state)

    async def _make() -> Dict[str, Any]:
        try:
            made = await read_document(document, build_ask())
            state.document_reading = made
        finally:
            _RUNNING.pop(key, None)
        logger.info(
            "document reading: status=%s lines=%d dropped=%d calls=%d",
            made["status"],
            len(made["lines"]),
            made["dropped"],
            made["calls"],
        )
        return made

    if key not in _RUNNING:
        _RUNNING[key] = asyncio.ensure_future(_make())
    # Shielded: an act stopped by its budget does not take the reading of the
    # other acts away with it.
    return await asyncio.shield(_RUNNING[key])


async def act_prompt(
    state: Any,
    prompt: str,
    build_ask: Callable[[], Optional[LlmCallable]],
) -> str:
    """The prompt an act sends: as built, or with the reading appended.

    ``build_ask`` builds the reading's own caller, only when the arm runs. An
    armed run whose state holds no document raises: a report written without
    it would be read as the arm's result. A reading that failed leaves the
    prompt as built, and the state's record says so.
    """
    if not acts_read_armed(state):
        return prompt
    document = (getattr(state, "raw_text", "") or "").strip()
    if not document:
        raise ValueError("acts_read=reading, and the state holds no document")
    block = reading_block(await _reading_of(state, document, build_ask), document)
    return f"{prompt}\n\n{block}" if block else prompt
