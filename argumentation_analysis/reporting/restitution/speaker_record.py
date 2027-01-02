"""#3082 — the speaker as ONE record with its provenance, shared by Acts I, II and III.

The #3073 split, for the speaker. The speaker has the same two producers the
arena had: ``state.source_metadata`` (the corpus side — the run recorded it,
so it is a documented fact) and the stakes extractor's ``stakeholders``
entries whose ``role`` reads ``speaker`` (a reading of the text — an LLM
inference). Before this module the acts read them inconsistently: Acte I
printed the stakeholder line with no naming contract, Acte II carried neither
producer nor rule, Acte III bound naming to the MÉTADONNÉES block alone — and
when that block was empty, its instruction (« DIS-LE et n'en nomme aucun »)
read as a rule to copy, so the render could hand the reader the instruction
itself instead of a sentence.

This module resolves the two producers into a single record and renders the
one line every act quotes, so the three agree **by construction**: same
value, same provenance tag, from a single formatter. A documented speaker
beats an inferred one; a speaker recorded as ``unknown`` documents nothing;
nothing anywhere → said absent, with the sentence the reader receives — never
invented, and never the rule that produces the sentence.

#3572 — the two producers can DISAGREE, and the record said one voice. On the
c26 panel one document's metadata records a name its text never uses, while
the stakes extractor's reading — a text whose own line tags say the same —
names another. The record kept the documented name and dropped the other: the
writer held one name the text contradicted, resolved the conflict itself, and
wrote the absent case's sentence over a documented record. The record now
carries every producer's voice with its provenance (a documented speaker still
beats an inferred one — it no longer erases it), the line says when it holds
two names, and the naming rule is a function of the record: the absent case's
sentence reaches the writer only when the record is absent, and a line with
two names has its own branch. No line tells the writer to trust the metadata.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, FrozenSet, Optional, Tuple

from argumentation_analysis.core.document_voices import (
    EXCHANGE,
    SAID_BY,
    document_voices,
    spoken_name,
)

from .arena_record import (
    PROVENANCE_INFERRED,
    PROVENANCE_METADATA,
    _NOT_DOCUMENTED,
    _cap,
    _documents,
    checked_quotes,
)

# The metadata keys that document a speaker. ``speaker`` is the political
# vocabulary's own field — ``stakes_extractor`` reads
# ``source_metadata.get("speaker", "unknown")`` and the #2845 witness builds
# its recorded-speaker states from ``speaker``; ``orateur``/``locuteur`` are
# the French spellings a corpus may carry.
_SPEAKER_METADATA_KEYS = ("speaker", "orateur", "locuteur")

# The stakeholder roles that make an entry a speaker reading of the text
# (``stakes_extractor``'s own vocabulary is speaker/opponent/audience/
# authority/institution/group — everything else is another party).
_SPEAKER_ROLES = frozenset({"speaker", "locuteur", "orateur", "narrator"})

# #3390 — the roles that make a stakeholder a SECOND VOICE for the #2845
# caution: someone who SPEAKS in the document (the opponent the speaker
# answers, another narrator). ``audience`` is deliberately absent: an
# interjection from the public is not the document's second voice, and the
# measured panel document (one speaker, heckler lines) drew the caution
# twice on an attribution that was correct — the doubt must name a real
# second speaker or stay silent.
_SECOND_VOICE_ROLES = frozenset(
    {"speaker", "locuteur", "orateur", "narrator", "opponent", "interlocuteur"}
)

# #2845, travelling with the record: on a two-voice document (a reply), the
# only person the text names can be the interlocutor the speaker answers —
# an inferred orator can be the wrong one, and the reader must be told so
# wherever the inference is quoted.
_TWO_VOICE_CAUTION = (
    "prudence #2845 : sur un document à deux voix, l'orateur inféré peut "
    "être le mauvais"
)

_LABEL_METADATA = "métadonnée enregistrée"
# #4322 — the recorded name, stated. The narrative synthesis receives this line
# with no rule on how to say it, and wrote « X (provenance : métadonnée
# enregistrée) » to the reader in five reports of nine: a name that is
# recorded and that nothing disputes carries no label.
# #3556 — copied into the report by the writers: no stage of ours is named.
_LABEL_INFERRED = "INFÉRÉE du texte"

# #3572 — what the line says when the producers do not name the same
# speaker. NOT the #2845 « deux voix » (a document where two parties speak):
# here ONE speaker has more than one name, and the naming rule binds its
# conflict branch to this marker — the writer reads it off the line.
_TWO_NAMES = "DEUX NOMS"

# #3556 — what the line says of a name the document gives to a character of
# the work: the words are the character's, the work is the recorded speaker's.
_CHARACTERS = "PERSONNAGE que le document fait parler"

# #4435 — what the line says when the document marks who says each line (a
# play, a debate): every voice, by its number of turns, and not the one name a
# reading kept. Measured on the play of the panel: the line named one character
# out of sixteen, and seven sentences of nine reports presented that one as
# the only person who speaks.
_VOICES = "VOIX que le document fait parler, de la plus présente à la moins présente"
_CHARACTER_VOICES = (
    "PERSONNAGES que le document fait parler, du plus présent au moins présent"
)
_VOICES_SHOWN = 8

# #3572 — how many of the producers' other names the line lists before it
# counts the rest. Measured: 6 on the c25 state of one document (a play whose
# reading names its characters); the line is quoted by four prompts.
_OTHER_NAMES_SHOWN = 6

# The naming contract every act carries — no act names the speaker outside
# the record, and each act receives it through ``speaker_naming_rule`` for
# the record it quotes. ``SPEAKER_NAMING_RULE`` is the contract of the ABSENT
# record: its absent case hands the writer the exact sentence a reader can
# receive; the rule that produces the sentence never reaches the reader as an
# instruction.
_RULE_HEAD = (
    "- LE LOCUTEUR SE NOMME UNIQUEMENT D'APRÈS LA LIGNE LOCUTEUR ci-dessus :\n"
    "  un nom sans autre mention → nomme-le, sans dire d'où vient ce nom ;\n"
    "  « INFÉRÉE du texte » → nomme-le en disant l'inférence (« le texte\n"
    "  présente le locuteur comme … », avec la prudence deux-voix de la\n"
    "  ligne)"
)
_ABSENT_CASE = (
    " ; « non documenté » → n'invente aucun nom et écris au lecteur, tel quel :\n"
    "  « la métadonnée n'enregistre pas de locuteur et la lecture n'en identifie aucun »\n"
    "  — la phrase dit ce qui a été mesuré, jamais ce que la source documente.\n"
    "  Le lecteur reçoit cette phrase — jamais la règle qui la produit."
)
# #3572 — the branch the conflict lacked. It hands the writer the form of the
# sentence, as the absent case does; the names come from the line.
_CONFLICT_CASE = (
    " ;\n"
    f"  « {_TWO_NAMES} » (la ligne donne au locuteur plus d'un nom : la\n"
    "  métadonnée et la lecture du texte ne nomment pas la même personne) →\n"
    "  nomme-les TOUS, chacun avec sa provenance, sur le modèle « la\n"
    "  métadonnée enregistre … comme locuteur ; la lecture du texte, elle,\n"
    "  nomme … » — un locuteur EST enregistré : n'écris jamais qu'il n'y en a pas."
)
SPEAKER_NAMING_RULE = _RULE_HEAD + _ABSENT_CASE
#: A record with one voice: the two branches above, and nothing else — the
#: absent case's sentence is not the writer's to copy here (#3572).
_RULE_NAMED = _RULE_HEAD + "."
#: A record with two names: the two branches, and the conflict's.
_RULE_CONFLICT = _RULE_HEAD + _CONFLICT_CASE


@dataclass(frozen=True)
class SpeakerVoice:
    """One producer's name for the speaker, and where it came from."""

    value: str
    provenance: str  # PROVENANCE_METADATA | PROVENANCE_INFERRED
    source_key: str


