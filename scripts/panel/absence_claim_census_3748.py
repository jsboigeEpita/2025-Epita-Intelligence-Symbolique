#!/usr/bin/env python3
"""#3748 (slice 3) — the absence sentences the three acts write.

An act sentence saying the document does not name, address, support or say
something is a claim about the document. The census of 20/12 found ten of them
that the analysis's own record contradicts. No code decides that: the absent
objects are common nouns (a list, a date, a source), and a literal-entity check
decided none of 271. So this instrument does not decide it either. It finds the
sentences, files each one by class, and writes each claim next to the record
entries a reader checks it against.

Reads recorded states, makes no LLM call. Prints counts only; the sentences go
to a gitignored rows file.

Classes, tried in this order (the first that applies wins):

- ``caveat``    the only negation is a not-verified label;
- ``template``  the same sentence in three documents or more: code wrote it;
- ``metadata``  about a recorded field (not filled in, metadata);
- ``relayed``   an objection or a statement the act reports, not a claim of
  its own;
- ``analysis``  about our own reading (the detector, the solver, « nous »):
  of the two, our reading or the document, the last one named before the
  negation is ours;
- ``unanchored`` names neither the document nor its voice, and no listed object
  (source, list, date…) is the thing said absent;
- ``support``   only the support is said absent (proof, source, justification);
- ``content``   the document is said to lack something.

``support`` and ``content`` together are the claims a reader checks. An
``unanchored`` sentence goes to the rows file too.

The pattern lists were written from the description of the 20/12 census, then
tightened after reading samples of the first counts and the misses on the ten
instances it had found contradicted: a recall measured on those ten is not an
independent one. Limits: a claim put without a negation word, an absence noun or a
silence verb is not found; a claim about our reading whose subject follows the
negation is filed ``content``; quoted spans are not read, so a negation inside a
quote of the document never counts.

Label: ``_common.doc_labels`` (#3910) — ``d<N>`` is the document's position in
the panel file when ``--panel-file`` is given or the cycle recorded one, ``s<N>``
sorted state-file order otherwise. The ``labels:`` line names the panel file.

Usage::

    python scripts/panel/absence_claim_census_3748.py <states-dir> [...]
        [--panel-file PANEL] [--rows-out ROWS.jsonl]

Exit codes: ``0`` the census was read; ``2`` no state was loaded, or an input or
the output path was refused — no measure, not a zero.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Sequence, Set, Tuple

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.panel._common import (  # noqa: E402
    ACTS,
    RESULTS_ROOT,
    OutputRefused,
    docs_in,
    ensure_gitignored,
    labelled,
    labels_note,
    load_state,
    render_provenance,
    resolve_panel,
)

from argumentation_analysis.agents.core.quality.passage import (  # noqa: E402
    split_sentences,
)

EXIT_OK, EXIT_NO_MEASURE = 0, 2
DEFAULT_ROWS = RESULTS_ROOT / "absence_claim_census_3748.jsonl"

CLASSES = (
    "caveat",
    "template",
    "metadata",
    "relayed",
    "analysis",
    "unanchored",
    "support",
    "content",
)
CLAIM_CLASSES = ("support", "content")
#: A sentence repeated in this many documents was written by code, not read.
TEMPLATE_DOCUMENTS = 3

# ---------------------------------------------------------------------------
# The pattern lists
# ---------------------------------------------------------------------------

_QUOTED = re.compile(r"«[^»]*»|“[^”]*”|\"[^\"]*\"")
#: Negation words that deny nothing: « sans doute », « pas seulement », and the
#: restrictive « ne … que » when no other negation word follows.
_IDIOMS = re.compile(
    r"\bsans (?:doute|cesse)\b"
    r"|\b(?:non|pas) (?:seulement|uniquement)\b"
    r"|(?:\bne\b|\bn')"
    r"(?=[^.;:]{0,60}?\bqu(?:e\b|'))"
    r"(?![^.;:]{0,60}?\b(?:pas|jamais|aucune?|rien|ni)\b)"
)
_CAVEAT = re.compile(
    r"\b(?:non[- ](?:vérifiée?s?|sourcée?s?|vérifiables?|établie?s?)"
    r"|(?:pas|jamais) (?:été )?vérifiée?s?"
    r"|sans (?:être )?(?:une? )?(?:citation |donnée |vérification )?vérifiée?s?"
    r"|(?:pas|sans) (?:une? )?(?:donnée|citation|vérité) vérifiée"
    r"|sans citation retrouvée|savoir du modèle|à vérifier)\b"
)
_METADATA = re.compile(
    r"\bmétadonnées?\b|\b(?:non|pas) (?:renseignée?s?|consignée?s?)\b"
)
_RELAYED = re.compile(
    r"\bobjections?\b|\bcontre-arguments?\b|\bgénérateurs?\b"
    r"|\bon pourrait (?:objecter|répondre|opposer|rétorquer)\b"
    r"|\b(?:lecteur|contradicteur|opposant)s? (?:pourrait|pourraient)\b"
)
#: What our own reading is made of: a negation it is the subject of says
#: something about the analysis, not about the document.
_ANALYSIS_ACTOR = re.compile(
    r"\bdétecteurs?\b|\bdétections?\b|\bextracteur\b|\bsolveurs?\b|\bmoteur\b"
    r"|\banalyses?\b|\bnous\b|\bnotre\b|\bnos\b|\bunités\b|\bsur ce run\b"
    r"|\bunité (?:examinée|analysée)\b|\binstruments?\b|\bformalisation\b"
    r"|\bgraphes?\b|\bgrille\b|\bencodages?\b|\baxes? formels?\b|\btweety\b"
    r"|\bdung\b|\bl'examen\b|\bla théorie\b|\bles? tests?\b|\bcalcul\b"
    r"|\bverdicts?\b|\bcontrôles?\b|\bvérification\b|\bcohérence formelle\b"
    r"|\blogique (?:propositionnelle|modale|du premier ordre)\b"
    r"|\brevue de couverture\b|\blecture du modèle\b|\bhistorien\b"
    r"|\bcondorcet\b|\bborda\b|\bscrutin\b|\bméthode de vote\b"
    r"|\bgouvernance\b|\bdimensions? non évaluées?\b"
    r"|\blentilles?\b|\bfenêtres?\b|\bformules\b|\blu(?:e|s|es)? en entier\b"
    r"|\ba alimenté\b|\bcadre d'argumentation\b|\bcouverture\b|\bpondération\b"
    r"|\bsophismes?\b|\bcontradictions?\b|\braisonneur\b|\bpipeline\b"
    r"|\btests? de cohérence\b|\binconsistance\b|\bvertus\b|\blectures? formelles?\b"
)
#: « la lecture » is ours only as the subject of the negation itself: « la
#: lecture montre … des chiffres sans source » is a claim about the figures.
_OUR_READING_DENIES = re.compile(
    r"\b(?:la|cette|notre) lecture (?:ne\b|n')"
    r"|\baucune? (?:axe|lecture|détecteur|vérification|traduction)\b"
    r"|\b(?:n'a|n'ont) pas abouti\b"
)
#: A negation inside what someone is said to say belongs to them, not to us.
_REPORTED = re.compile(
    r"\b(?:soutient|soutiennent|affirme|affirment|répond|objecte|rétorque"
    r"|prétend|estime)(?:\s+\w+){0,2}?\s+(?:que\b|qu')"
)
#: The document and its voice.
_DOCUMENT_VOICE = re.compile(
    r"\b(?:texte|discours|document|orat(?:eur|rice)|locut(?:eur|rice)"
    r"|aut(?:eur|rice)|passage|allocution|intervention|débat"
    r"|débat(?:teur|trice)|transcription|vidéo|tribune|article)s?\b"
    #: « extrait » the noun, not « les arguments extraits »; « propos » the
    #: noun, not « à propos de ».
    r"|(?:\bl'|\b(?:le|cet|un|les|des|ces) )extraits?\b|(?<!à )\bpropos\b"
)
#: A denial that something is named at all: about the document without naming it.
_UNNAMED = re.compile(
    r"\b(?:ne|n')[^.;:]{0,20}?\b(?:pas|jamais) (?:été )?(?:nommé|précisé"
    r"|identifié|mentionné|cité|indiqué|expliqué|dit)\w*"
)

_NEGATORS = frozenset({"ne", "n'", "pas", "jamais", "aucun", "aucune", "rien", "ni"})
#: Tokens a negation word may be ahead of the verb it denies, and behind it.
#: A « que » between the two puts the negation in another proposition.
NEGATION_REACH, NEGATION_TRAIL = 8, 3
_CLAUSE_BREAK = re.compile(r"[.;:!?…—–]|\bmais\b|\bcar\b")
_TOKEN = re.compile(r"n'(?=\w)|\w+(?:-\w+)*")

_PARTICIPLE = r"(?:e|é|és|ée|ées|ent|er|ant)"
#: Naming, addressing and saying: a denial of one of these is a claim about
#: what the document holds.
_CONTENT_VERB = re.compile(
    r"(?:nomm\w*|énum[eé]r\w*|énumèr\w*|désign\w*|identifi\w*|mentionn\w*|indiqu\w*|spécifi\w*"
    r"|précis" + _PARTICIPLE + r"|cite|citent|cité\w*|citer|citant|citait"
    r"|daté\w*|dater|chiffr" + _PARTICIPLE + r"|quantifi\w*|détaill\w*"
    r"|abord\w*|répond\w*|traite\w*|traité\w*|traiter|envisag\w*|discut\w*"
    r"|examin\w*|évoqu\w*|parle\w*|parlé|parler|réfut\w*|anticip\w*"
    r"|considèr\w*|considér\w*|affront\w*|confront\w*|expliqu\w*|illustr\w*"
    r"|dit|dits|dite|dites|dire|disent|disait|affirm\w*|déclar\w*|énonc\w*"
    r"|explicit\w*|formul\w*|donn" + _PARTICIPLE + r"|fourni\w*|offr\w*"
    r"|apport\w*|présent" + _PARTICIPLE + r"|avanc\w*|propos" + _PARTICIPLE + r""
    r"|montr\w*|annonc\w*|livr\w*|produi\w*)\Z"
)
#: Supporting: a denial of one of these says the document's support is missing.
_SUPPORT_VERB = re.compile(
    r"(?:étaie\w*|étay\w*|appuie\w*|appuy\w*|fonde\w*|fondé\w*|fonder"
    r"|justifi\w*|prouv\w*|démontr\w*|documenté\w*|documenter"
    r"|sourc(?:é|és|ée|ées|er)|argument(?:é|ée|és|ées|er)|corrobor\w*"
    r"|vérifi\w*|motivé\w*|établi\w*|tranch\w*)\Z"
)

_SUPPORT_NOUNS = (
    "preuve|source|justification|démonstration|fondement|étai|appui"
    "|référence|argument"
)
_CONTENT_NOUNS = (
    "chiffre|date|liste|exemple|nom|précision|explication|citation|contexte"
    "|donnée|mention|détail|indication|mesure|calcul|élément|critère"
    "|définition|acteur|responsable|cible|alternative|réponse|contrepartie"
    "|nuance|distinction|comparaison"
)
_ABSENCE_NOUN = re.compile(
    r"\b(?:sans|aucune?|pas (?:de |d')|ni|absence (?:de |d')|manque (?:de |d')"
    r"|défaut (?:de |d'))\s*"
    r"(?:(?:la|le|les|un|une|des|de|moindre|seul|seule) |l'|d')*"
    rf"(?:(?P<support>{_SUPPORT_NOUNS})|(?P<content>{_CONTENT_NOUNS}))s?\b"
)
_SILENCE = re.compile(
    r"\b(?:tait|taisent|passe(?:nt)? sous silence|élud\w*|omet\w*|omission\w*"
    r"|silence sur|muets? sur|muettes? sur|esquiv\w*|ignor(?:e|ent|é|ée)"
    r"|laisse\w* (?:dans l'ombre|en suspens)"
    r"|absen(?:t|te|ts|tes|ce)|inexpliquée?s?|indéfinie?s?|inexistante?s?"
    r"|non[- ](?:nommé|précisé|identifié|mentionné|cité|chiffré|daté|détaillé"
    r"|expliqué|justifié|étayé|démontré|prouvé|défini|spécifié|dit)\w*)\b"
)
_NEITHER = re.compile(r"\bni\b[^.;:]{1,80}?\bni\b")
_ENGLISH = re.compile(
    r"\b(?:does not|doesn't|do not|never|no|without|fails? to|lacks?|omits?)\b"
    r"[^.;:]{0,40}?\b(?:nam|mention|address|support|say|said|give|provid|cit"
    r"|specif|explain|prov|evidenc|sourc|list|figure|dat)\w*"
)


def read_form(sentence: str) -> str:
    """The sentence as the patterns read it: lower case, one apostrophe, no
    quoted span, no markdown emphasis."""
    text = sentence.replace("’", "'").replace("ʼ", "'").lower()
    text = _QUOTED.sub(" ", text)
    return re.sub(r"[*_`]+", "", text)


def _reaches(tokens: Sequence[str], negator: int, verb: int) -> bool:
    if negator > verb:
        return negator - verb <= NEGATION_TRAIL
    between = tokens[negator:verb]
    return verb - negator <= NEGATION_REACH and not {"que", "qu"} & set(between)


def _negated_verbs(text: str) -> Iterator[str]:
    """``support`` or ``content`` for each verb a negation word reaches."""
    for clause in _CLAUSE_BREAK.split(text):
        tokens = _TOKEN.findall(clause)
        negated = [i for i, token in enumerate(tokens) if token in _NEGATORS]
        for i, token in enumerate(tokens):
            if not any(_reaches(tokens, n, i) for n in negated):
                continue
            if _SUPPORT_VERB.match(token):
                yield "support"
            elif _CONTENT_VERB.match(token):
                yield "content"


def _without_idioms(text: str) -> str:
    return _IDIOMS.sub(" ", _CAVEAT.sub(" ", text))


def absence_kinds(text: str) -> Set[str]:
    """What the sentence says is absent: ``support``, ``content``, both or none.

    ``text`` is a :func:`read_form`.
    """
    stripped = _without_idioms(text)
    kinds = set(_negated_verbs(stripped))
    for match in _ABSENCE_NOUN.finditer(stripped):
        kinds.add("support" if match.group("support") else "content")
    if _SILENCE.search(stripped) or _ENGLISH.search(stripped):
        kinds.add("content")
    if _NEITHER.search(stripped) and not kinds:
        kinds.add("content")
    return kinds


def _first_negation(text: str) -> int:
    found = re.search(
        r"\bne\b|\bn'|\b(?:pas|jamais|aucune?|rien|ni|sans|absence)\b", text
    )
    return found.start() if found else len(text)


def _is_our_reading(text: str) -> bool:
    """Whether the negation speaks of our reading rather than of the document."""
    if _OUR_READING_DENIES.search(text):
        return True
    stripped = _without_idioms(text)
    before = stripped[: _first_negation(stripped)]
    ours = [m.start() for m in _ANALYSIS_ACTOR.finditer(before)]
    theirs = [m.start() for m in _DOCUMENT_VOICE.finditer(before)]
    return bool(ours) and max(ours) > max(theirs, default=-1)


def _is_reported(text: str) -> bool:
    """Whether the first negation sits inside what someone is said to say."""
    stripped = _without_idioms(text)
    said = _REPORTED.search(stripped)
    return said is not None and said.end() <= _first_negation(stripped)


def _is_anchored(text: str) -> bool:
    """Whether the sentence says something of the document: it names it, it
    denies a naming, or the thing absent is a listed object."""
    return bool(
        _DOCUMENT_VOICE.search(text)
        or _UNNAMED.search(text)
        or _ABSENCE_NOUN.search(_without_idioms(text))
    )


def classify(sentence: str, is_template: bool = False) -> str | None:
    """The class of one sentence, or ``None`` when it states no absence."""
    text = read_form(sentence)
    kinds = absence_kinds(text)
    if not kinds:
        return "caveat" if _CAVEAT.search(text) else None
    if is_template:
        return "template"
    if _METADATA.search(text):
        return "metadata"
    if _RELAYED.search(text) or _is_reported(text):
        return "relayed"
    if _is_our_reading(text):
        return "analysis"
    if not _is_anchored(text):
        return "unanchored"
    return "content" if "content" in kinds else "support"


# ---------------------------------------------------------------------------
# Sentences of an act
# ---------------------------------------------------------------------------

_LINE_LEAD = re.compile(r"^\s*(?:>+\s*)?(?:[-*+]\s+|\d+[.)]\s+)?")


def act_sentences(text: str) -> List[str]:
    """The sentences of an act: headings and table rules left out."""
    sentences: List[str] = []
    for line in str(text or "").splitlines():
        body = _LINE_LEAD.sub("", line).strip()
        if not body or body.startswith("#") or set(body) <= set("|-: "):
            continue
        sentences.extend(body[s:e].strip() for s, e in split_sentences(body))
    return sentences


def template_key(sentence: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\d+", "#", read_form(sentence))).strip()


# ---------------------------------------------------------------------------
# The record a reader checks a claim against
# ---------------------------------------------------------------------------

POOLS = (
    "identified_arguments",
    "extracts",
    "identified_fallacies",
    "counter_arguments",
    "stakes_and_stakeholders",
    "historical_context",
    "strategic_read",
    "defining_moves",
    "coverage_review",
)
_WORD = re.compile(r"[^\W\d_]{4,}")
_COMMON_WORDS = frozenset(
    "aussi autre avant avec cette comme dans donc elle elles entre être fait "
    "leur leurs mais même moins nous pour plus quand quel quelle sans ses sont "
    "sous tant tout toute tous très vers vous texte document discours jamais "
    "aucun aucune ainsi alors celui ceux chaque dont sein that this with from "
    "have they their there which would about".split()
)
_FIGURE = re.compile(
    r"\d|\b(?:deux|trois|quatre|cinq|six|sept|huit|neuf|dix|cent|mille|millions?"
    r"|milliards?|two|three|four|five|hundred|thousand|million|billion)\b"
)
WORD_CANDIDATES, LIST_CANDIDATES = 4, 6


@dataclass(frozen=True)
class Entry:
    where: str
    text: str

    @property
    def lists(self) -> bool:
        """An enumeration of three items or more, or a figure."""
        lowered = self.text.lower()
        enumerates = lowered.count(",") >= 2 and bool(
            re.search(r"\b(?:et|ou|and|or)\b", lowered)
        )
        return enumerates or bool(_FIGURE.search(lowered))


def _strings(value: Any, where: str) -> Iterator[Entry]:
    if isinstance(value, str):
        if len(value) >= 20:
            yield Entry(where, value)
    elif isinstance(value, Mapping):
        for key, item in value.items():
            yield from _strings(item, f"{where}/{key}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            yield from _strings(item, f"{where}/{index}")


def record_entries(state: Mapping[str, Any]) -> List[Entry]:
    entries: List[Entry] = []
    for pool in POOLS:
        entries.extend(_strings(state.get(pool), pool))
    raw = str(state.get("raw_text") or "")
    for n, (start, end) in enumerate(split_sentences(raw)):
        entries.append(Entry(f"source/{n}", raw[start:end]))
    return entries


def words(text: str) -> Set[str]:
    return set(_WORD.findall(text.lower())) - _COMMON_WORDS


def candidates(sentence: str, entries: Sequence[Entry]) -> List[Dict[str, Any]]:
    """The entries sharing the most words with the claim, then entries that
    enumerate or give figures — the absent « list » shares no word with it."""
    wanted = words(sentence)
    scored = sorted(
        ((len(wanted & words(e.text)), e) for e in entries),
        key=lambda pair: -pair[0],
    )
    near = [(n, e) for n, e in scored if n][:WORD_CANDIDATES]
    chosen = {e.where for _n, e in near}
    listing = [(n, e) for n, e in scored if e.lists and e.where not in chosen]
    return [
        {"where": e.where, "shared_words": n, "lists": e.lists, "text": e.text}
        for n, e in near + listing[:LIST_CANDIDATES]
    ]


# ---------------------------------------------------------------------------
# The census
# ---------------------------------------------------------------------------


def tag_of(directory: Path) -> str:
    directory = Path(directory).resolve()
    return directory.parent.name if directory.name == "states" else directory.name


@dataclass
class Reading:
    """One recorded state: its act sentences and its record."""

    tag: str
    label: str
    doc: str
    sentences: List[Tuple[str, str]]
    acts_written: int
    entries: List[Entry]


def read_states(
    directories: Sequence[Path], panel: Sequence[str] | None
) -> List[Reading]:
    readings: List[Reading] = []
    for directory in directories:
        named = [(doc, load_state(directory, doc)) for doc in docs_in(directory)]
        for label, doc, state in labelled(named, panel):
            sentences = [
                (act, sentence)
                for act in ACTS
                for sentence in act_sentences(state.get(act) or "")
            ]
            readings.append(
                Reading(
                    tag=tag_of(directory),
                    label=label,
                    doc=doc,
                    sentences=sentences,
                    acts_written=sum(bool(state.get(act)) for act in ACTS),
                    entries=record_entries(state),
                )
            )
    return readings


def census(readings: Sequence[Reading]) -> List[Dict[str, Any]]:
    """One row per sentence that states an absence."""
    seen: Dict[str, Set[str]] = {}
    for reading in readings:
        for _act, sentence in reading.sentences:
            seen.setdefault(template_key(sentence), set()).add(reading.doc)
    rows: List[Dict[str, Any]] = []
    for reading in readings:
        for number, (act, sentence) in enumerate(reading.sentences):
            repeated = len(seen[template_key(sentence)]) >= TEMPLATE_DOCUMENTS
            kind = classify(sentence, is_template=repeated)
            if kind is None:
                continue
            row: Dict[str, Any] = {
                "tag": reading.tag,
                "label": reading.label,
                "doc": reading.doc,
                "act": act,
                "sentence_no": number,
                "class": kind,
                "sentence": sentence,
            }
            if kind in CLAIM_CLASSES:
                row["candidates"] = candidates(sentence, reading.entries)
            rows.append(row)
    return rows


def _counts(rows: Sequence[Mapping[str, Any]]) -> str:
    found = Counter(row["class"] for row in rows)
    return " ".join(f"{name}={found[name]}" for name in CLASSES)


def _claims(rows: Sequence[Mapping[str, Any]]) -> str:
    claims = [row for row in rows if row["class"] in CLAIM_CLASSES]
    per_act = Counter(row["act"] for row in claims)
    split = ", ".join(f"{act}={per_act[act]}" for act in ACTS)
    return f"claims={len(claims)} ({split})"


def report(readings: Sequence[Reading], rows: Sequence[Mapping[str, Any]]) -> List[str]:
    """The printed census: counts only."""
    lines: List[str] = []
    tags = list(dict.fromkeys(reading.tag for reading in readings))
    for tag in tags:
        of_tag = [r for r in readings if r.tag == tag]
        tag_rows = [r for r in rows if r["tag"] == tag]
        lines.append(
            f"{tag}: states={len(of_tag)} "
            f"act_texts={sum(r.acts_written for r in of_tag)} "
            f"sentences={sum(len(r.sentences) for r in of_tag)} "
            f"{_counts(tag_rows)} {_claims(tag_rows)}"
        )
    lines.append("TOTAL")
    lines.append(
        f"states={len(readings)} "
        f"act_texts={sum(r.acts_written for r in readings)} "
        f"sentences={sum(len(r.sentences) for r in readings)} "
        f"stating_an_absence={len(rows)}"
    )
    lines.append(_counts(rows))
    lines.append(_claims(rows))
    return lines


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("states", nargs="+", help="directories of recorded states")
    parser.add_argument(
        "--panel-file",
        type=Path,
        default=None,
        help="the panel's ids, one per line: a label is then the panel position",
    )
    parser.add_argument(
        "--rows-out",
        type=Path,
        default=DEFAULT_ROWS,
        help="where the sentences go (gitignored; default under evaluation/results)",
    )
    args = parser.parse_args(argv)
    directories = [Path(item) for item in args.states]
    shown: List[str] = list(sys.argv[1:]) if argv is None else list(argv)
    missing = [str(path) for path in directories if not path.is_dir()]
    if missing:
        print("not a directory: " + ", ".join(missing))
        return EXIT_NO_MEASURE
    try:
        ensure_gitignored(args.rows_out)
        panel, panel_file = resolve_panel(directories[0], args.panel_file)
    except (OutputRefused, ValueError) as exc:
        print(f"refused: {exc}")
        return EXIT_NO_MEASURE

    readings = read_states(directories, panel)
    print(
        render_provenance(
            Path(__file__).resolve(),
            shown,
            directories=directories,
            loaded=len(readings),
            model_calls="0",
        )
    )
    print(labels_note(panel_file))
    if not readings:
        print("no state file loaded - this is not a zero, it is no measure")
        return EXIT_NO_MEASURE

    rows = census(readings)
    args.rows_out.parent.mkdir(parents=True, exist_ok=True)
    args.rows_out.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )
    for line in report(readings, rows):
        print(line)
    print(f"rows: {len(rows)} written to the gitignored rows file")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
