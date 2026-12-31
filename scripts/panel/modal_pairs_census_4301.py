#!/usr/bin/env python3
"""#4301 step 2 (row 376) — is there a modal question whose answer could be
either way on these documents? The mechanical half.

The issue asks a question of the texts, not of the solvers: does a passage
state a **duty**, a **possibility** or a **necessity**, and do two passages of
the same document speak of the same thing so that one can deny what the other
requires? The rule of the issue is written before the first call (29/12): pass 1
asks a model for the modality and for the thing the passage is about, pass 2
pairs the passages mechanically, pass 3 asks the model whether the pair
conflicts, pass 4 reads every pair **by hand**, and the hand decides.

This instrument is the part that needs no model: the **screen** that narrows
the field for the hand, so that the count of the second half is a command
rather than a reading nobody has listed. It reads recorded states, and it says
what it does and does not decide:

- **The carriers** are the passages that state a duty, a possibility or a
  necessity, taken from the three sources the state records: the document's own
  sentences (``raw_text``, split by the production splitter), the claims the
  pipeline extracted (``extracts``, with their source quote), and the arguments
  it identified (``identified_arguments``).
- **The class** of a carrier is lexical: the marker vocabulary of the two
  languages of the panel, grouped by modality. A carrier whose text matches
  more than one group is counted in the first group of a fixed order and is
  reported as ``multi`` as well, so the hand can reclassify it.
- **The candidate pairs** are two carriers of the same document, of the same
  class, whose **head** is the same — the content words the modal verb governs,
  the screen's idea of *the thing the passage is about*. That is a screen, not
  a verdict: whether the two speak of the same thing, and whether the second
  denies what the first requires, is read by hand (pass 4 of the rule).

What the hand reads is written to a **gitignored rows file**; the terminal
carries counts and labels only, never a passage.

**What this screen cannot do**, said here because a count without its limits
reads better than it is: the markers are the two languages of the panel, so a
document whose text is in a third language yields no carrier from ``raw_text``
— its recorded arguments still carry them (measured on c29a: 0 carriers from
the raw text, 47 from the arguments). The model's pass 1 exists to close that
gap; this instrument does not replace it.

**Fidelity.** The screen reproduces the scratch screen of the first half
(29/12): the same marker vocabulary, the same three sources, the same counts
per document. The witness is the aggregate the first half recorded
(:data:`RECORDED_FIRST_HALF`): the per-document figures are **not** written
here, because a document identifier must not enter a tracked file (#2168) and
a per-document count keyed by a corpus label would carry it.

A document is labelled by ``_common.doc_labels`` (#3910): ``d<N>`` is its
position in the panel file when ``--panel-file`` is given or the cycle
recorded one, ``s<N>`` is sorted file order otherwise. The ``labels:`` line
names the panel file; one that cannot be read is refused, exit ``2``. The
output opens with its provenance (#2353).

Usage::

    python scripts/panel/modal_pairs_census_4301.py <states-dir> [<states-dir> ...] \\
        [--panel-file <panel.txt>] [--rows-out <rows.jsonl>] [--min-shared 1]

Exit codes: ``0`` the screen was read; ``2`` no state file was loaded, or an
input or the output path was refused — which is not a zero, it is no measure.

Privacy: counts and the label a document is given, never a passage.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

if str(Path(__file__).resolve().parents[2]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.panel import _common  # noqa: E402

from argumentation_analysis.agents.core.quality.passage import (  # noqa: E402
    split_sentences,
)

EXIT_OK, EXIT_NO_STATES = 0, 2

DEFAULT_ROWS = _common.RESULTS_ROOT / "modal_pairs_census_4301.jsonl"

#: The marker vocabulary of the first half (29/12), grouped by modality.
#: The order of the groups is the precedence: a carrier that matches several
#: is counted in the first group that matched, and reported as ``multi`` too.
MARKERS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    (
        "duty",
        (
            r"\bdoit\b",
            r"\bdevrait\b",
            r"\bdevra\b",
            r"\bfaut\b",
            r"\boblig[ée]?\b",
            r"\bdevriez\b",
            r"\bmust\b",
            r"\bshould\b",
            r"\bought\b",
            r"\bhas to\b",
        ),
    ),
    (
        "necessity",
        (
            r"\bn[ée]cessaire",
            r"\bimpossible\b",
            r"\bne peut pas\b",
            r"\bne peuvent pas\b",
            r"\bcannot\b",
            r"\bcould not\b",
            r"\bunavoidable\b",
            r"\bforc[ée]\b",
        ),
    ),
    (
        "possibility",
        (
            r"\bpeut\b",
            r"\bpourrait\b",
            r"\bpourraient\b",
            r"\bpeuvent\b",
            r"\bpotentiel\w*\b",
            r"\bmay\b",
            r"\bmight\b",
            r"\bpossible\b",
            r"\bpossibilit[ée]\b",
            r"\brisque\b",
            r"\bmenace\b",
            r"\bmenacent\b",
            r"\btraite\b",
        ),
    ),
)

CLASSES: Tuple[str, ...] = tuple(name for name, _patterns in MARKERS)

#: The aggregate the first half's scratch screen recorded on the c29a states
#: (29/12): the same vocabulary and the same three sources must give the same
#: carriers. Only the **aggregate** is written here — the per-document figures
#: are not, because a document identifier must not enter a tracked file
#: (#2168), and a per-document count keyed by a corpus label carries it.
RECORDED_FIRST_HALF: Mapping[str, int] = {
    "carriers": 430,
    "sentences": 172,
    "claims": 28,
    "arguments": 230,
}

_COMPILED: Tuple[Tuple[str, "re.Pattern[str]"], ...] = tuple(
    (name, re.compile("|".join(patterns), re.IGNORECASE)) for name, patterns in MARKERS
)

#: The words that carry no thing. The modal verbs are already carriers, so
#: they are not content words either.
STOPWORDS: Set[str] = {
    # english
    "about",
    "after",
    "again",
    "against",
    "also",
    "and",
    "any",
    "are",
    "because",
    "been",
    "before",
    "being",
    "both",
    "but",
    "can",
    "could",
    "did",
    "does",
    "doing",
    "done",
    "down",
    "during",
    "each",
    "even",
    "every",
    "few",
    "for",
    "from",
    "further",
    "had",
    "has",
    "have",
    "having",
    "her",
    "here",
    "hers",
    "him",
    "his",
    "how",
    "its",
    "itself",
    "just",
    "let",
    "may",
    "might",
    "more",
    "most",
    "must",
    "myself",
    "need",
    "not",
    "now",
    "off",
    "once",
    "only",
    "other",
    "our",
    "ours",
    "out",
    "over",
    "own",
    "same",
    "shall",
    "she",
    "should",
    "some",
    "such",
    "than",
    "that",
    "the",
    "their",
    "theirs",
    "them",
    "then",
    "there",
    "these",
    "they",
    "this",
    "those",
    "through",
    "too",
    "under",
    "until",
    "very",
    "was",
    "we",
    "were",
    "what",
    "when",
    "where",
    "which",
    "while",
    "who",
    "whom",
    "why",
    "will",
    "with",
    "would",
    "you",
    "your",
    "yours",
    # french
    "alors",
    "après",
    "au",
    "aux",
    "avec",
    "car",
    "ce",
    "ces",
    "cette",
    "dans",
    "de",
    "des",
    "du",
    "elle",
    "elles",
    "en",
    "entre",
    "est",
    "et",
    "eux",
    "il",
    "ils",
    "je",
    "la",
    "le",
    "les",
    "leur",
    "lui",
    "ma",
    "mais",
    "me",
    "même",
    "mes",
    "moi",
    "mon",
    "ne",
    "nos",
    "notre",
    "nous",
    "on",
    "ou",
    "par",
    "pas",
    "plus",
    "pour",
    "quand",
    "que",
    "quel",
    "qui",
    "sa",
    "sans",
    "se",
    "ses",
    "son",
    "sur",
    "ta",
    "te",
    "tes",
    "toi",
    "ton",
    "tu",
    "un",
    "une",
    "vos",
    "votre",
    "vous",
    "y",
}

_WORD = re.compile(r"[^\W\d_]{4,}", re.UNICODE)

#: The inflected forms of the markers that the vocabulary names in another
#: form. They are not carriers on their own — the vocabulary is the one of
#: the first half and is not widened here — but they must not be read as the
#: name of a thing.
_MODAL_FORMS = frozenset({"doivent", "devront", "devrez", "pourra", "pourront"})


def _is_modal_word(word: str) -> bool:
    """Whether a word is a modal verb, in any of the vocabulary's forms."""
    if word in _MODAL_FORMS:
        return True
    return any(pattern.fullmatch(word) for _name, pattern in _COMPILED)