@dataclass
class SpeakerRecord:
    """The speaker with its provenance — the single container every act reads.

    ``source_key`` names where the value came from (``source_metadata.speaker``,
    ``stakes_and_stakeholders.stakeholders``); empty on an absent record.
    ``second_voice`` (#3390) is True when the stakeholders carry another
    SPEAKING party (an opponent, a second narrator): the #2845 caution is
    printed only then — an audience interjection is not a second voice.
    ``other_voices`` (#3572) are the producers' names that differ from
    ``value``: the record keeps them, each with its provenance, instead of
    letting the writer resolve the disagreement itself.
    """

    value: str = ""
    provenance: str = ""  # PROVENANCE_METADATA | PROVENANCE_INFERRED | ""
    source_key: str = ""
    second_voice: bool = False
    other_voices: Tuple[SpeakerVoice, ...] = ()
    # #3556 — what the document check located, when it ran: the passage where
    # the document itself names the speaker, and the names it gives to
    # characters of the work (they leave ``other_voices``: a character is not a
    # second name of the speaker).
    document_quote: str = ""
    characters: Tuple[str, ...] = ()
    # #4435 — the voices the document itself marks, the most present first,
    # and its text, which the acts read again to give each passage they quote
    # to its voice. Both empty on a document that marks no voices.
    voices: Tuple[str, ...] = ()
    document: str = field(default="", repr=False, compare=False)


def _second_voice_in(stakes: Any, speaker_value: str) -> bool:
    """#3390 — another stakeholder who SPEAKS (an opponent, a second narrator).

    An ``audience`` entry never counts: an interjection from the public is
    not the document's second voice, and the #2845 caution fired twice on a
    correct attribution for exactly that reason (measured, v1 panel cycle 0).
    The speaker's own entry does not count against itself (same name,
    case-insensitive).
    """
    if not isinstance(stakes, dict):
        return False
    folded_speaker = speaker_value.strip().lower()
    for sh in stakes.get("stakeholders", []) or []:
        if not isinstance(sh, dict):
            continue
        role = str(sh.get("role", "") or "").strip().lower()
        if role not in _SECOND_VOICE_ROLES:
            continue
        name = str(sh.get("name", "") or "").strip()
        if _documents(name) and name.strip().lower() != folded_speaker:
            return True
    return False


def _name_tokens(name: str) -> FrozenSet[str]:
    """A designation's words — lower-cased, unaccented.

    The atoms two designations are compared on: the corpus's ``speaker``
    field and the extractor's name are written by different producers, in
    different registers.
    """
    unaccented = "".join(
        ch for ch in unicodedata.normalize("NFD", name) if not unicodedata.combining(ch)
    )
    return frozenset(re.findall(r"\w+", unaccented.lower()))


def _same_speaker(first: str, second: str) -> bool:
    """#3572 — two designations of ONE speaker, or two speakers?

    The corpus records a short designation, the stakes extractor a full name:
    measured on the recorded c25 and c26 states, several documents carry a
    surname beside the full name of the same person — one speaker, two
    designations, not a disagreement. Same speaker when one designation's
    words are all in the other's.

    The limit, named: two people whose designations nest (a mononym inside
    another's full name, a shared surname) read as one — and the record then
    behaves as it did before this fix (the documented name, the other
    dropped). The opposite error is not possible: two names that share no
    word are never one.
    """
    first_tokens, second_tokens = _name_tokens(first), _name_tokens(second)
    if not first_tokens or not second_tokens:
        return first.strip().lower() == second.strip().lower()
    return first_tokens <= second_tokens or second_tokens <= first_tokens


def _speaker_readings(stakes: Any) -> list[SpeakerVoice]:
    """#3572 — every name the stakes extractor's speaker entries carry.

    In the extractor's order, a name kept once: two designations of the same
    person are one voice, not two. The record used to stop at the first; the
    c25 state of one document carried six ``speaker`` entries under six
    different names.
    """
    readings: list[SpeakerVoice] = []
    if isinstance(stakes, dict):
        for sh in stakes.get("stakeholders", []) or []:
            if not isinstance(sh, dict):
                continue
            role = str(sh.get("role", "") or "").strip().lower()
            if role not in _SPEAKER_ROLES:
                continue
            name = str(sh.get("name", "") or "").strip()
            if not _documents(name):
                continue
            if any(_same_speaker(name, kept.value) for kept in readings):
                continue
            readings.append(
                SpeakerVoice(
                    value=_cap(name),
                    provenance=PROVENANCE_INFERRED,
                    source_key="stakes_and_stakeholders.stakeholders",
                )
            )
    return readings