@dataclass(frozen=True)
class Carrier:
    """One passage that states a modality. No passage leaves a reading."""

    source: str
    text: str
    quote: str
    modality: str
    multi: bool
    words: Tuple[str, ...]
    head: Tuple[str, ...]


@dataclass(frozen=True)
class Reading:
    """One document's counts."""

    label: str
    carriers: int
    by_source: Mapping[str, int]
    by_class: Mapping[str, int]
    multi: int
    pairs: int


def classify(text: str) -> Tuple[Optional[str], bool]:
    """The modality a passage states, and whether several groups matched."""
    matched = [name for name, pattern in _COMPILED if pattern.search(text)]
    if not matched:
        return None, False
    return matched[0], len(matched) > 1


def classify_any(*texts: str) -> Tuple[Optional[str], bool]:
    """The modality a passage states, over its content and its quote.

    A claim carries the pipeline's paraphrase in ``content`` and the words of
    the document in ``source_quote``: the marker often sits in the quote, so
    both are read, and the group that matched first decides the class.
    """
    matched: List[str] = []
    for text in texts:
        for name, pattern in _COMPILED:
            if name not in matched and pattern.search(text or ""):
                matched.append(name)
    if not matched:
        return None, False
    return matched[0], len(matched) > 1


def content_words(text: str) -> Tuple[str, ...]:
    """The words that may name a thing.

    The modal verbs are not things: a passage whose only content word is
    ``doit`` names nothing, and a head that ends on ``doit`` names the verb
    instead of the thing. They are therefore dropped here, whatever form the
    vocabulary names them in.
    """
    seen: List[str] = []
    for raw in _WORD.findall(text or ""):
        word = raw.lower()
        if word in STOPWORDS:
            continue
        if _is_modal_word(word):
            continue
        if word not in seen:
            seen.append(word)
    return tuple(seen)


def head_words(text: str, count: int = 2) -> Tuple[str, ...]:
    """The content words that follow the first marker: the modal's complement.

    This is the screen's idea of *the thing the passage is about* — the words
    the modal verb governs, in order. The rule asks a model to name a noun
    phrase and compares those phrases as strings; no model is needed to
    narrow the field, and the hand still reads every pair.

    The complement stops at the end of the clause: a modal governs what
    follows it in its own sentence, not the sentence after it.
    """
    best: Optional[re.Match[str]] = None
    for _name, pattern in _COMPILED:
        found = pattern.search(text or "")
        if found is None:
            continue
        if best is None or found.start() < best.start():
            best = found
    if best is None:
        return ()
    tail = (text or "")[best.end() :]
    clause = re.split(r"[.!?;:\n]", tail, maxsplit=1)[0]
    return content_words(clause)[:count]


def _clean(text: Any) -> str:
    return " ".join(str(text or "").split())


def carriers_of(state: Mapping[str, Any]) -> List[Carrier]:
    """The passages of a recorded state that state a modality.

    The three sources are the ones the first half read: the document's own
    sentences, the claims the pipeline extracted with their source quote, and
    the arguments it identified.
    """
    carriers: List[Carrier] = []

    raw = state.get("raw_text")
    if isinstance(raw, str) and raw.strip():
        for start, end in split_sentences(raw):
            sentence = _clean(raw[start:end])
            if not sentence:
                continue
            modality, multi = classify(sentence)
            if modality is None:
                continue
            carriers.append(
                Carrier(
                    source="sentence",
                    text=sentence,
                    quote="",
                    modality=modality,
                    multi=multi,
                    words=content_words(sentence),
                    head=head_words(sentence),
                )
            )

    for item in state.get("extracts") or []:
        if not isinstance(item, dict):
            continue
        content = _clean(item.get("content"))
        quote = _clean(item.get("source_quote"))
        modality, multi = classify_any(content, quote)
        if modality is None:
            continue
        carriers.append(
            Carrier(
                source="claim",
                text=content or quote,
                quote=quote,
                modality=modality,
                multi=multi,
                words=content_words(content or quote),
                head=head_words(content or quote),
            )
        )

    arguments = state.get("identified_arguments")
    if isinstance(arguments, dict):
        for name, value in arguments.items():
            text = (
                value
                if isinstance(value, str)
                else json.dumps(value, ensure_ascii=False)
            )
            modality, multi = classify(text)
            if modality is None:
                continue
            carriers.append(
                Carrier(
                    source="argument",
                    text=_clean(text),
                    quote="",
                    modality=modality,
                    multi=multi,
                    words=content_words(text),
                    head=head_words(text),
                )
            )
    elif isinstance(arguments, list):
        for value in arguments:
            text = (
                value
                if isinstance(value, str)
                else json.dumps(value, ensure_ascii=False)
            )
            modality, multi = classify(text)
            if modality is None:
                continue
            carriers.append(
                Carrier(
                    source="argument",
                    text=_clean(text),
                    quote="",
                    modality=modality,
                    multi=multi,
                    words=content_words(text),
                    head=head_words(text),
                )
            )

    return carriers