def build_speaker_record(state: Any) -> SpeakerRecord:
    """Resolve the state's speaker producers into one record (no LLM).

    Metadata first: when the corpus documents the speaker, that is the record
    — the producer's own note travels in ``source_key``. Otherwise the stakes
    extractor's first speaker stakeholder is the record, labelled as the
    inference it is. Neither producer documents anything → empty record, said
    absent.

    #3572 — the producers' OTHER names are not dropped: each one that differs
    from the record's value travels in ``other_voices``, with its provenance.
    A documented speaker beats an inferred one; it no longer erases it.
    """
    metadata = getattr(state, "source_metadata", {}) or {}
    stakes = getattr(state, "stakes_and_stakeholders", {}) or {}
    voices = tuple(spoken_name(label) for label, _turns in document_voices(state))
    document = str(getattr(state, "raw_text", "") or "") if voices else ""
    recorded: Optional[SpeakerVoice] = None
    if isinstance(metadata, dict):
        for key in _SPEAKER_METADATA_KEYS:
            value = str(metadata.get(key, "") or "").strip()
            if _documents(value):
                recorded = SpeakerVoice(
                    value=_cap(value),
                    provenance=PROVENANCE_METADATA,
                    source_key=f"source_metadata.{key}",
                )
                break
    readings = _speaker_readings(stakes)
    if recorded is None:
        if not readings:
            return SpeakerRecord(voices=voices, document=document)
        recorded, readings = readings[0], readings[1:]
    others = [v for v in readings if not _same_speaker(v.value, recorded.value)]
    played = {
        entry.get("name")
        for entry in checked_quotes(state, "names")
        if entry.get("is") == "character"
    }
    return SpeakerRecord(
        value=recorded.value,
        provenance=recorded.provenance,
        source_key=recorded.source_key,
        second_voice=_second_voice_in(stakes, recorded.value),
        other_voices=tuple(v for v in others if v.value not in played),
        characters=tuple(v.value for v in others if v.value in played),
        document_quote=next(
            (
                entry["quote"]
                for entry in checked_quotes(state, "speaker")
                if entry.get("name") == recorded.value
            ),
            "",
        ),
        voices=voices,
        document=document,
    )


#: #3747 — the words a label uses for the text's own voice without naming
#: anybody (« l'auteur », "the speaker"), and the small words around them.
_OWN_VOICE_WORDS = frozenset(
    {"auteur", "locuteur", "orateur", "narrateur", "texte", "discours"}
    | {"author", "speaker", "orator", "narrator", "text", "speech", "document"}
)
_OWN_VOICE_LINKS = frozenset({"l", "le", "la", "ce", "d", "du", "de", "the", "of"})


def designates_the_speaker(label: str, state: Any) -> bool:
    """#3747 — does ``label`` designate the analysed text's own speaker?

    Two ways to do it: the text's own voice said without a name (« l'auteur
    du texte »), or a name whose words are all in the speaker's
    (:func:`build_speaker_record`, and the extractor's fuller designation of
    that same person). One direction only, unlike :func:`_same_speaker`: « les
    partisans de X » holds the speaker's name and designates somebody else.
    A character is not the speaker of a play whose author is recorded: only
    the record's own voice is read, never ``other_voices``.
    """
    words = _name_tokens(label)
    if words & _OWN_VOICE_WORDS and words <= _OWN_VOICE_WORDS | _OWN_VOICE_LINKS:
        return True
    speaker = build_speaker_record(state).value
    if not words or not speaker:
        return False
    names = [speaker] + [
        voice.value
        for voice in _speaker_readings(getattr(state, "stakes_and_stakeholders", None))
        if _same_speaker(voice.value, speaker)
    ]
    return any(words <= _name_tokens(name) for name in names)


def _other_voices_clause(voices: Tuple[SpeakerVoice, ...]) -> str:
    """The producers' other names, said with their provenance class (#3311:
    the writer reads the class, never the dotted path), one clause per
    producer."""
    by_provenance: dict[str, list[str]] = {}
    for voice in voices:
        by_provenance.setdefault(voice.provenance, []).append(voice.value)
    clauses = []
    for provenance, names in by_provenance.items():
        shown = ", ".join(names[:_OTHER_NAMES_SHOWN])
        if len(names) > _OTHER_NAMES_SHOWN:
            shown += f" (+{len(names) - _OTHER_NAMES_SHOWN} autres)"
        if provenance == PROVENANCE_METADATA:
            clauses.append(
                f"la métadonnée en enregistre {'un autre' if len(names) == 1 else 'd’autres'} : "
                f"{shown} (provenance : {_LABEL_METADATA})"
            )
        else:
            clauses.append(
                "la lecture du texte en nomme "
                f"{'un autre' if len(names) == 1 else 'd’autres'} : {shown} "
                f"(provenance : {_LABEL_INFERRED})"
            )
    return " ; ".join(clauses)