def candidate_pairs(
    carriers: Sequence[Carrier], min_shared: int = 1
) -> List[Tuple[int, int, Tuple[str, ...]]]:
    """The pairs of carriers a hand has to read.

    Two carriers of the same document, of the same modality, whose **head** —
    the content words the modal verb governs — are the same. That is the
    screen's idea of *the same thing*: the rule asks a model to name a noun
    phrase and compares those phrases as strings, and no model is needed to
    narrow the field.

    The shared content words are still counted: the hand reads the pair, and
    the words it has in common are what it checks first.
    """
    pairs: List[Tuple[int, int, Tuple[str, ...]]] = []
    for first in range(len(carriers)):
        left = carriers[first]
        left_words = set(left.words)
        for second in range(first + 1, len(carriers)):
            right = carriers[second]
            if right.modality != left.modality:
                continue
            if not left.head or left.head != right.head:
                continue
            shared = tuple(word for word in left_words if word in set(right.words))
            if len(shared) >= min_shared:
                pairs.append((first, second, shared))
    return pairs


def read_document(label: str, state: Mapping[str, Any], min_shared: int = 1) -> Reading:
    """The counts of one document."""
    carriers = carriers_of(state)
    pairs = candidate_pairs(carriers, min_shared=min_shared)
    by_source = Counter(carrier.source for carrier in carriers)
    by_class = Counter(carrier.modality for carrier in carriers)
    return Reading(
        label=label,
        carriers=len(carriers),
        by_source=dict(by_source),
        by_class=dict(by_class),
        multi=sum(1 for carrier in carriers if carrier.multi),
        pairs=len(pairs),
    )


def rows_of(
    label: str, state: Mapping[str, Any], min_shared: int = 1
) -> List[Dict[str, Any]]:
    """The rows a hand reads: the carriers and the candidate pairs.

    They carry corpus text, so they go to the gitignored rows file and never
    to the terminal.
    """
    carriers = carriers_of(state)
    pairs = candidate_pairs(carriers, min_shared=min_shared)
    rows: List[Dict[str, Any]] = []
    for carrier in carriers:
        rows.append(
            {
                "doc": label,
                "kind": "carrier",
                "source": carrier.source,
                "modality": carrier.modality,
                "multi": carrier.multi,
                "text": carrier.text,
                "quote": carrier.quote,
            }
        )
    for first, second, shared in pairs:
        rows.append(
            {
                "doc": label,
                "kind": "pair",
                "modality": carriers[first].modality,
                "shared": list(shared),
                "first": carriers[first].text,
                "second": carriers[second].text,
            }
        )
    return rows


def render(readings: Sequence[Reading], min_shared: int) -> None:
    """The table: one line per document, then the panel's totals."""
    print(
        "doc | carriers | sentences | claims | arguments | duty | necessity | "
        "possibility | multi | candidate pairs"
    )
    for reading in readings:
        print(
            f"{reading.label} | {reading.carriers} | "
            f"{reading.by_source.get('sentence', 0)} | "
            f"{reading.by_source.get('claim', 0)} | "
            f"{reading.by_source.get('argument', 0)} | "
            f"{reading.by_class.get('duty', 0)} | "
            f"{reading.by_class.get('necessity', 0)} | "
            f"{reading.by_class.get('possibility', 0)} | "
            f"{reading.multi} | {reading.pairs}"
        )
    total_carriers = sum(reading.carriers for reading in readings)
    total_pairs = sum(reading.pairs for reading in readings)
    print("TOTAL")
    print(f"documents={len(readings)}")
    print(f"carriers={total_carriers}")
    for modality in CLASSES:
        print(
            f"{modality}="
            f"{sum(reading.by_class.get(modality, 0) for reading in readings)}"
        )
    print(f"multi={sum(reading.multi for reading in readings)}")
    print(f"candidate_pairs={total_pairs}")
    print(
        "the screen pairs the carriers of the same class whose head is the "
        f"same, and keeps the pairs sharing at least {min_shared} content "
        "word(s): a pair is a candidate, not a conflict — the hand decides "
        "(pass 4 of the rule)"
    )
    print(_fidelity_line(readings))