def _voices_clause(record: SpeakerRecord) -> str:
    """#4435 — the voices the document marks, else the characters a reading
    named (#3556), else nothing."""
    if record.voices:
        shown = ", ".join(record.voices[:_VOICES_SHOWN])
        if len(record.voices) > _VOICES_SHOWN:
            shown += " et d'autres, moins présents"
        return f" ; {_CHARACTER_VOICES if record.characters else _VOICES} : {shown}"
    if record.characters:
        return f" ; {_CHARACTERS} : " + ", ".join(
            record.characters[:_OTHER_NAMES_SHOWN]
        )
    return ""


def format_speaker_line(record: SpeakerRecord) -> str:
    """The ONE line every act renders — same value, same tag, by construction.

    #3572 — when the producers disagree, the line says so and carries each
    name: the marker ``DEUX NOMS`` is what the naming rule's conflict branch
    binds to.
    """
    if not record.value:
        return (
            "Locuteur : (non documenté — ni en métadonnée, ni inféré du texte)"
            f"{_voices_clause(record)}"
        )
    if record.document_quote:
        head = (
            f"Locuteur : {record.value} (nommé par le document lui-même : "
            f"« {record.document_quote} »)"
        )
    elif record.provenance == PROVENANCE_METADATA:
        # #3311 — the writer reads the provenance CLASS (enregistrée vs
        # inférée), never the internal dotted path that carried it;
        # ``source_key`` stays on the record for tests and debugging.
        head = f"Locuteur : {record.value}"
        if record.other_voices:
            head += f" (provenance : {_LABEL_METADATA})"
    else:
        # #3390 — the #2845 caution names a real second voice or stays silent:
        # an audience interjection is not one, and an unearned caution read as
        # doubt on a correct attribution.
        caution = f" ; {_TWO_VOICE_CAUTION}" if record.second_voice else ""
        head = (
            f"Locuteur : {record.value} "
            f"(provenance : {_LABEL_INFERRED}{caution})"
        )
    head += _voices_clause(record)
    if not record.other_voices:
        return head
    others = _other_voices_clause(record.other_voices)
    return f"{head} ; {_TWO_NAMES} — {others}"


def _voices_rule(record: SpeakerRecord) -> str:
    """#4435 — the rule of a document that marks who says each line."""
    if not record.voices:
        return ""
    return (
        "\n- QUI DIT QUOI : ce document marque qui parle. Un passage suivi de\n"
        f"  « ({SAID_BY} …) » est la parole de cette voix : donne-le à elle,\n"
        "  jamais à une autre, ni au document entier. Un passage sans cette\n"
        "  mention n'a pas de voix connue : ne lui en prête aucune. Un passage\n"
        f"  marqué « ({EXCHANGE} …) » fait parler plusieurs voix : ne le donne\n"
        "  à aucune d'elles seule. N'écris jamais que le document ne fait parler\n"
        "  qu'une personne."
    )


def speaker_naming_rule(record: SpeakerRecord) -> str:
    """The naming contract, for the record an act quotes (#3572).

    Three records, three contracts — each a subtraction before an addition:

    - **absent** — the full rule, absent case included: the sentence is
      written for this record, and only for it;
    - **one voice** — the same rule without the absent case. On a documented
      record that branch was dead text the writer could copy, and the c26
      act copied it;
    - **two names** — one voice's contract, and the conflict's branch: the
      record holds a disagreement, and nothing else says what to write.
    """
    if not record.value:
        return SPEAKER_NAMING_RULE + _voices_rule(record)
    if record.other_voices:
        rule = _RULE_CONFLICT
    else:
        rule = _RULE_NAMED
    if record.document_quote:
        rule += (
            "\n  « nommé par le document lui-même » → nomme-le comme un fait "
            "du document, sans réserve."
        )
    if record.characters:
        named = _CHARACTER_VOICES.split(",")[0] if record.voices else _CHARACTERS
        rule += (
            f"\n  « {named} » → dis-le comme un fait du document : les "
            "paroles\n  sont celles du personnage, l'œuvre est celle du "
            "locuteur enregistré."
        )
    return rule + _voices_rule(record)