def _fidelity_line(readings: Sequence[Reading]) -> str:
    """The line that compares this panel with the screen of the first half.

    The first half's figures are the aggregate of the c29a states; the per-
    document figures are not recorded here (#2168). A panel that is not the
    c29a panel is *expected* to differ — the line says which of the two it is,
    it does not condemn the other.
    """
    carriers = sum(reading.carriers for reading in readings)
    sentences = sum(reading.by_source.get("sentence", 0) for reading in readings)
    claims = sum(reading.by_source.get("claim", 0) for reading in readings)
    arguments = sum(reading.by_source.get("argument", 0) for reading in readings)
    recorded = RECORDED_FIRST_HALF
    same = (
        carriers == recorded["carriers"]
        and sentences == recorded["sentences"]
        and claims == recorded["claims"]
        and arguments == recorded["arguments"]
    )
    verdict = "reproduces" if same else "does not reproduce"
    return (
        f"fidelity: this panel has {carriers} carriers "
        f"({sentences} sentences, {claims} claims, {arguments} arguments); "
        f"the first half's screen recorded {recorded['carriers']} "
        f"({recorded['sentences']} sentences, {recorded['claims']} claims, "
        f"{recorded['arguments']} arguments) — this panel {verdict} it"
    )


def named_states(
    directories: Sequence[Path],
) -> List[Tuple[str, Dict[str, Any]]]:
    """Every state the directories hold, with the document id of each."""
    named: List[Tuple[str, Dict[str, Any]]] = []
    for directory in directories:
        for doc in _common.docs_in(directory):
            path = _common.state_path(directory, doc)
            try:
                state = _common.load_state(directory, doc)
            except (OSError, ValueError) as exc:
                print(f"unreadable state {path.name}: {type(exc).__name__}")
                continue
            named.append((doc, state))
    return named


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("states", nargs="+", help="directories of recorded states")
    parser.add_argument(
        "--panel-file",
        type=Path,
        default=None,
        help="the panel's ids, one per line: a label is then the panel position (d<N>)",
    )
    parser.add_argument(
        "--rows-out",
        type=Path,
        default=DEFAULT_ROWS,
        help="the gitignored file the carriers and the candidate pairs are written to",
    )
    parser.add_argument(
        "--min-shared",
        type=int,
        default=1,
        help="content words two carriers must share to be a candidate pair",
    )
    args = parser.parse_args(argv)
    directories = [Path(item) for item in args.states]
    shown: List[str] = list(sys.argv[1:]) if argv is None else list(argv)
    missing = [str(path) for path in directories if not path.is_dir()]
    if missing:
        print("not a directory: " + ", ".join(missing))
        return EXIT_NO_STATES

    try:
        _common.ensure_gitignored(args.rows_out)
    except _common.OutputRefused as exc:
        print(f"rows file refused: {exc}")
        return EXIT_NO_STATES

    try:
        panel, panel_file = _common.resolve_panel(directories[0], args.panel_file)
    except ValueError as exc:
        print(f"panel file refused: {exc}")
        return EXIT_NO_STATES

    named = named_states(directories)
    print(
        _common.render_provenance(
            Path(__file__), shown, directories=directories, loaded=len(named)
        )
    )
    print(_common.labels_note(panel_file))
    if not named:
        print("no state file loaded - this is not a zero, it is no measure")
        return EXIT_NO_STATES

    readings: List[Reading] = []
    rows: List[Dict[str, Any]] = []
    for label, _doc, state in _common.labelled(named, panel):
        readings.append(read_document(label, state, args.min_shared))
        rows.extend(rows_of(label, state, args.min_shared))

    args.rows_out.parent.mkdir(parents=True, exist_ok=True)
    args.rows_out.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )
    render(readings, args.min_shared)
    print(f"rows: {len(rows)} written to the gitignored rows file")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
