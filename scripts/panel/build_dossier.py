#!/usr/bin/env python3
"""The dossier a first-time reader opens, built from the folder of a panel cycle.

Epic #3374, queue row 408 (#3533). The user reads last, once, if the
exhaustion holds — and the material was spread over ten folders with nothing
that put it together. This producer reads what a cycle RECORDED and writes
one dossier under the gitignored results. No model, no key: a seat that
holds the records builds it.

- ``index.html`` — the page to start from: what is compared, the balance (one
  sentence per judge family), the verdict of each family per document in
  words, the reader's measure, the table of what is left, and — when the run
  was told to go without a piece — the pieces that are missing;
- ``document-<label>.html`` — per document: its name, our report as the judges
  read it, the well-posed zero-shot next to it (the compared one beneath),
  what each judge found severe with the sentence, and the document itself
  under a fold — the quotes are checked against it.

The pages are written for someone who has never seen the project. A code of
the grid (a state, an item) is never printed without its words, and no
internal name — a folder, a module, a field — reaches the text.

**The names.** A document is called what the corpus calls it, read at run
time from the decrypted definitions — never from a list in the code (#2168): a
list would publish the census the encryption protects. The key is needed for
that alone, and a child interpreter reads it: this process loads no runtime
and changes no key of its environment. Without the key the dossier is built
all the same, and the first page says that the documents carry no name. A
name reaches the gitignored pages only — never the terminal, never the record
of the build.

**Loud failure.** A piece the dossier needs and does not find stops the run
(exit ``2``): the line names the piece and the path looked at, and nothing
is written — a dossier with a hole nobody was told about is the failure this
producer exists to prevent. ``--without <piece>`` builds without one on
purpose: the run then exits ``3`` and the first page carries the list. A
document that lacks a piece the others have is told the same way.

**What is verified, not presumed.** The report shown is the text the judges
read: each frozen text must reproduce the fingerprint its manifest
recorded, and the one each family's consensus recorded. The compared
zero-shot must reproduce the fingerprint the judges recorded for it, and
carry the brief they recorded. The well-posed zero-shot must carry one
brief, and not the generic one.

A document is labelled by ``_common.doc_labels`` (#3910): ``d<N>`` is its
position in the panel file when ``--panel-file`` is given or the cycle
recorded one, ``s<N>`` is sorted file order otherwise. The ``labels:`` line
names the panel file; one that cannot be read is refused, exit ``2``.

The provenance line of the render convention (#2353) — which code, which
command, how many states, how many model calls — is on every page, whole,
folded at the bottom: the reader meets the dossier first.

Usage::

    python scripts/panel/build_dossier.py --tag c29b \\
        [--cycle-dir <dir>] [--judge <name> ...] [--witness-dir <dir>] \\
        [--zeroshot-dir <dir>] [--reader <table.json>] [--gaps <file.md>] \\
        [--panel-file <file>] [--without <piece> ...] [--out <dir>] [--overwrite]

Exit codes: ``0`` the dossier is complete; ``2`` refused — a piece is
missing, a record disagrees, or the output is not gitignored: nothing
written; ``3`` the dossier is written with named gaps.

Privacy: the pages carry the corpus — the names of the documents and the
documents themselves included — so they stay under the gitignored results.
The terminal carries counts, labels and paths, never a name and never a
passage.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

if str(Path(__file__).resolve().parents[2]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import markdown  # type: ignore[import-untyped]  # noqa: E402 — environment.yml

from scripts.dataset.zeroshot_prompt import same_comparator  # noqa: E402
from scripts.panel import _common  # noqa: E402

EXIT_OK, EXIT_REFUSED, EXIT_WITH_GAPS = 0, 2, 3

#: The cycle's frozen judged text (#4169) and its manifest.
JUDGED_TEXT_DIRNAME = "judged_text"
JUDGED_TEXT_MANIFEST = "MANIFEST.json"
#: A judge family's consensus: its record and one row per document.
META_FILENAME = "META.json"
NON_ROW_FILES = frozenset({META_FILENAME, "STABILITY.json", "attempts-state.json"})
#: The prefix of every judge folder, as ``run_cycle`` names them. Copied,
#: not imported: that module loads the pipeline runtime; this one stays light.
PASS_PREFIX = "judge_panel_3375"
CYCLE_RECORD = "cycle.json"
GAPS_DEFAULT = _common.REPO_ROOT / "docs" / "reports" / "V1_REMAINING_GAPS.md"

SEVERE = "severe"
UNPARSED = "UNPARSED"
NON_ARGUMENTATIVE = "non_argumentative"
GENERIC = "generic"
UNSTAMPED = "unstamped"
#: The codes whose item is an apport: they decide the verdict. The other two
#: are listed and do not count (``judge_panel.CORE_SURPLUS_CODES``).
CORE_CODES = ("S1", "S2", "S3")
INDEX_NAME = "index.html"
BUILD_RECORD = "BUILD.json"

#: Why the documents of a dossier carry no name. A sentence fragment, with no
#: name and no path in it.
NO_KEY = "la clé du corpus n’est pas sur ce siège"
KEY_REFUSED = "le corpus de ce siège n’a pas été décrypté avec la clé lue"
NO_OPAQUE_SALT = "le sel des identifiants du panel n’est pas configuré sur ce siège"
#: The line the child that reads the names ends its output with, and what
#: makes it stop.
NAMES_PREFIX = "NAMES "
NAMES_BUDGET = 300.0
#: The child's own exit codes: ``3`` the key is not there, ``4`` the corpus
#: refused it.
NAMES_NO_KEY, NAMES_REFUSED, NAMES_NO_SALT = 3, 4, 5


# ---------------------------------------------------------------------------
# The pieces, and how a missing one is said
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Piece:
    """A piece of the dossier: its command-line name and what it is."""

    name: str
    words: str  # on the page
    console: str  # on the terminal


PIECE_REPORT = Piece(
    "report", "nos rapports, tels que les juges les ont lus", "the frozen judged text"
)
PIECE_JUDGES = Piece("judges", "le verdict des juges", "the verdicts of the judges")
PIECES: Dict[str, Piece] = {
    piece.name: piece
    for piece in (
        Piece(
            "cycle-record",
            "l'enregistrement du cycle : comment il s'est terminé, combien de "
            "lectures par juge",
            "the record of the cycle",
        ),
        PIECE_JUDGES,
        PIECE_REPORT,
        Piece(
            "comparator",
            "la réponse du zero-shot que les juges ont comparée à notre rapport",
            "the compared zero-shot",
        ),
        Piece(
            "witness",
            "la réponse du zero-shot à la question bien posée",
            "the well-posed zero-shot",
        ),
        Piece(
            "reader",
            "la mesure d'un lecteur qui n'a que le rapport",
            "the reader's measure",
        ),
        Piece("gaps", "la table de ce qui reste", "the table of what is left"),
    )
}

#: The pieces a dossier may be built without on purpose (``--without``).
WAIVABLE: Tuple[str, ...] = (
    "cycle-record",
    "comparator",
    "witness",
    "reader",
    "gaps",
)


class PanelRefused(ValueError):
    """The panel file cannot be read: labels would be file order under a
    panel that was asked for."""


class Refused(RuntimeError):
    """The dossier cannot be built as asked. The message names the piece."""

    def __init__(self, piece: Piece, detail: str) -> None:
        super().__init__(f"{piece.console}: {detail}")
        self.piece = piece
        self.detail = detail


class Missing(Refused):
    """A piece is not there."""


class Inconsistent(Refused):
    """A record is there and disagrees with another."""


class OutputExists(RuntimeError):
    """The output folder already holds something this run was not told to
    replace, or that this producer did not record."""


@dataclass(frozen=True)
class Gap:
    """A piece the dossier was built without. ``label`` is the document it is
    missing for; ``None``: no document has it."""

    piece: Piece
    label: Optional[str]


# ---------------------------------------------------------------------------
# The words of the grid — a code is never printed without them
# ---------------------------------------------------------------------------

#: A state's short name, and the sentence that says what it means.
STATE_WORDS: Dict[str, Tuple[str, str]] = {
    "PIPELINE_SUPPLIES": (
        "Apporte, sans faute grave retenue",
        "Au moins un apport — un verdict de logique formelle, un fait de "
        "structure ou une convergence — est retenu par la majorité des "
        "lectures, et aucune faute grave ne l'est.",
    ),
    "PIPELINE_SUPPLIES_WITH_GAP": (
        "Apporte, avec une faute grave retenue",
        "Un apport est retenu par la majorité des lectures, et une faute "
        "grave l'est aussi : l'apport est réel, mais le lecteur doit être "
        "averti.",
    ),
    "PARITY": (
        "Égalité",
        "Ni apport ni faute grave ne sont retenus par la majorité des "
        "lectures : le rapport ajoute du détail que le lecteur ne peut pas "
        "employer.",
    ),
    "ZEROSHOT_WINS": (
        "Le zero-shot l'emporte",
        "Aucun apport n'est retenu, et une faute grave l'est : sur ce "
        "document, notre rapport égare le lecteur.",
    ),
    "BOTH_ABSTAIN": (
        "Les deux s'abstiennent",
        "Le document n'est pas analysable, et les lectures le disent : "
        "aucune conclusion sur le rapport.",
    ),
    UNPARSED: ("Non conclu", "Trop peu de lectures ont pu être lues pour conclure."),
}

#: What an item is, in the order of the grid (``GRILLE_JUGE_2841.md`` §2).
CODE_WORDS: Dict[str, str] = {
    "S1": "un verdict de logique formelle qui tranche",
    "S2": "un fait de structure : un argument qu'une règle d'argumentation accepte ou exclut",
    "S3": "une convergence : au moins trois méthodes indépendantes qui s'accordent",
    "S4": "un aveu : le rapport dit lui-même ce qu'il n'a pas couvert",
    "S5": "une note de qualité qui tranche",
    "M1": "une observation sur le document qu'aucune ligne de notre rapport ne porte",
    "M2": "une affirmation de notre rapport que le document dément",
}

#: The brief a zero-shot was given, by the name the arm stamped on it
#: (``zeroshot_prompt``). ``unstamped`` is the judge's reading of a record
#: produced before the stamp: the generic brief, the only one that existed.
PROMPT_WORDS: Dict[str, str] = {
    GENERIC: "la consigne générale (« analyse ce texte de manière exhaustive »)",
    UNSTAMPED: (
        "la consigne générale (réponse enregistrée avant que la consigne "
        "ne soit timbrée)"
    ),
    "mapped": (
        "la question bien posée (la même carte pour chaque camp, pour un "
        "lecteur qui n'a pas lu le texte)"
    ),
    "briefed": "la consigne qui demande le rapport en trois actes",
}

#: How the well-posed zero-shot is titled, by its brief.
WITNESS_TITLES: Dict[str, str] = {"mapped": "La question bien posée"}

#: How a cycle ended, by the code its record carries (``run_cycle``'s
#: ``EXIT_*``, copied: that module loads the pipeline runtime, this one stays
#: light). A code this producer does not know is refused, as a state is.
EXIT_WORDS: Dict[int, str] = {
    0: "s’est terminé normalement",
    1: "s’est arrêté avant sa fin",
    2: "s’est terminé sans toutes ses lectures de juges",
    3: "s’est arrêté sur la mémoire de la machine",
}

#: Why a cycle stopped, by the opening of the sentence ``run_cycle`` writes.
#: The first opening that fits is read; a reason this producer does not know
#: is still shown, in its recorded words.
STOP_WORDS: Tuple[Tuple[str, str], ...] = (
    (
        "judge family not complete",
        "une famille de juges n’a pas achevé ses lectures",
    ),
    (
        "pipeline memory stop:",
        "l’écriture des rapports a été arrêtée par la borne de mémoire de la "
        "machine, et elle ne peut pas être jugée en l’état",
    ),
    (
        "pipeline runs missing or malformed",
        "l’enregistrement de l’écriture des rapports manque ou est malformé",
    ),
    (
        "HEAD changed between or during pipeline runs",
        "le code a changé pendant l’écriture des rapports : tous les documents "
        "n’ont pas été traités par le même code",
    ),
    (
        "HEAD moved during the pipeline",
        "le code a changé pendant l’écriture des rapports : tous les documents "
        "n’ont pas été traités par le même code",
    ),
    (
        "pipeline exit",
        "l’écriture des rapports a échoué : aucun juge n’a été payé sur un lot " "raté",
    ),
    (
        "harvest incomplete",
        "tous les rapports n’ont pas été récoltés",
    ),
    (
        "no judge given",
        "aucun juge n’avait été donné au cycle",
    ),
    (
        "the tag declares itself a probe",
        "ce cycle se déclare lui-même un essai sur une partie du panneau, et "
        "l’étape qui devait le juger a reçu un autre panneau : un essai noté "
        "sur un autre panneau ne mesure pas le cycle",
    ),
    (
        "the zero-shot arm cannot be judged",
        "les réponses du zero-shot n’ont pas pu être lues : les juges n’ont "
        "rien comparé",
    ),
    (
        "OpenRouter credit left",
        "le crédit restant n’était pas au-dessus du plancher fixé : rien n’a "
        "été lancé",
    ),
    (
        "another pipeline holds",
        "un autre cycle écrivait déjà dans le même dossier : rien n’a été " "lancé",
    ),
    ("cannot resume:", "la reprise du cycle a été refusée"),
    (
        # #4379 — a switch that differs from its default, without the reason
        # it is armed: the cycle stops before its first call.
        "an arm is not declared:",
        "un réglage de ce cycle diffère de son défaut et n’a pas été déclaré "
        "avec sa raison : le cycle s’est arrêté avant son premier appel",
    ),
    (
        "the recorded pipeline cannot be judged",
        "l’écriture des rapports enregistrée ne peut pas être jugée",
    ),
    (
        "trace held the cycle",
        "la trace du cycle — le dessin du verdict d’un cycle à l’autre — n’a "
        "pas été remplacée : la nouvelle ne portait pas une famille de juges "
        "que l’ancienne nommait",
    ),
    (
        "the sampling regime differs from the compared tag",
        "le régime d’échantillonnage des actes diffère de celui du cycle "
        "auquel on compare : les deux cycles ne sont pas comparables tels "
        "quels — rien n’a été lancé (il faut déclarer le changement, ce qui "
        "ouvre une nouvelle série, ou comparer avec un autre cycle)",
    ),
    (
        "the declared act pin change names",
        "le changement déclaré n’en est pas un : ce siège et le cycle "
        "auquel on compare sont d’accord sur ce point, et une déclaration "
        "sans changement n’ouvre pas une série — rien n’a été lancé",
    ),
    (
        "severe rate reader failed",
        "la lecture du taux de fautes graves a échoué",
    ),
)

#: The condition-2 reading’s own refusal. Its exit code says which reading
#: it is: 1 — the pair was refused; 3 — the reading is held, its provenance
#: not proving it official, so the counter does not move.
CONDITION2_PREFIX = "condition2 refused the cycle"

#: A reason that opens with a name (a path, a tag): the name is looked for
#: inside the sentence instead of at its start.
STOP_WORDS_INSIDE: Tuple[Tuple[str, str], ...] = (
    (
        "have no zero-shot answer",
        "des documents du panneau n’avaient pas de réponse du zero-shot : il "
        "n’y avait rien à comparer",
    ),
    (
        "have no harvested state",
        "des documents du panneau n’avaient pas de rapport : il faut écrire "
        "les rapports d’abord",
    ),
    (
        "was judged against the zero-shot prompt",
        "les deux côtés ont été jugés contre deux consignes de zero-shot "
        "différentes : une comparaison lit une seule consigne — il faut juger "
        "les deux côtés contre les mêmes réponses, ou ouvrir une nouvelle série",
    ),
    (
        "declared pin variant is not a series cycle",
        "le cycle comparé déclare une variante du code des actes : ce n’est pas "
        "un cycle de la série, la comparaison est refusée",
    ),
    (
        "pipeline record is not an object",
        "l’enregistrement du cycle comparé n’est pas un objet lisible : la "
        "comparaison est refusée",
    ),
)
#: A word of a recorded sentence that carries a folder: a seat's path is
#: nobody's reading, and names folders the reader does not have.
_PATH_TOKEN = re.compile(r"\S*[\\/]\S*")

#: The forms a reader was given, by the name the measure recorded.
FORM_WORDS: Dict[str, str] = {
    "pipeline": "notre rapport",
    "report": "notre rapport",
    "generic": "la consigne générale",
    "zeroshot": "la consigne générale",
    "mapped": "la question bien posée",
}


# ---------------------------------------------------------------------------
# Reading the records
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Answer:
    """One zero-shot answer, as the arm stored it."""

    text: str
    model: Optional[str]
    prompt: Optional[str]
    prompt_sha: Optional[str]


@dataclass(frozen=True)
class Family:
    """One judge family's consensus: its record and one row per document."""

    name: str
    directory: Path
    meta: Mapping[str, Any]
    rows: Dict[str, Mapping[str, Any]]

    @property
    def family(self) -> str:
        value = self.meta.get("judge_family")
        return str(value) if value else self.name

    @property
    def model(self) -> str:
        value = self.meta.get("judge_model")
        return str(value) if value else "modèle non enregistré"

    @property
    def passes(self) -> Optional[int]:
        """How many readings the consensus was built on."""
        names = self.meta.get("consensus_of")
        if isinstance(names, list) and names:
            return len(names)
        for row in self.rows.values():
            found = _consensus(row).get("passes")
            if isinstance(found, int) and not isinstance(found, bool):
                return found
        return None


@dataclass
class Dossier:
    """Everything the pages are written from."""

    tag: str
    cycle_dir: Path
    frozen_at: str
    texts: Dict[str, str]
    order: List[str]
    labels: Dict[str, str]
    panel_file: Optional[Path]
    families: List[Family]
    record: Optional[Mapping[str, Any]]
    comparator_dir: Optional[Path]
    comparator: Dict[str, Answer]
    comparator_prompt: str
    witness_dir: Optional[Path]
    witness: Dict[str, Answer]
    witness_prompt: str
    reader: Optional[Mapping[str, Any]]
    gaps_html: Optional[str]
    notices: List[str] = field(default_factory=list)
    unjudged: List[str] = field(default_factory=list)
    other_model: List[str] = field(default_factory=list)
    gaps: List[Gap] = field(default_factory=list)
    states_loaded: int = 0
    #: What the corpus calls each document, by id; ``unnamed`` says why the
    #: others have no name, or ``None`` when they all have one.
    names: Dict[str, str] = field(default_factory=dict)
    unnamed: Optional[str] = None
    #: The document itself, as the state holds it (``raw_text``), by id.
    documents: Dict[str, str] = field(default_factory=dict)

    def judged(self) -> List[str]:
        """The documents at least one family read."""
        return [
            doc
            for doc in self.order
            if any(doc in family.rows for family in self.families)
        ]

    def pipeline_model(self) -> Optional[str]:
        return (
            _text(self.families[0].meta.get("pipeline_model"))
            if self.families
            else None
        )


def fingerprint(text: str) -> str:
    """The fingerprint of a text — the bytes a judge's prompt carried."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _shown(path: Path) -> str:
    """A path as its reader meets it: checkout-relative inside the checkout."""
    try:
        return path.resolve().relative_to(_common.REPO_ROOT.resolve()).as_posix()
    except ValueError:
        return str(path)


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _int(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _text(value: object) -> Optional[str]:
    return str(value) if isinstance(value, str) and value else None


def _mapping(value: object, *keys: str) -> Mapping[str, Any]:
    """The mapping at ``keys`` under ``value``, or the empty one."""
    current: object = value
    for key in keys:
        if not isinstance(current, Mapping):
            return {}
        current = current.get(key)
    return current if isinstance(current, Mapping) else {}


def _load(path: Path, piece: Piece) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Inconsistent(
            piece, f"{_shown(path)} cannot be read as JSON ({type(exc).__name__})"
        ) from exc


def _consensus(row: Mapping[str, Any]) -> Mapping[str, Any]:
    return _mapping(row, "consensus")


def _kept(row: Mapping[str, Any]) -> List[Mapping[str, Any]]:
    return [item for item in row.get("kept") or [] if isinstance(item, Mapping)]


def _severe(row: Mapping[str, Any]) -> List[Mapping[str, Any]]:
    return [item for item in _kept(row) if item.get("severity") == SEVERE]


def _credits(row: Mapping[str, Any]) -> List[Mapping[str, Any]]:
    return [item for item in _kept(row) if str(item.get("code") or "").startswith("S")]


def _label_key(label: str) -> Tuple[int, int]:
    """Panel labels first, by position; then file-order labels, by rank."""
    match = re.fullmatch(r"([a-z]+)(\d+)", label)
    if match is None:
        return (2, 0)
    return (0 if match.group(1) == "d" else 1, int(match.group(2)))


def _recorded_path(value: object) -> Optional[Path]:
    """A path a record names: absolute, or relative to the checkout."""
    text = _text(value)
    if text is None:
        return None
    path = Path(text)
    return path if path.is_absolute() else _common.REPO_ROOT / path


def recorded_comparator_prompt(record: Mapping[str, Any]) -> str:
    """The comparator's brief a family's record names, ``unstamped`` when it
    names none — the judge's own reading (#4026), read here without
    importing the judge: that module loads the pipeline runtime and the
    ``.env``. Pinned to ``judge_panel.recorded_comparator_prompt`` by the test.
    """
    stamp = _mapping(record, "zeroshot_prompt").get("name")
    return str(stamp) if isinstance(stamp, str) and stamp else UNSTAMPED


def answer_brief(answer: Answer) -> str:
    """The brief an answer was stamped with; ``unstamped`` when none — the
    judge's reading (``judge_panel.zeroshot_record_prompt``), pinned by the
    test. It is never read ``generic``."""
    return answer.prompt or UNSTAMPED


def read_judged_text(cycle_dir: Path) -> Tuple[str, Dict[str, str]]:
    """The frozen texts of the cycle, each verified against its fingerprint.

    Read as the judge reads them (``read_text``: one newline convention),
    since the fingerprint is the one of that reading. A message names the
    entry, never the file: the file's name is the document's id.
    """
    folder = cycle_dir / JUDGED_TEXT_DIRNAME
    manifest_path = folder / JUDGED_TEXT_MANIFEST
    if not manifest_path.is_file():
        raise Missing(
            PIECE_REPORT,
            f"{_shown(manifest_path)} is not there — this cycle holds no "
            "frozen judged text",
        )
    manifest = _load(manifest_path, PIECE_REPORT)
    entries = _mapping(manifest, "documents")
    if not entries:
        raise Inconsistent(
            PIECE_REPORT,
            f"{_shown(manifest_path)} carries no document: the copy is not "
            "the one that was frozen",
        )
    texts: Dict[str, str] = {}
    for rank, (doc, entry) in enumerate(sorted(entries.items()), start=1):
        where = f"(entry {rank} of {len(entries)} in {JUDGED_TEXT_DIRNAME}/)"
        path = folder / f"{doc}.txt"
        if not isinstance(entry, Mapping) or not path.is_file():
            raise Missing(
                PIECE_REPORT,
                f"a document's frozen text is missing {where} — the copy is "
                "not the one that was frozen",
            )
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, ValueError) as exc:
            raise Inconsistent(
                PIECE_REPORT,
                f"a frozen text cannot be read {where} ({type(exc).__name__})",
            ) from exc
        if fingerprint(text) != entry.get("sha256"):
            raise Inconsistent(
                PIECE_REPORT,
                f"a frozen text does not reproduce its fingerprint {where} — "
                "the copy is not the one that was frozen",
            )
        texts[str(doc)] = text
    return str(manifest.get("frozen_at") or ""), texts


def find_families(
    results_root: Path, tag: str, names: Sequence[str]
) -> Dict[str, Path]:
    """The consensus folder of each judge family of the tag.

    A family that has several (a partial one, the one over every pass) is
    read by its largest. Without names, every family found is read; a name
    that has no folder is a missing piece.
    """
    pattern = re.compile(
        rf"^{re.escape(PASS_PREFIX)}_{re.escape(tag)}_(?P<judge>.+)_cons(?P<size>\d+)$"
    )
    found: Dict[str, Tuple[int, Path]] = {}
    if results_root.is_dir():
        for path in sorted(results_root.iterdir()):
            match = pattern.match(path.name) if path.is_dir() else None
            if match is None:
                continue
            judge = str(match.group("judge"))
            size = int(match.group("size"))
            if judge not in found or size > found[judge][0]:
                found[judge] = (size, path)
    directories: Dict[str, Path] = {}
    for judge in list(names) or sorted(found):
        if judge not in found:
            raise Missing(
                PIECE_JUDGES,
                f"no consensus of judge {judge!r} for tag {tag!r} under "
                f"{_shown(results_root)} — expected a folder "
                f"{PASS_PREFIX}_{tag}_{judge}_cons<N>",
            )
        directories[judge] = found[judge][1]
    if not directories:
        raise Missing(
            PIECE_JUDGES,
            f"no judge consensus for tag {tag!r} under {_shown(results_root)} "
            f"— expected folders {PASS_PREFIX}_{tag}_<judge>_cons<N>",
        )
    return directories


def read_family(name: str, directory: Path) -> Family:
    """One family's consensus: its record and the row of each document."""
    meta_path = directory / META_FILENAME
    if not meta_path.is_file():
        raise Missing(
            PIECE_JUDGES,
            f"{_shown(meta_path)} is not there — the consensus cannot say "
            "which judge produced these rows",
        )
    meta = _load(meta_path, PIECE_JUDGES)
    if not isinstance(meta, Mapping):
        raise Inconsistent(PIECE_JUDGES, f"{_shown(meta_path)} is not an object")
    rows: Dict[str, Mapping[str, Any]] = {}
    for path in sorted(directory.glob("*.json")):
        if path.name in NON_ROW_FILES:
            continue
        row = _load(path, PIECE_JUDGES)
        if not isinstance(row, Mapping) or not isinstance(row.get("kept"), list):
            raise Inconsistent(
                PIECE_JUDGES,
                f"{_shown(path)} is not a consensus row (no kept list)",
            )
        rows[str(row.get("opaque_id") or path.stem)] = row
    if not rows:
        raise Missing(PIECE_JUDGES, f"{_shown(directory)} holds no document row")
    return Family(name=name, directory=directory, meta=meta, rows=rows)


def check_fingerprints(
    texts: Mapping[str, str],
    answers: Optional[Mapping[str, Answer]],
    families: Sequence[Family],
    labels: Mapping[str, str],
) -> None:
    """The texts shown are the ones each family read.

    A family records the fingerprint of every judged text and of every
    compared zero-shot it was given (``judge_panel``). A family that
    recorded them and read others is another cycle's consensus: refused.
    """
    for family in families:
        recorded = _mapping(family.meta, "judged_text", "sha256")
        for doc, text in texts.items():
            if doc in recorded and recorded[doc] != fingerprint(text):
                raise Inconsistent(
                    PIECE_JUDGES,
                    f"judge {family.name!r} read another text than the frozen "
                    f"one of {labels[doc]} — another cycle's consensus under "
                    "this tag?",
                )
        if answers is None:
            continue
        compared = _mapping(family.meta, "zeroshot_input", "fingerprint")
        for doc, answer in answers.items():
            if doc in compared and compared[doc] != fingerprint(answer.text):
                raise Inconsistent(
                    PIECES["comparator"],
                    f"judge {family.name!r} compared {labels[doc]} with another "
                    "zero-shot answer than the one in this folder",
                )


def read_arm(
    directory: Path, docs: Sequence[str], piece: Piece
) -> Tuple[Dict[str, Answer], List[str]]:
    """The answers of a zero-shot arm for the cycle's documents, and the
    documents it holds none for."""
    answers: Dict[str, Answer] = {}
    absent: List[str] = []
    for doc in docs:
        path = directory / f"{doc}.json"
        if not path.is_file():
            absent.append(doc)
            continue
        record = _load(path, piece)
        answer = record.get("answer") if isinstance(record, Mapping) else None
        if not isinstance(answer, str) or not answer.strip():
            absent.append(doc)
            continue
        provenance = _mapping(record, "provenance")
        answers[doc] = Answer(
            text=answer,
            model=_text(provenance.get("model")),
            prompt=_text(provenance.get("prompt_name")),
            prompt_sha=_text(provenance.get("prompt_sha256")),
        )
    if not answers:
        raise Missing(
            piece,
            f"{_shown(directory)} holds no answer for the documents of the cycle",
        )
    return answers, absent


def arm_brief(answers: Mapping[str, Answer], piece: Piece, directory: Path) -> str:
    """The one brief an arm's answers were given. A folder that mixes two is
    no single question."""
    stamps = {(answer_brief(answer), answer.prompt_sha) for answer in answers.values()}
    if len(stamps) > 1:
        names = sorted({name for name, _sha in stamps})
        raise Inconsistent(
            piece,
            f"{_shown(directory)} mixes briefs ({', '.join(names)}): one "
            "question was asked, or the folder is no single arm",
        )
    return next(iter(stamps))[0]


def check_comparator(
    comparator: Mapping[str, Answer],
    directory: Path,
    families: Sequence[Family],
) -> str:
    """The compared zero-shot is the one the judges read, under the brief
    they recorded."""
    piece = PIECES["comparator"]
    recorded = sorted({recorded_comparator_prompt(family.meta) for family in families})
    if any(not same_comparator(one, other) for one, other in combinations(recorded, 2)):
        raise Inconsistent(
            piece,
            "the judge families compared against different briefs ("
            + ", ".join(recorded)
            + ")",
        )
    given = arm_brief(comparator, piece, directory)
    judged = recorded[0] if recorded else UNSTAMPED
    if not same_comparator(given, judged):
        raise Inconsistent(
            piece,
            f"{_shown(directory)} holds answers to the brief {given!r}; the "
            f"judges compared against {judged!r}",
        )
    return given


def check_witness(witness: Mapping[str, Answer], directory: Path) -> str:
    """The witness must be a well-posed question, and one question.

    An arm stamps each answer with its brief. A folder whose answers carry
    the generic brief is the compared zero-shot, not the witness; one that
    carries none cannot say which question was asked.
    """
    piece = PIECES["witness"]
    given = arm_brief(witness, piece, directory)
    if given == GENERIC:
        raise Inconsistent(
            piece,
            f"{_shown(directory)} holds answers to the generic brief: it is "
            "the compared zero-shot, not the well-posed one",
        )
    if given == UNSTAMPED:
        raise Inconsistent(
            piece,
            f"{_shown(directory)} holds answers that carry no brief (recorded "
            "before the arm stamped them): the dossier cannot say which "
            "question was asked",
        )
    return given


def read_reader(path: Path) -> Mapping[str, Any]:
    """The table of the reader-alone measure (``reader_alone.py``)."""
    data = _load(path, PIECES["reader"])
    if not isinstance(data, Mapping) or not isinstance(data.get("table"), list):
        raise Inconsistent(
            PIECES["reader"],
            f"{_shown(path)} carries no reader table — expected the table.json "
            "of the reader-alone measure",
        )
    return data


def is_notice(cycle_dir: Path, doc: str) -> bool:
    """Whether the record classifies the document as non-argumentative.

    Read on the state, by the production vocabulary (the one rule,
    ``record_outcome``), never on the prose. A seat that holds no state for
    the document answers ``False``: the instrument does not invent the branch.
    """
    states = cycle_dir / "states"
    if not _common.state_path(states, doc).is_file():
        return False
    try:
        from scripts.panel.non_argumentative_notice_render import record_outcome

        state = _common.load_state(states, doc)
    except (ImportError, OSError, ValueError) as exc:
        raise Inconsistent(
            PIECE_JUDGES,
            "the state of a document of this cycle cannot say whether it is "
            f"a notice ({type(exc).__name__})",
        ) from exc
    return record_outcome(state).get("classification") == NON_ARGUMENTATIVE


def state_document(states: Path, doc: str) -> Optional[str]:
    """The document as the state holds it (``raw_text``): what the judges'
    quotes are checked against. ``None`` when the state keeps none."""
    try:
        state = _common.load_state(states, doc)
    except (OSError, ValueError):
        return None
    if not isinstance(state, Mapping):
        return None
    text = state.get("raw_text")
    if not (isinstance(text, str) and text.strip()):
        text = _mapping(state, "state").get("raw_text")
    return text if isinstance(text, str) and text.strip() else None


def _ordered_gaps(found: Sequence[Gap], labels: Mapping[str, str]) -> List[Gap]:
    """Whole pieces first, in the dossier's order; then by document, in page
    order."""
    rank = {label: _label_key(label) for label in labels.values()}
    return sorted(
        set(found),
        key=lambda gap: (
            gap.label is not None,
            list(PIECES).index(gap.piece.name),
            rank.get(gap.label or "", (3, 0)),
        ),
    )


def collect(
    *,
    tag: str,
    cycle_dir: Path,
    results_root: Path,
    judges: Sequence[str],
    witness_dir: Optional[Path],
    zeroshot_dir: Optional[Path],
    reader_path: Optional[Path],
    gaps_path: Path,
    panel_file: Optional[Path],
    waived: Sequence[str],
) -> Dossier:
    """Read every piece; a missing one that was not waived stops the run."""
    gone = set(waived)
    gaps: List[Gap] = []
    frozen_at, texts = read_judged_text(cycle_dir)
    try:
        panel, panel_path = _common.resolve_panel(cycle_dir, panel_file)
    except ValueError as exc:
        raise PanelRefused(str(exc)) from exc
    labels = _common.doc_labels(sorted(texts), panel)
    order = sorted(texts, key=lambda doc: _label_key(labels[doc]))
    if len(set(labels.values())) != len(labels):
        raise Inconsistent(
            PIECE_REPORT, "two documents received one label — the panel repeats one"
        )

    record_path = cycle_dir / CYCLE_RECORD
    record: Optional[Mapping[str, Any]] = None
    if record_path.is_file():
        loaded = _load(record_path, PIECES["cycle-record"])
        if not isinstance(loaded, Mapping):
            raise Inconsistent(
                PIECES["cycle-record"], f"{_shown(record_path)} is not an object"
            )
        record = loaded
    elif "cycle-record" in gone:
        gaps.append(Gap(PIECES["cycle-record"], None))
    else:
        raise Missing(PIECES["cycle-record"], f"{_shown(record_path)} is not there")

    directories = find_families(results_root, tag, judges)
    families = [read_family(name, directories[name]) for name in sorted(directories)]
    check_fingerprints(texts, None, families, labels)

    comparator_dir = zeroshot_dir or _recorded_path((record or {}).get("zeroshot_dir"))
    comparator: Dict[str, Answer] = {}
    comparator_prompt = UNSTAMPED
    if comparator_dir is not None and comparator_dir.is_dir():
        comparator, _ = read_arm(comparator_dir, order, PIECES["comparator"])
        comparator_prompt = check_comparator(comparator, comparator_dir, families)
        check_fingerprints(texts, comparator, families, labels)
    elif "comparator" in gone:
        comparator_dir = None
        gaps.append(Gap(PIECES["comparator"], None))
    else:
        raise Missing(
            PIECES["comparator"],
            "no folder of the compared zero-shot — none given, "
            + (
                f"and {_shown(comparator_dir)} is not a folder"
                if comparator_dir is not None
                else "and the record of the cycle names none"
            ),
        )

    witness: Dict[str, Answer] = {}
    witness_prompt = UNSTAMPED
    if witness_dir is not None and witness_dir.is_dir():
        witness, _ = read_arm(witness_dir, order, PIECES["witness"])
        witness_prompt = check_witness(witness, witness_dir)
    elif "witness" in gone:
        witness_dir = None
        gaps.append(Gap(PIECES["witness"], None))
    else:
        raise Missing(
            PIECES["witness"],
            "no folder of the well-posed zero-shot — "
            + (
                f"{_shown(witness_dir)} is not a folder"
                if witness_dir is not None
                else "none was given (--witness-dir)"
            ),
        )

    reader: Optional[Mapping[str, Any]] = None
    if reader_path is not None and reader_path.is_file():
        reader = read_reader(reader_path)
    elif "reader" in gone:
        gaps.append(Gap(PIECES["reader"], None))
    else:
        raise Missing(
            PIECES["reader"],
            "no table of the reader's measure — "
            + (
                f"{_shown(reader_path)} is not a file"
                if reader_path is not None
                else "none was given (--reader)"
            ),
        )

    gaps_html: Optional[str] = None
    if gaps_path.is_file():
        try:
            source = gaps_path.read_text(encoding="utf-8")
        except (OSError, ValueError) as exc:
            raise Inconsistent(
                PIECES["gaps"],
                f"{_shown(gaps_path)} cannot be read ({type(exc).__name__})",
            ) from exc
        if not source.strip():
            raise Inconsistent(PIECES["gaps"], f"{_shown(gaps_path)} is empty")
        gaps_html = demote_headings(render_markdown(source))
    elif "gaps" in gone:
        gaps.append(Gap(PIECES["gaps"], None))
    else:
        raise Missing(
            PIECES["gaps"],
            f"{_shown(gaps_path)} is not a file — the table of what is left "
            "was not written yet",
        )

    # A document the record declares non-argumentative gets a notice, not a
    # report: no judge and no zero-shot was asked for it, so none is a gap.
    states = cycle_dir / "states"
    with_state = [doc for doc in order if _common.state_path(states, doc).is_file()]
    notices = [doc for doc in with_state if is_notice(cycle_dir, doc)]
    documents = {
        doc: text
        for doc in with_state
        if (text := state_document(states, doc)) is not None
    }
    judged = [doc for doc in order if any(doc in family.rows for family in families)]
    unjudged = [doc for doc in order if doc not in judged and doc not in notices]
    if comparator_dir is not None:
        gaps.extend(
            Gap(PIECES["comparator"], labels[doc])
            for doc in judged
            if doc not in comparator
        )
    if witness_dir is not None:
        gaps.extend(
            Gap(PIECES["witness"], labels[doc]) for doc in judged if doc not in witness
        )
    gaps.extend(Gap(PIECE_JUDGES, labels[doc]) for doc in unjudged)
    pipeline_model = _text(families[0].meta.get("pipeline_model"))
    other_model = [
        labels[doc]
        for doc in judged
        if doc in witness
        and witness[doc].model is not None
        and pipeline_model is not None
        and witness[doc].model != pipeline_model
    ]
    return Dossier(
        tag=tag,
        cycle_dir=cycle_dir,
        frozen_at=frozen_at,
        texts=texts,
        order=order,
        labels=labels,
        panel_file=panel_path,
        families=families,
        record=record,
        comparator_dir=comparator_dir,
        comparator=comparator,
        comparator_prompt=comparator_prompt,
        witness_dir=witness_dir,
        witness=witness,
        witness_prompt=witness_prompt,
        reader=reader,
        gaps_html=gaps_html,
        notices=notices,
        unjudged=unjudged,
        other_model=other_model,
        gaps=_ordered_gaps(gaps, labels),
        states_loaded=len(with_state),
        documents=documents,
    )


# ---------------------------------------------------------------------------
# The names of the documents
# ---------------------------------------------------------------------------

#: What the child that reads the names runs. It decrypts the corpus the way
#: the judge does (``load_extract_definitions`` with the derived key, the
#: documents expanded by the batch's own rule), keeps it in memory, and ends
#: with one line: the name each asked-for document's source carries, and its
#: rank when the source was cut in several extracts. Nothing is written
#: anywhere. The passphrase is read from the checkout's ``.env`` into a local
#: variable — never into an environment.
_NAMES_CHILD = r"""
import json, os, re, sys
from collections import Counter
from pathlib import Path

NO_KEY, REFUSED, NO_SALT = 3, 4, 5


def main() -> int:
    root = Path(sys.argv[1])
    wanted = set(json.loads(sys.argv[2]))
    from dotenv import dotenv_values

    values = dotenv_values(dotenv_path=str(root / ".env")) if (root / ".env").is_file() else {}
    passphrase = os.environ.get("TEXT_CONFIG_PASSPHRASE") or values.get("TEXT_CONFIG_PASSPHRASE")
    salt = os.environ.get("OPAQUE_ID_SALT") or values.get("OPAQUE_ID_SALT")
    values.clear()
    if not passphrase:
        return NO_KEY
    if not salt or not salt.strip():
        return NO_SALT
    os.environ["OPAQUE_ID_SALT"] = salt
    from argumentation_analysis.core.io_manager import load_extract_definitions
    from argumentation_analysis.core.utils.crypto_utils import derive_encryption_key
    from cryptography.fernet import InvalidToken
    from scripts.dataset.run_corpus_batch import ENCRYPTED_PATH, expand_corpus

    key = derive_encryption_key(passphrase)
    if not key:
        return REFUSED
    try:
        definitions = load_extract_definitions(
            config_file=ENCRYPTED_PATH,
            b64_derived_key=key.decode("utf-8"),
            raise_on_decrypt_error=True,
        )
    except InvalidToken:
        return REFUSED
    docs, _omitted, _skipped = expand_corpus(list(definitions), 0, None)
    extracts = Counter(str(doc.get("source_opaque_id") or "") for doc in docs)
    records = {}
    for doc in docs:
        name = str(doc.get("opaque_id") or "")
        if name not in wanted:
            continue
        match = re.search(r"_ext(\d+)$", name)
        records[name] = {
            "source_name": str(doc.get("source_name") or ""),
            "extract": int(match.group(1)) + 1 if match else 0,
            "extracts": extracts[str(doc.get("source_opaque_id") or "")],
        }
    print("NAMES " + json.dumps(records, ensure_ascii=False))
    return 0


raise SystemExit(main())
"""

#: What Python needs to start: the boot variables, never one a producer could
#: read. The same list as ``act_replay_fidelity._BOOT_ENV_KEYS``, copied: this
#: producer stays light.
_BOOT_ENV_KEYS = (
    "SYSTEMROOT",
    "WINDIR",
    "PATH",
    "TEMP",
    "TMP",
    "COMSPEC",
    "PATHEXT",
    "USERPROFILE",
    "HOMEDRIVE",
    "HOMEPATH",
    "HOME",
    "APPDATA",
    "LOCALAPPDATA",
    "LANG",
    "LC_ALL",
    "TZ",
    "NUMBER_OF_PROCESSORS",
)


def document_name(record: Mapping[str, Any]) -> str:
    """What a document is called: the name the corpus gives its source, and
    its rank when that source was cut in several extracts. Empty when the
    corpus gives none — nothing is invented in its place."""
    source = str(record.get("source_name") or "").strip()
    if not source:
        return ""
    extracts, rank = _int(record.get("extracts")), _int(record.get("extract"))
    if extracts > 1 and rank:
        return "{} — extrait {} sur {}".format(source, rank, extracts)
    return source


def _names_command(docs: Sequence[str]) -> List[str]:
    return [
        sys.executable,
        "-c",
        _NAMES_CHILD,
        str(_common.REPO_ROOT),
        json.dumps(list(docs)),
    ]


def _child_env() -> Dict[str, str]:
    """The environment the child starts with: the boot variables, the path of
    the checkout, and the passphrase only when the seat's own environment
    already holds it."""
    env = {name: os.environ[name] for name in _BOOT_ENV_KEYS if os.environ.get(name)}
    for name in ("TEXT_CONFIG_PASSPHRASE", "OPAQUE_ID_SALT"):
        if os.environ.get(name):
            env[name] = os.environ[name]
    env["PYTHONPATH"] = str(_common.REPO_ROOT)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def read_names(docs: Sequence[str]) -> Tuple[Dict[str, str], Optional[str]]:
    """The name of each document, and why the others have none (``None`` when
    they all have one).

    Read at run time by a child interpreter that lives only for that: this
    process loads no runtime of the pipeline and changes no key of its
    environment — the loader of the corpus puts the ``.env`` into the
    environment of whoever imports it (measured: 31 keys), and the dossier
    must not. Nothing the child wrote on its error stream reaches the
    terminal.
    """
    if not docs:
        return {}, None
    unreadable = "les noms n’ont pas pu être lus"
    try:
        done = subprocess.run(
            _names_command(docs),
            cwd=str(_common.REPO_ROOT),
            env=_child_env(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
            timeout=NAMES_BUDGET,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {}, "{} ({})".format(unreadable, type(exc).__name__)
    if done.returncode == NAMES_NO_KEY:
        return {}, NO_KEY
    if done.returncode == NAMES_REFUSED:
        return {}, KEY_REFUSED
    if done.returncode == NAMES_NO_SALT:
        return {}, NO_OPAQUE_SALT
    lines = [line for line in done.stdout.splitlines() if line.startswith(NAMES_PREFIX)]
    if done.returncode != 0 or len(lines) != 1:
        return {}, "{} (exit {})".format(unreadable, done.returncode)
    try:
        records = json.loads(lines[0][len(NAMES_PREFIX) :])
    except ValueError:
        return {}, "{} (réponse illisible)".format(unreadable)
    names: Dict[str, str] = {}
    for doc in docs:
        record = records.get(doc) if isinstance(records, Mapping) else None
        if isinstance(record, Mapping):
            name = document_name(record)
            if name:
                names[doc] = name
    missing = [doc for doc in docs if doc not in names]
    if not missing:
        return names, None
    return names, (
        "{} document{} sur {} n’{} pas de nom dans le corpus de ce siège".format(
            len(missing),
            _plural(len(missing), "", "s"),
            len(docs),
            "a" if len(missing) == 1 else "ont",
        )
    )


# ---------------------------------------------------------------------------
# The words
# ---------------------------------------------------------------------------


def state_words(state: object) -> Tuple[str, str]:
    """The words of a state. One this producer does not know is refused: the
    grid moved, and a code without its words must not reach the page."""
    key = str(state or UNPARSED)
    if key not in STATE_WORDS:
        raise Inconsistent(
            PIECE_JUDGES,
            f"state {key!r} has no words in this producer — add them before "
            "the dossier shows it",
        )
    return STATE_WORDS[key]


def code_words(code: object) -> str:
    key = str(code or "")
    if key not in CODE_WORDS:
        raise Inconsistent(
            PIECE_JUDGES,
            f"item code {key!r} has no words in this producer — add them "
            "before the dossier shows it",
        )
    return CODE_WORDS[key]


def prompt_words(name: str) -> str:
    if name in PROMPT_WORDS:
        return PROMPT_WORDS[name]
    return f"une consigne enregistrée sous le nom « {name} »"


def form_words(name: object) -> str:
    key = str(name or "")
    if key in FORM_WORDS:
        return FORM_WORDS[key]
    return f"un texte enregistré sous le nom « {key} »"


def votes_line(consensus: Mapping[str, Any]) -> str:
    """What the readings said: how many, the bar that decided, and the
    readings that are missing.

    The judges' verdict is the majority of the readings that could be READ
    (``judge_panel.state_from_votes``: more than half of ``parsed``); ``need``
    — the majority of the readings ASKED — is what keeps an item. Printed
    side by side without their roles (``3 sur 4 … la majorité est à 4``) the
    two bars read as a contradiction: each is said for what it decides.
    """
    votes = _mapping(consensus, "votes")
    parsed = _int(votes.get("parsed"))
    # The consolidation bar travels inside the votes; an older row may carry
    # it at the level of the consensus alone.
    need = _int(votes.get("need")) or _int(consensus.get("need"))
    asked = _int(consensus.get("passes"))
    parts = [
        "{} sur {} retiennent un apport".format(_int(votes.get("core")), parsed),
        "{} sur {} une faute grave".format(_int(votes.get("severe")), parsed),
    ]
    missing = asked - parsed if asked > parsed else 0
    if need and parsed < need:
        # Too few readings were read for any verdict: none was given.
        parts.append("il en fallait {} pour conclure".format(need))
    elif missing:
        parts.append(
            "le verdict s’est joué sur les lectures lues, à la majorité : "
            "{}".format(verdict_bar(parsed))
        )
        parts.append("un point est retenu à partir de {} lectures".format(need))
    elif need:
        # Every reading was read: the two bars are one.
        parts.append("la majorité est à {}".format(need))
    if missing:
        parts.append(
            "{} lecture{} sur {} n’{} pas pu être lue{}".format(
                missing,
                _plural(missing, "", "s"),
                asked,
                "a" if missing == 1 else "ont",
                _plural(missing, "", "s"),
            )
        )
    return " · ".join(parts)


def verdict_bar(parsed: int) -> int:
    """The least number of readings that is the majority of ``parsed``
    readings — the bar the judges' verdict is decided at."""
    return parsed // 2 + 1


def _plural(count: int, one: str, many: str) -> str:
    return many if count > 1 else one


def _when(value: object) -> str:
    """A recorded instant as a reader meets it."""
    return str(value or "").replace("T", " ").replace("+00:00", " UTC")


# ---------------------------------------------------------------------------
# The pages
# ---------------------------------------------------------------------------

CSS = """
:root { --ink: #1f1c17; --paper: #fbf9f4; --line: #d8d0c0; --soft: #5f584c;
        --accent: #6a4b25; --warn: #8a2a1a; --warnbg: #fbede8; --tint: #f1ece1; }
* { box-sizing: border-box; }
body { margin: 0; background: var(--paper); color: var(--ink);
       font: 17px/1.65 Georgia, "Iowan Old Style", "Times New Roman", serif; }
nav { position: sticky; top: 0; background: var(--paper); border-bottom: 1px solid var(--line);
      padding: 10px 28px; font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
      font-size: 15px; display: flex; gap: 1.4em; flex-wrap: wrap; }
nav a { color: var(--accent); text-decoration: none; }
nav a:hover { text-decoration: underline; }
main { max-width: 1120px; margin: 0 auto; padding: 28px 28px 90px; }
h1 { font-size: 2em; line-height: 1.2; margin: .3em 0 .5em; }
h2 { font-size: 1.4em; margin: 2.2em 0 .6em; border-bottom: 1px solid var(--line);
     padding-bottom: .25em; }
h3 { font-size: 1.12em; margin: 1.6em 0 .5em; }
h4 { font-size: 1em; margin: 1.4em 0 .5em; }
p, ul, ol { margin: 0 0 .9em; }
li { margin-bottom: .35em; }
.lead { font-size: 1.08em; }
.small { font-size: .88em; color: var(--soft); }
.docname { font-size: 1.02em; color: var(--soft); margin: -.35em 0 1.3em; }
table { border-collapse: collapse; width: 100%; margin: .4em 0 1.2em;
        font-family: system-ui, -apple-system, "Segoe UI", sans-serif; font-size: 15px;
        line-height: 1.45; }
th, td { border: 1px solid var(--line); padding: 9px 11px; vertical-align: top;
         text-align: left; }
th { background: var(--tint); font-weight: 600; }
td.doc { white-space: nowrap; font-weight: 600; }
td.doc .name { display: block; margin-top: 3px; font-size: 13px; font-weight: 400;
               color: var(--soft); white-space: normal; min-width: 16em; }
td.doc a { color: var(--accent); text-decoration: none; }
td.doc a:hover { text-decoration: underline; }
td.judged { background: #fffdf7; }
td.unjudged { color: var(--soft); }
.code { font-family: ui-monospace, Consolas, monospace; font-size: 12px;
        color: var(--soft); white-space: nowrap; }
.votes { display: block; margin-top: 4px; font-size: 13px; color: var(--soft); }
.thin { color: var(--warn); }
.legend { font-family: system-ui, -apple-system, "Segoe UI", sans-serif; font-size: 15px; }
.legend dt { font-weight: 600; margin-top: .7em; }
.legend dd { margin: 0; }
.warnbox { background: var(--warnbg); border: 1px solid var(--warn); color: var(--warn);
           padding: 12px 16px; margin: 1.2em 0 1.6em; border-radius: 4px; }
.warnbox strong { display: block; margin-bottom: .3em; }
.warnbox ul { margin: 0; padding-left: 1.2em; }
.warnbox li { margin-bottom: .15em; }
.facts { font-family: system-ui, -apple-system, "Segoe UI", sans-serif; font-size: 15.5px;
         padding-left: 1.2em; }
.side { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
        gap: 36px; align-items: start; }
@media (max-width: 900px) { .side { grid-template-columns: minmax(0, 1fr); } }
.coltitle { font-size: 1.1em; margin: 0 0 .2em; border: 0; padding: 0; }
.colsub { font-size: .88em; color: var(--soft); margin: 0 0 1em;
         font-family: system-ui, -apple-system, "Segoe UI", sans-serif; }
.text h1 { font-size: 1.35em; }
.text h2 { font-size: 1.22em; margin-top: 1.6em; }
.text h3 { font-size: 1.05em; margin-top: 1.5em; margin-bottom: .3em; }
.text h3.act { font-size: 1.3em; margin-top: 2.2em; padding-top: .5em;
               border-top: 1px solid var(--line); }
.text h4, .text h5, .text h6 { font-size: 1em; margin-top: 1.2em; }
.text table { font-size: 13.5px; }
.text pre, .text code { font-size: 13.5px; }
/* A report holds code blocks and long tokens: they wrap, they never push the
   page sideways (seen on a recorded cycle: the anchors of the analysis). */
.text pre { white-space: pre-wrap; overflow-wrap: anywhere; }
.text code { overflow-wrap: anywhere; }
.text table { max-width: 100%; }
.text td, .text th { overflow-wrap: anywhere; }
/* The document itself, under a fold: shown as it is held, never as markdown. */
.source { white-space: pre-wrap; font-size: 15.5px; }
.absent { color: var(--soft); font-style: italic; }
details { margin: .8em 0 1.4em; }
summary { cursor: pointer; font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
          font-size: 15px; color: var(--accent); }
.item { border-left: 3px solid var(--line); padding: 2px 0 2px 14px; margin: 0 0 1.1em; }
.item.grave { border-left-color: var(--warn); }
.kind { margin-bottom: .35em; font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
        font-size: 15px; }
blockquote { margin: 0 0 .45em; padding: 2px 0 2px 12px; border-left: 2px solid var(--line);
             color: #2a251d; }
.who { font-family: system-ui, -apple-system, "Segoe UI", sans-serif; font-size: 13px;
       color: var(--soft); display: block; }
.note { font-size: .9em; color: var(--soft); font-style: italic; margin-bottom: 0; }
.flag { font-size: .92em; color: var(--warn); }
.none { color: var(--soft); }
/* The provenance line of the render convention: on every page, whole, folded
   at the bottom — the reader meets the dossier first. */
details.provenance { margin: 2.6em 0 0; border-left: 3px solid var(--line);
                     padding: 2px 0 2px 12px; }
details.provenance summary { font-size: 12.5px; color: var(--soft); }
details.provenance pre { margin: .6em 0 0; font: 12.5px/1.5 system-ui, -apple-system,
                         "Segoe UI", sans-serif; color: var(--soft); white-space: pre-wrap;
                         overflow-wrap: anywhere; }
footer { margin-top: 4em; border-top: 1px solid var(--line); padding-top: 1em;
         font-size: .9em; color: var(--soft); }
""".strip()


def _e(value: object) -> str:
    """A text for an HTML page: every character it carries is inert."""
    return html.escape(str(value), quote=True)


#: A code element the renderer produced, and — inside it — the three entities
#: the escaping above wrote, written a second time by the renderer.
_CODE_ELEMENT = re.compile(r"(<code>)(.*?)(</code>)", re.DOTALL)
_ESCAPED_TWICE = re.compile(r"&amp;(amp|lt|gt);")


def _escaped_once_in_code(rendered: str) -> str:
    """Inside a code element, a character is escaped once, not twice.

    The renderer escapes the text of a code element itself. The source was
    already escaped, so ``<>(&)`` in a report came out ``&amp;lt;&amp;gt;
    (&amp;amp;)`` and the page printed ``&lt;&gt;(&amp;)`` instead — seen on
    a recorded cycle, in 5 pages of 10. Only the three entities the escaping
    wrote are unwound, in one pass: what remains is inert as before.
    """
    return _CODE_ELEMENT.sub(
        lambda match: match.group(1)
        + _ESCAPED_TWICE.sub(r"&\1;", match.group(2))
        + match.group(3),
        rendered,
    )


def render_markdown(source: str) -> str:
    """Markdown to HTML for a page anyone can open.

    The source is escaped FIRST: the library lets raw HTML through, and a
    report, an answer or a table must never bring a tag of its own into the
    page — the words are shown, never executed. Inside a code element the
    renderer escapes again: unwound once there (``_escaped_once_in_code``).
    """
    inert = html.escape(source, quote=False)
    rendered = str(markdown.markdown(inert, extensions=["tables", "fenced_code"]))
    return _escaped_once_in_code(rendered)


def demote_headings(rendered: str) -> str:
    """No heading of a text shown inside a page outranks the page's own
    third level. Only the tags the renderer produced are rewritten."""
    return re.sub(
        r"<h([12])>(.*?)</h\1>",
        lambda match: f"<h3>{match.group(2)}</h3>",
        rendered,
        flags=re.DOTALL,
    )


def _class_acts(rendered: str) -> str:
    """Give the report's act headings their own weight: a heading is
    rewritten only when it opens on the word ``Acte``."""
    return re.sub(
        r"<h3>(Acte [IVX]+\b[^<]*)</h3>",
        r'<h3 class="act">\1</h3>',
        rendered,
    )


def _provenance_html(provenance: str) -> str:
    """The provenance line of the render convention (#2353), whole, folded at
    the bottom of the page: eight lines of command are not what a reader
    opens a dossier for."""
    return (
        '<details class="provenance"><summary>Traçabilité — d’où vient cette page '
        "(quelle commande, quel code, combien d'appels de modèle)</summary>"
        "<pre>{}</pre></details>"
    ).format(_e(provenance))


def _page(title: str, body: str, nav: str, provenance: str) -> str:
    return (
        '<!DOCTYPE html>\n<html lang="fr">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{_e(title)}</title>\n<style>{CSS}</style>\n</head>\n"
        f"<body>\n<nav>{nav}</nav>\n<main>\n{body}\n"
        f"{_provenance_html(provenance)}\n</main>\n</body>\n</html>\n"
    )


def _link(label: str, target: str) -> str:
    return f'<a href="{_e(target)}">{_e(label)}</a>'


def page_name(label: str) -> str:
    """The file of a document's page. The label is the father's (#3910)."""
    return f"document-{label}.html"


def _said(who: str, quote: object) -> str:
    """A sentence quoted on the page, with who said it."""
    value = str(quote or "").strip()
    if not value:
        return ""
    text = _e(value)
    if not (value.startswith("«") and value.endswith("»")):
        text = f"«&#8239;{text}&#8239;»"
    return f'<blockquote><span class="who">{_e(who)}</span>{text}</blockquote>'


def _sentence(item: Mapping[str, Any]) -> str:
    """The sentence an item turns on: ours when we affirm, theirs when we are
    silent. Two items of one sentence are one fault found twice."""
    return str(item.get("pipeline_quote") or item.get("zeroshot_quote") or "").strip()


def _grave_sentences(dossier: Dossier, doc: str) -> Dict[str, Set[str]]:
    """The grave sentences each family kept on a document."""
    return {
        family.name: {_sentence(item) for item in _severe(family.rows[doc])} - {""}
        for family in dossier.families
        if doc in family.rows
    }


def found_by_both(dossier: Dossier, doc: str) -> Dict[Tuple[str, str], List[str]]:
    """For each grave sentence a family kept, the OTHER families that kept
    the same one — the fault is then found twice, and the reader is told.

    Keyed by the family AND the sentence: a sentence two families kept has
    two entries, and each names the other family, never its own.
    """
    kept = _grave_sentences(dossier, doc)
    return {
        (name, sentence): [
            other.family
            for other in dossier.families
            if other.name != name and sentence in kept.get(other.name, ())
        ]
        for name, sentences in kept.items()
        for sentence in sorted(sentences)
    }


def shared_faults(dossier: Dossier, doc: str) -> int:
    """The grave sentences at least two families kept on a document."""
    kept = list(_grave_sentences(dossier, doc).values())
    return sum(
        1
        for sentence in sorted(set().union(*kept))
        if sum(sentence in sentences for sentences in kept) >= 2
    )


def _support(item: Mapping[str, Any], family: Family) -> str:
    support = item.get("support")
    passes = family.passes
    if isinstance(support, int) and not isinstance(support, bool) and passes:
        return f" — retenue par {support} lectures sur {passes}"
    return ""


def _item_html(
    item: Mapping[str, Any], family: Family, grave: bool, also: Sequence[str]
) -> str:
    """One kept item: what it is in words, the code beside them, then the
    sentences it rests on."""
    code = str(item.get("code") or "")
    kind = code_words(code)
    if code.startswith("S") and code not in CORE_CODES:
        kind += " — ne compte pas dans le verdict"
    if code == "M1" and item.get("on_central_thesis"):
        kind += ", au centre du document"
    parts = [
        '<div class="item{}">'.format(" grave" if grave else ""),
        '<p class="kind">{} <span class="code">({})</span>{}</p>'.format(
            _e(kind), _e(code), _e(_support(item, family))
        ),
    ]
    if code == "M2":
        parts.append(_said("Notre rapport affirme", item.get("pipeline_quote")))
        parts.append(_said("Le document, lui, dit", item.get("document_quote")))
        parts.append(_said("Le zero-shot, lui, lit", item.get("zeroshot_quote")))
    elif code == "M1":
        parts.append(
            _said(
                "Le zero-shot remarque, et notre rapport n'en dit rien",
                item.get("zeroshot_quote"),
            )
        )
    else:
        parts.append(_said("Notre rapport dit", item.get("pipeline_quote")))
    if also:
        parts.append(
            '<p class="small">Relevée aussi par : {}.</p>'.format(_e(", ".join(also)))
        )
    note = str(item.get("note") or "").strip()
    if note:
        parts.append('<p class="note">Note du juge : {}</p>'.format(_e(note)))
    parts.append("</div>")
    return "".join(parts)


def _flags(row: Mapping[str, Any]) -> str:
    """What the row records about the health of either text."""
    said: List[str] = []
    if row.get("pipeline_degraded") or row.get("pipeline_upstream_failed"):
        said.append(
            "Notre rapport est arrivé dégradé pour ce document : une étape de "
            "la chaîne n'a pas abouti."
        )
    empty = row.get("pipeline_empty_acts")
    if isinstance(empty, list) and empty:
        said.append(
            "{} acte{} de notre rapport {} vide{}.".format(
                len(empty),
                _plural(len(empty), "", "s"),
                "est" if len(empty) == 1 else "sont",
                _plural(len(empty), "", "s"),
            )
        )
    if row.get("zeroshot_truncated"):
        said.append("La réponse du zero-shot a été coupée avant sa fin.")
    return "".join('<p class="flag">{}</p>'.format(_e(line)) for line in said)


def _verdict(row: Mapping[str, Any]) -> str:
    """A verdict: the words, the code beside them, what it means, the votes."""
    short, meaning = state_words(row.get("state"))
    consensus = _consensus(row)
    parts = [
        '<p class="lead"><strong>{}</strong> <span class="code">({})</span></p>'.format(
            _e(short), _e(str(row.get("state")))
        ),
        "<p>{}</p>".format(_e(meaning)),
        '<p class="small">{}.</p>'.format(_e(votes_line(consensus))),
    ]
    if consensus.get("fragile"):
        parts.append(
            '<p class="small thin">Le verdict est mince : sur l’une des deux '
            "questions, la minorité atteint le tiers des lectures — un autre "
            "tirage pourrait le changer.</p>"
        )
    return "".join(parts)


def _gaps_box(gaps: Sequence[Gap], lead: str, with_scope: bool) -> str:
    """The red box that says what is missing, piece by piece. With a scope,
    a piece is said to be missing for no document, or for which ones: a
    dossier that went without a piece for one document only is incomplete
    too, and the first page is where it is said."""
    if not gaps:
        return ""
    by_piece: Dict[str, List[Optional[str]]] = {}
    for gap in gaps:
        by_piece.setdefault(gap.piece.name, []).append(gap.label)
    items: List[str] = []
    for name, labels in by_piece.items():
        words = _e(PIECES[name].words)
        if with_scope:
            scope = (
                "pour aucun des documents"
                if None in labels
                else "document " + ", ".join(str(label) for label in labels)
            )
            words += " — " + _e(scope)
        items.append("<li>{}</li>".format(words))
    return '<div class="warnbox"><strong>{}</strong><ul>{}</ul></div>'.format(
        _e(lead), "".join(items)
    )


def _witness_sub(dossier: Dossier, witness: Optional[Answer]) -> str:
    """The line under the zero-shot's title: its brief, and whose model."""
    words = prompt_words(dossier.witness_prompt)
    brief = _e(words[:1].upper() + words[1:]) + ", posée une seule fois"
    pipeline_model = dossier.pipeline_model()
    if witness is None:
        return '<p class="colsub">{}.</p>'.format(brief)
    if witness.model and witness.model == pipeline_model:
        return '<p class="colsub">{} — réponse du modèle {}, celui des rapports.</p>'.format(
            brief, _e(witness.model)
        )
    line = brief + "."
    if witness.model:
        line += " Réponse du modèle {}.".format(_e(witness.model))
        if pipeline_model is not None:
            line += (
                ' <span class="thin">Ce n’est pas le modèle qui a écrit les '
                "rapports ({}) : la comparaison n’est pas à modèle égal.</span>"
            ).format(_e(pipeline_model))
    return '<p class="colsub">{}</p>'.format(line)


def _document_fold(document: Optional[str]) -> str:
    """The document itself, under a fold: the judges quote it, and the reader
    has nothing to check a quote against without it."""
    if document is None:
        return (
            "<details><summary>Le document lui-même</summary>"
            '<p class="none">Le document n’est pas conservé dans ce dossier : '
            "les citations des juges ne peuvent pas être vérifiées ici.</p>"
            "</details>"
        )
    size = re.sub(r"\B(?=(\d{3})+$)", "\u202f", str(len(document)))
    return (
        "<details><summary>Le document lui-même — pour vérifier les citations "
        "({} signes)</summary>"
        '<div class="text source">{}</div></details>'
    ).format(size, _e(document))


def render_document(dossier: Dossier, doc: str, provenance: str) -> str:
    """One document's page."""
    label = dossier.labels[doc]
    rank = dossier.order.index(doc)
    nav = [_link("← Le dossier", INDEX_NAME)]
    if rank > 0:
        previous = dossier.labels[dossier.order[rank - 1]]
        nav.append("← " + _link("Document " + previous, page_name(previous)))
    if rank + 1 < len(dossier.order):
        following = dossier.labels[dossier.order[rank + 1]]
        nav.append(_link("Document " + following, page_name(following)) + " →")
    parts: List[str] = ["<h1>Document {}</h1>".format(_e(label))]
    # What the corpus calls it — a position in a panel says nothing to a
    # reader who has not read the panel file.
    name = dossier.names.get(doc)
    if name:
        parts.append('<p class="docname">{}</p>'.format(_e(name)))
    judged_sections = True
    if label.startswith("s"):
        parts.append(
            '<p class="small">Numéro dans l’ordre des fichiers : le fichier '
            "de panneau ne liste pas ce document, ou aucun n'a été lu.</p>"
        )
    parts.append(
        _gaps_box(
            [gap for gap in dossier.gaps if gap.label == label],
            "Il manque quelque chose pour ce document :",
            False,
        )
    )
    if doc in dossier.notices:
        read = any(doc in family.rows for family in dossier.families)
        parts.append(
            '<p class="lead">Le projet a classé ce document non argumentatif : '
            "d'après son propre enregistrement, ce n'est pas une argumentation "
            "à analyser. "
            + (
                "Un texte a pourtant été écrit pour lui dans ce cycle, et des "
                "juges l'ont lu : leur verdict est montré tel quel, et il "
                "n'entre pas dans les totaux de la première page.</p>"
                if read
                else "Aucun juge ne l'a lu ; le texte écrit pour lui est montré "
                "plus bas, et il n'entre dans aucun verdict.</p>"
            )
        )
        if not read:
            judged_sections = False
    elif doc in dossier.unjudged:
        parts.append(
            '<p class="lead">Aucun juge n’a lu ce document : il n’entre dans '
            "aucun verdict, et ce dossier ne dit pas pourquoi.</p>"
        )

    both = found_by_both(dossier, doc)
    if judged_sections:
        parts.append("<h2>Le verdict des juges</h2>")
    for number, family in enumerate(dossier.families, start=1):
        parts.append(
            "<section><h3>Juges {} — famille {}<br>"
            '<span class="small">{}</span></h3>'.format(
                number, _e(family.family), _e(family.model)
            )
        )
        row = family.rows.get(doc)
        if row is None:
            parts.append(
                '<p class="none">Ces juges n’ont pas lu ce document.</p></section>'
            )
            continue
        parts.append(_verdict(row))
        parts.append(_flags(row))
        grave = _severe(row)
        parts.append("<h4>Ce que ces juges ont trouvé grave</h4>")
        if grave:
            parts.extend(
                _item_html(
                    item,
                    family,
                    True,
                    both.get((family.name, _sentence(item)), []),
                )
                for item in grave
            )
        else:
            parts.append(
                '<p class="none">Aucune faute grave retenue par ces juges sur '
                "ce document.</p>"
            )
        credits = _credits(row)
        if credits:
            plural = _plural(len(credits), "", "s")
            parts.append(
                "<details><summary>Ce que ces juges retiennent en faveur de "
                "notre rapport ({} point{})</summary>".format(len(credits), plural)
            )
            parts.extend(_item_html(item, family, False, []) for item in credits)
            parts.append("</details>")
        parts.append("</section>")

    parts.append(_document_fold(dossier.documents.get(doc)))
    parts.append("<h2>Les deux textes, côte à côte</h2>")
    # A document the project classified non-argumentative: the frozen text is
    # not called a report — whether a report or a notice was written for it
    # is not for this producer to say.
    notice = doc in dossier.notices
    left = (
        '<section class="text"><h3 class="coltitle">{}</h3>'
        '<p class="colsub">{}</p>'.format(
            _e("Le texte gelé pour ce document" if notice else "Notre rapport"),
            _e(
                "Tel que le cycle l’a gelé."
                if notice
                else "Tel que les juges l’ont lu."
            ),
        )
        + _class_acts(demote_headings(render_markdown(dossier.texts[doc])))
        + "</section>"
    )
    compared = dossier.comparator.get(doc)
    compared_line = ""
    if compared is not None:
        compared_line = _e(prompt_words(dossier.comparator_prompt).capitalize())
        compared_line += (
            ". Réponse du modèle {}.".format(_e(compared.model))
            if compared.model
            else "."
        )
    compared_html = demote_headings(render_markdown(compared.text)) if compared else ""
    right: List[str]
    if dossier.witness_dir is None:
        # The piece is not in this dossier. The column says so and reads no
        # brief: the one it would read is the compared arm's.
        right = [
            "<section>",
            '<h3 class="coltitle">Le zero-shot — la question bien posée</h3>',
            '<p class="absent">La réponse du zero-shot à la question bien posée '
            "ne fait pas partie de ce dossier.</p>",
        ]
        if compared is not None:
            right.extend(
                [
                    '<h3 class="coltitle">Le zero-shot — celui que les juges ont '
                    "comparé</h3>",
                    '<p class="colsub">{}</p>'.format(compared_line),
                    '<div class="text">{}</div>'.format(compared_html),
                ]
            )
    else:
        witness = dossier.witness.get(doc)
        title = WITNESS_TITLES.get(dossier.witness_prompt, "Le zero-shot")
        right = [
            "<section>",
            '<h3 class="coltitle">Le zero-shot — {}</h3>'.format(_e(title)),
            _witness_sub(dossier, witness),
        ]
        if witness is None:
            right.append(
                '<p class="absent">La réponse du zero-shot manque pour ce '
                "document.</p>"
            )
        else:
            right.append(
                '<div class="text">{}</div>'.format(
                    demote_headings(render_markdown(witness.text))
                )
            )
        if compared is not None and (witness is None or compared.text != witness.text):
            right.append(
                "<details><summary>L’autre zero-shot — celui que les juges ont "
                "comparé</summary>"
            )
            right.append('<p class="small">{}</p>'.format(compared_line))
            right.append('<div class="text">{}</div>'.format(compared_html))
            right.append("</details>")
        elif compared is not None:
            right.append(
                '<p class="small">C’est aussi la réponse que les juges ont '
                "comparée.</p>"
            )
    right.append("</section>")
    parts.append('<div class="side">{}{}</div>'.format(left, "".join(right)))
    parts.append(
        "<footer>Page {} du dossier du cycle {} — rapport gelé le {}.</footer>".format(
            _e(label),
            _e(dossier.tag),
            _e(_when(dossier.frozen_at) or "date non enregistrée"),
        )
    )
    return _page(
        "Document {} — dossier".format(label), "".join(parts), "".join(nav), provenance
    )


def _reader_html(reader: Mapping[str, Any]) -> str:
    """The reader's measure: what it does, the counts, the two safeguards."""
    rows = [row for row in reader.get("table") or [] if isinstance(row, Mapping)]
    decoys = _mapping(reader, "decoys")
    parts: List[str] = [
        "<h2>Ce qu'un lecteur apprend du rapport seul</h2>",
        "<p>Un rapport sert-il à savoir ce que dit le document ? On le "
        "demande à des lecteurs qui ne l'ont pas lu. Pour chaque document, un "
        "modèle dresse la liste de ce que le texte cherche à faire admettre ; "
        "on y mêle deux affirmations d'autres documents — des leurres — et "
        "l'on montre le tout à un lecteur qui n'a reçu <strong>qu'un seul "
        "texte</strong> : notre rapport, ou une réponse du zero-shot. Pour "
        "chaque affirmation, le lecteur dit ce qu'un lecteur qui n'a que ce "
        "texte en apprend, et recopie la phrase qui le montre.</p>",
        "<ul><li>« Apprise » : le texte dit que le document soutient "
        "l'affirmation — et le lecteur cite la phrase ;</li>"
        "<li>« En partie » : le texte n'en dit qu'un morceau, ou y fait "
        "allusion sans la dire ;</li>"
        "<li>un « apprise » sans phrase du texte qui le montre est compté "
        "« rien » ;</li>"
        "<li>un leurre accepté : le lecteur dit que le texte lui a appris "
        "une affirmation d'un autre document.</li></ul>",
    ]
    if not rows:
        return "".join(parts) + '<p class="none">La table ne porte aucune ligne.</p>'
    parts.append(
        "<table><tr><th>Lecteur</th><th>Texte lu</th><th>Apprises</th>"
        "<th>En partie</th><th>Affirmations du document</th>"
        "<th>dont centrales, apprises</th><th>Leurres acceptés</th></tr>"
    )
    for row in rows:
        yes, total = _int(row.get("yes")), _int(row.get("total"))
        share = " ({} %)".format(round(100 * yes / total)) if total else ""
        accepted = decoys.get(str(row.get("reader") or ""))
        lure = (
            "{} sur {}".format(_int(accepted[0]), _int(accepted[1]))
            if isinstance(accepted, list) and len(accepted) == 2
            else "non enregistré"
        )
        centrale = _int(row.get("centrale"))
        centrale_text = (
            "{} sur {}".format(_int(row.get("centrale_yes")), centrale)
            if centrale
            else "—"
        )
        parts.append(
            "<tr><td>{}</td><td>{}</td><td>{}{}</td><td>{}</td><td>{}</td>"
            "<td>{}</td><td>{}</td></tr>".format(
                _e(row.get("reader")),
                _e(form_words(row.get("form"))),
                yes,
                _e(share),
                _int(row.get("partial")),
                total,
                _e(centrale_text),
                _e(lure),
            )
        )
    parts.append("</table>")
    agreement = reader.get("agreement")
    agree, compared = (
        (_int(agreement[0]), _int(agreement[1]))
        if isinstance(agreement, list) and len(agreement) == 2
        else (0, 0)
    )
    lured = [
        str(name)
        for name, counts in decoys.items()
        if isinstance(counts, list)
        and len(counts) == 2
        and _int(counts[0]) * 20 > _int(counts[1])
    ]
    if lured or (compared > 0 and agree * 5 < compared * 4):
        parts.append(
            '<p class="flag">Mesure refusée par ses propres garde-fous : '
            + (
                "un lecteur a accepté plus de 5 % de leurres"
                if lured
                else "les deux lecteurs s'accordent sur moins de 80 % des affirmations"
            )
            + ". Elle ne soutient aucune conclusion.</p>"
        )
    else:
        parts.append(
            "<p>Les deux garde-fous sont passés : aucun lecteur n'a accepté "
            "plus de 5 % de leurres, et les deux lecteurs s'accordent sur "
            + (
                "{} % des affirmations".format(round(100 * agree / compared))
                if compared
                else "leurs affirmations"
            )
            + " quand ils lisent le même texte.</p>"
        )
    return "".join(parts)


def _no_paths(sentence: str) -> str:
    """A recorded sentence without the paths in it."""
    return " ".join(_PATH_TOKEN.sub("…", sentence).split())


def stop_words(stopped: str) -> str:
    """Why the cycle stopped, in French. A reason this producer does not know
    is said as such: the sentence that was recorded is shown beside it."""
    if stopped.startswith(CONDITION2_PREFIX):
        return _condition2_words(stopped)
    for opening, words in STOP_WORDS:
        if stopped.startswith(opening):
            return words
    for inside, words in STOP_WORDS_INSIDE:
        if inside in stopped:
            return words
    return ""


def _condition2_words(stopped: str) -> str:
    """The reading of condition 2 stopped the cycle. Its exit code says which
    reading it is: refused (1), or held (3 — its provenance does not prove it
    official, so the counter does not move and the previous reading stays)."""
    if _recorded_code(stopped) == 3:
        return (
            "la lecture de la condition 2 — celle qui dit si le verdict "
            "progresse d’un cycle à l’autre — a été mise en attente : elle "
            "n’est pas officielle (sa provenance ne prouve pas deux familles "
            "de juges distinctes et une seule exécution), donc elle ne "
            "remplace pas la précédente et le compteur n’avance pas. Un cycle "
            "ne se dit pas terminé sur un compteur qu’il n’a pas pu lire"
        )
    return (
        "la lecture de la condition 2 — celle qui dit si le verdict progresse "
        "d’un cycle à l’autre — a refusé ce cycle : la comparaison des deux "
        "cycles a été refusée. Un cycle ne se dit pas terminé sur un "
        "compteur qu’il n’a pas pu lire"
    )


def _recorded_code(stopped: str) -> Optional[int]:
    """The exit code the cycle wrote in its own sentence (``(rc 3)``)."""
    match = re.search(r"\(rc (\d+)\)", stopped)
    return int(match.group(1)) if match else None


def _join(parts: Iterable[str]) -> str:
    """``A`` · ``A et B`` · ``A, B et C``."""
    named = list(parts)
    if len(named) < 2:
        return "".join(named)
    return ", ".join(named[:-1]) + " et " + named[-1]


def cycle_words(record: Mapping[str, Any]) -> List[str]:
    """How the cycle ended, from its own record: in French first, then the
    sentence the cycle wrote, in small — the coordinator reads it."""
    if not record:
        return []
    code = record.get("exit_code")
    if not _is_int(code):
        raise Inconsistent(
            PIECES["cycle-record"], "the record carries no exit code for the cycle"
        )
    if code not in EXIT_WORDS:
        raise Inconsistent(
            PIECES["cycle-record"],
            f"exit code {code} has no words in this producer — add them before "
            "the dossier shows it",
        )
    stopped = _text(record.get("stopped"))
    if code == 0 and not stopped:
        return []
    line = "Le cycle (une passe complète : les rapports de tous les documents, puis leur lecture par les juges) {}".format(
        EXIT_WORDS[code]
    )
    if not stopped:
        return [line + " — raison non enregistrée."]
    words = stop_words(stopped)
    if words:
        line += " : {}.".format(words)
    # The sentence the cycle wrote is the coordinator's: English, with the
    # project's names in it. It is one click away, not on the page.
    line += (
        ' <details class="small"><summary>{}</summary>'
        '<p class="small">« {} »</p></details>'.format(
            (
                "La raison, telle que le cycle l’a inscrite"
                if words
                else "La raison inscrite par le cycle, que ce dossier ne traduit pas"
            ),
            _e(_no_paths(stopped)),
        )
    )
    return [line]


def balance_lines(
    families: Sequence[Family],
    states: Mapping[str, Mapping[str, int]],
    grave: Mapping[str, int],
    shared: int,
    set_aside: int,
) -> Tuple[List[str], str]:
    """The balance a reader wants first: one sentence per judge family — how
    many verdicts in each state, how many severe faults kept — then what is
    found twice or counted apart. The table under it is the detail; the
    legend says what each state means."""
    said: List[str] = []
    for number, family in enumerate(families, start=1):
        counts = states.get(family.name) or {}
        total = sum(counts.values())
        if not total:
            continue
        named = ", ".join(
            "{} « {} »".format(counts[state], STATE_WORDS[state][0].lower())
            for state in STATE_WORDS
            if state in counts
        )
        kept = grave.get(family.name, 0)
        faults = (
            "{} faute{} grave{} retenue{}".format(
                kept,
                _plural(kept, "", "s"),
                _plural(kept, "", "s"),
                _plural(kept, "", "s"),
            )
            if kept
            else "aucune faute grave retenue"
        )
        said.append(
            "Juges {} — famille {} : sur {} verdict{}, {} ; {}.".format(
                number, family.family, total, _plural(total, "", "s"), named, faults
            )
        )
    tail = ""
    if set_aside:
        tail = "sans {} porté{} par un document classé non argumentatif".format(
            set_aside, _plural(set_aside, "", "s")
        )
    if shared and len(families) > 1:
        twice = "{} faute{} grave{} {} été relevée{} par {}".format(
            shared,
            _plural(shared, "", "s"),
            _plural(shared, "", "s"),
            "a" if shared == 1 else "ont",
            _plural(shared, "", "s"),
            "les deux familles" if len(families) == 2 else "plusieurs familles",
        )
        tail = "{} ; {}.".format(twice, tail) if tail else twice + "."
    elif tail:
        tail = tail[0].upper() + tail[1:] + "."
    return said, tail


def _unnamed_html(dossier: Dossier) -> str:
    """Why the documents carry no name — or not all of them. Said on the
    first page, in the reason's own words: never guessed, never passed over."""
    if dossier.unnamed is None:
        return ""
    if dossier.names:
        lead = "Tous les documents ne portent pas leur nom — {}.".format(
            dossier.unnamed
        )
    else:
        lead = (
            "Les documents ne portent pas leur nom — {}. Ils sont désignés par "
            "leur position dans le panneau."
        ).format(dossier.unnamed)
    return '<p class="flag">{}</p>'.format(_e(lead))


def render_index(dossier: Dossier, provenance: str) -> str:
    """The page to start from."""
    families = dossier.families
    record = dossier.record or {}
    judged = dossier.judged()
    parts: List[str] = [
        "<h1>Le dossier : nos rapports, et ce qu'un modèle écrit sans le projet</h1>",
        '<p class="lead">Ce dossier rassemble, pour quelques discours, ce que '
        "le projet en a écrit, ce qu'un modèle écrit quand on lui pose une "
        "seule question, et ce que des juges extérieurs en ont retenu. Il ne "
        "conclut pas à la place de son lecteur : il met côte à côte ce qui a "
        "été produit et ce qui a été mesuré.</p>",
        _gaps_box(
            dossier.gaps,
            "Ce dossier est incomplet — il ne tient pas lieu de celui du "
            "cycle. Il manque :",
            True,
        ),
        _unnamed_html(dossier),
    ]
    # A ``div``: the line carries a fold, and a paragraph cannot hold one.
    for line in cycle_words(record):
        parts.append('<div class="flag">{}</div>'.format(line))
    if len({family.family for family in families}) < len(families):
        parts.append(
            '<p class="flag">Deux juges de ce dossier appartiennent à la même '
            "famille de modèles : sur eux, l'aveuglement de famille n'est pas "
            "établi.</p>"
        )
    if dossier.other_model:
        parts.append(
            '<p class="flag">Pour {}, la réponse à la question bien posée vient '
            "d'un autre modèle que celui des rapports : la comparaison n'y est "
            "pas à modèle égal.</p>".format(_e(", ".join(dossier.other_model)))
        )

    # -- what is compared ---------------------------------------------------
    parts.append("<h2>Ce qui est comparé</h2>")
    parts.extend(
        [
            "<p>Le projet reçoit un discours et en écrit un rapport en trois "
            "actes : le cadrage (ce que le texte cherche à faire admettre), le "
            "récit (comment il s'y prend), la conclusion (ce qui tient, ce qui "
            "dérape, comment se faire son avis). La question posée ici est "
            "simple : <strong>ce rapport apprend-il quelque chose qu'on "
            "n'obtiendrait pas sans le projet ?</strong></p>",
            "<p>Pour y répondre, on le met à côté de la réponse d'un même modèle, "
            "demandé <strong>une seule fois, sans le projet</strong>. Cette "
            "réponse s'appelle le <em>zero-shot</em>.</p>",
            "<p>Des juges lisent ensuite les deux textes. Un juge est un modèle "
            "d'une <strong>autre famille</strong> que celui qui a écrit les "
            "rapports : il ne note pas sa propre maison. Les textes lui sont "
            "donnés sans étiquette, dans un ordre tiré au sort ; la forme du "
            "rapport reste reconnaissable, et cet aveu est écrit dans "
            "l'instrument.</p>",
        ]
    )
    facts: List[str] = []
    panel_size = _int(record.get("panel_size"))
    if panel_size:
        facts.append(
            "{} documents dans le panneau, {} avec un texte écrit, {} jugés".format(
                panel_size, len(dossier.texts), len(judged)
            )
        )
    else:
        facts.append(
            "{} documents avec un texte écrit, {} jugés".format(
                len(dossier.texts), len(judged)
            )
        )
    if dossier.notices:
        count = len(dossier.notices)
        facts.append(
            "{} document{} classé{} non argumentatif{}".format(
                count,
                _plural(count, "", "s"),
                _plural(count, "", "s"),
                _plural(count, "", "s"),
            )
        )
    if dossier.unjudged:
        facts.append(
            "{} non jugé{}".format(
                len(dossier.unjudged), _plural(len(dossier.unjudged), "", "s")
            )
        )
    writer = dossier.pipeline_model()
    if writer:
        facts.append("rapports écrits par le modèle {}".format(writer))
    if families:
        named = _join(
            "la famille {} ({})".format(family.family, family.model)
            for family in families
        )
        readings = [family.passes for family in families]
        if all(readings) and len(set(readings)) == 1:
            each = ", {} lectures{}".format(
                readings[0], " chacune" if len(families) > 1 else ""
            )
        elif all(readings):
            each = ", lectures par famille : " + _join(
                "{} : {}".format(family.family, family.passes) for family in families
            )
        else:
            each = ""
        facts.append(
            "{} {} de juges : {}{}".format(
                len(families),
                _plural(len(families), "famille", "familles"),
                named,
                each,
            )
        )
    parts.append(
        '<ul class="facts">'
        + "".join("<li>{}</li>".format(_e(fact)) for fact in facts)
        + "</ul>"
    )
    if dossier.witness_dir is not None and dossier.comparator_dir is not None:
        parts.append(
            "<p>Deux zero-shots apparaissent dans les pages. Les juges ont "
            "comparé notre rapport à <strong>{}</strong> : les verdicts se "
            "lisent contre celui-là. À côté de chaque rapport figure aussi la "
            "réponse à <strong>{}</strong> : on y voit ce qu'une seule "
            "question suffit à obtenir du même modèle.</p>".format(
                _e(prompt_words(dossier.comparator_prompt)),
                _e(prompt_words(dossier.witness_prompt)),
            )
        )
    elif dossier.comparator_dir is not None:
        parts.append(
            "<p>Les juges ont comparé notre rapport à <strong>{}</strong> : "
            "les verdicts se lisent contre celui-là.</p>".format(
                _e(prompt_words(dossier.comparator_prompt))
            )
        )
    else:
        parts.append(
            "<p>Les juges ont comparé notre rapport à une réponse du zero-shot "
            "qui manque de ce dossier : les verdicts se lisent contre "
            "elle.</p>"
        )

    # -- the verdicts -------------------------------------------------------
    # The table is built first: the balance is counted on its rows, and the
    # reader meets the balance BEFORE the detail — « sur 18 verdicts, 11
    # apportent… » is what a first-time reader wants first (reading of
    # myia-ai-01, 31/12), not eight lines of table.
    header = "<th>Document</th>" + "".join(
        "<th>Juges {} — famille {}<br>"
        '<span class="small">{}</span></th>'.format(
            number, _e(family.family), _e(family.model)
        )
        for number, family in enumerate(families, start=1)
    )
    lines: List[str] = ["<table>", "<tr>", header, "</tr>"]
    state_counts: Dict[str, Dict[str, int]] = {family.name: {} for family in families}
    total_grave: Dict[str, int] = {family.name: 0 for family in families}
    both_count = 0
    set_aside = 0
    for doc in dossier.order:
        label = dossier.labels[doc]
        # The classification travels with the document's own cell: a reader
        # who stops at the table must not take the row for a report's.
        classified = (
            '<br><span class="small">classé non argumentatif</span>'
            if doc in dossier.notices
            else ""
        )
        # … and so does its name: « d8 » says nothing to someone who has not
        # read the panel file.
        name = dossier.names.get(doc)
        cells = [
            '<td class="doc">{}{}{}</td>'.format(
                _link(label, page_name(label)),
                classified,
                '<br><span class="name">{}</span>'.format(_e(name)) if name else "",
            )
        ]
        if doc in dossier.notices and doc not in judged:
            cells.extend('<td class="unjudged">avis, non jugé</td>' for _ in families)
        elif doc not in judged:
            cells.extend('<td class="unjudged">non lu</td>' for _ in families)
        else:
            # A document the project classified non-argumentative is shown as
            # the judges read it, but its verdicts are not counted: they are
            # not a measure of a report.
            counted = doc not in dossier.notices
            if counted:
                both_count += shared_faults(dossier, doc)
            for family in families:
                row = family.rows.get(doc)
                if row is None:
                    cells.append('<td class="unjudged">non lu</td>')
                    continue
                short, _meaning = state_words(row.get("state"))
                state = str(row.get("state") or UNPARSED)
                grave = len(_severe(row))
                if counted:
                    counted_states = state_counts[family.name]
                    counted_states[state] = counted_states.get(state, 0) + 1
                    total_grave[family.name] += grave
                else:
                    set_aside += 1
                consensus = _consensus(row)
                fragile = (
                    '<span class="votes thin">verdict mince : la minorité '
                    "atteint le tiers</span>"
                    if consensus.get("fragile")
                    else ""
                )
                cells.append(
                    '<td class="judged"><strong>{}</strong> '
                    '<span class="code">({})</span>'
                    '<span class="votes">{}</span>'
                    '<span class="votes">fautes graves retenues : {}</span>{}</td>'.format(
                        _e(short),
                        _e(state),
                        _e(votes_line(consensus)),
                        grave,
                        fragile,
                    )
                )
        lines.append("<tr>" + "".join(cells) + "</tr>")
    lines.append("</table>")
    said, tail = balance_lines(
        families, state_counts, total_grave, both_count, set_aside
    )
    parts.extend(
        [
            "<h2>Le verdict des juges, document par document</h2>",
            "<p>Pour chaque document, chaque famille de juges a lu le rapport "
            "plusieurs fois. Un verdict est un état, pas une note. <strong>Une "
            "faute grave</strong>, c'est une affirmation de notre rapport que le "
            "document dément, ou l'absence d'une observation que le document "
            "porte au centre.</p>",
        ]
    )
    read_notices = [
        dossier.labels[doc]
        for doc in dossier.order
        if doc in dossier.notices and doc in judged
    ]
    if read_notices:
        # Shown, never hidden: the verdict is the judges', the classification
        # is the project's, and the reader is told the two disagree — before
        # the balance, which leaves that verdict out.
        parts.append(
            '<p class="flag">Le projet a classé le document {} non argumentatif '
            "— d'après son propre enregistrement, ce n'est pas une argumentation "
            "à analyser — et un texte a pourtant été écrit pour lui, que des "
            "juges ont lu : leur verdict est montré tel quel dans le tableau, "
            "et il n'entre pas dans le décompte.</p>".format(_e(_join(read_notices)))
        )
    parts.extend('<p class="lead">{}</p>'.format(_e(line)) for line in said)
    if tail:
        parts.append('<p class="small">{}</p>'.format(_e(tail)))
    parts.append('<p class="small">Le détail, document par document :</p>')
    parts.extend(lines)
    parts.append('<dl class="legend">')
    for state, (short, meaning) in STATE_WORDS.items():
        if state == UNPARSED:
            continue
        parts.append(
            '<dt>{} <span class="code">({})</span></dt><dd>{}</dd>'.format(
                _e(short), _e(state), _e(meaning)
            )
        )
    parts.append("</dl>")
    parts.append(
        '<p class="small">Chaque document a sa page : le verdict, les fautes '
        "graves avec les phrases, puis les deux textes côte à côte.</p>"
    )

    # -- the reader, and what is left ---------------------------------------
    if dossier.reader is None:
        parts.append("<h2>Ce qu'un lecteur apprend du rapport seul</h2>")
        parts.append('<p class="none">La mesure du lecteur manque.</p>')
    else:
        parts.append(_reader_html(dossier.reader))
    parts.append("<h2>Ce qui reste</h2>")
    if dossier.gaps_html is None:
        parts.append('<p class="none">La table de ce qui reste manque.</p>')
    else:
        parts.extend(
            [
                "<p>La table ci-dessous est celle du projet : elle nomme, classe "
                "par classe, ce qui manque encore, et dit de chaque classe si "
                "elle se répare ou si elle est hors de portée de "
                "l'architecture.</p>",
                dossier.gaps_html,
            ]
        )
    parts.append(
        "<footer>Dossier bâti le {}, à partir du cycle {} ; rapports gelés le "
        "{}. Aucun appel de modèle n'a été fait pour l'écrire.</footer>".format(
            _e(time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())),
            _e(dossier.tag),
            _e(_when(dossier.frozen_at) or "date non enregistrée"),
        )
    )
    return _page(
        "Le dossier", "".join(parts), _link("Haut de la page", "#"), provenance
    )


# ---------------------------------------------------------------------------
# The run
# ---------------------------------------------------------------------------


def pages(dossier: Dossier, provenance: str) -> Dict[str, str]:
    """Every page, in memory: nothing is written until all could be built."""
    built = {INDEX_NAME: render_index(dossier, provenance)}
    for doc in dossier.order:
        built[page_name(dossier.labels[doc])] = render_document(
            dossier, doc, provenance
        )
    return built


def _recorded_files(out: Path) -> List[str]:
    """The files a previous build recorded here — and a refusal when the
    folder holds anything else: this producer removes what it wrote, never
    what it did not."""
    record_path = out / BUILD_RECORD
    if not record_path.is_file():
        raise OutputExists(
            "{} holds files this producer did not record (no {} there) — "
            "empty it yourself, or choose another --out".format(
                _shown(out), BUILD_RECORD
            )
        )
    recorded = _load(record_path, PIECE_REPORT)
    files = recorded.get("files") if isinstance(recorded, Mapping) else None
    if (
        not isinstance(files, list)
        or not files
        or not all(
            isinstance(name, str)
            and name not in ("", ".", "..")
            and Path(name).name == name
            for name in files
        )
    ):
        raise OutputExists(
            "{} lists no plain file names: the folder is not emptied on a "
            "record that cannot be read".format(_shown(record_path))
        )
    foreign = sorted(
        {path.name for path in out.iterdir()} - set(files) - {BUILD_RECORD}
    )
    if foreign:
        raise OutputExists(
            "{} holds files this producer did not record: {}{} — empty it "
            "yourself, or choose another --out".format(
                _shown(out),
                ", ".join(foreign[:5]),
                " …" if len(foreign) > 5 else "",
            )
        )
    return [str(name) for name in files]


def write_dossier(
    dossier: Dossier, out: Path, provenance: str, overwrite: bool, argv: Sequence[str]
) -> List[str]:
    """Write the dossier and its record. Returns the pages written."""
    built = pages(dossier, provenance)
    if out.exists() and any(out.iterdir()):
        if not overwrite:
            raise OutputExists(
                "{} already holds a dossier — --overwrite replaces the files "
                "its record lists".format(_shown(out))
            )
        for name in _recorded_files(out):
            (out / name).unlink(missing_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    written: List[str] = []
    for name, page in built.items():
        (out / name).write_bytes(page.encode("utf-8"))
        written.append(name)
    record = dossier.record or {}
    build = {
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "instrument": "scripts/panel/build_dossier.py",
        "command": "python scripts/panel/build_dossier.py "
        + " ".join(str(item) for item in argv),
        "provenance": provenance,
        "tag": dossier.tag,
        "cycle_dir": str(dossier.cycle_dir),
        "cycle_record": {
            key: record.get(key)
            for key in ("tag", "stage", "started", "ended", "head", "head_at_end")
            if key in record
        },
        "families": [
            {
                "name": family.name,
                "directory": str(family.directory),
                "judge_model": family.meta.get("judge_model"),
                "judge_family": family.meta.get("judge_family"),
                "pipeline_model": family.meta.get("pipeline_model"),
            }
            for family in dossier.families
        ],
        "zeroshot_dir": str(dossier.comparator_dir) if dossier.comparator_dir else None,
        "witness_dir": str(dossier.witness_dir) if dossier.witness_dir else None,
        "files": written,
        "gaps": [{"piece": gap.piece.name, "label": gap.label} for gap in dossier.gaps],
    }
    (out / BUILD_RECORD).write_bytes(
        json.dumps(build, ensure_ascii=False, indent=1).encode("utf-8")
    )
    return written


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n\n", 1)[0],
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Usage:" + __doc__.split("Usage::", 1)[1],
    )
    parser.add_argument("--tag", required=True, help="the cycle's tag")
    parser.add_argument(
        "--cycle-dir",
        type=Path,
        default=None,
        help="the cycle's folder (default: <results-root>/panel_cycles/<tag>)",
    )
    parser.add_argument("--results-root", type=Path, default=_common.RESULTS_ROOT)
    parser.add_argument(
        "--judge",
        action="append",
        default=[],
        metavar="NAME",
        help="a judge family to read, by the name of its folders; default: all",
    )
    parser.add_argument(
        "--witness-dir",
        type=Path,
        default=None,
        help="answers of the well-posed zero-shot",
    )
    parser.add_argument(
        "--zeroshot-dir",
        type=Path,
        default=None,
        help="answers the judges compared against (default: the cycle's record)",
    )
    parser.add_argument(
        "--reader",
        type=Path,
        default=None,
        help="table.json of the reader-alone measure",
    )
    parser.add_argument(
        "--gaps", type=Path, default=GAPS_DEFAULT, help="the table of what is left"
    )
    parser.add_argument("--panel-file", type=Path, default=None)
    parser.add_argument(
        "--without",
        action="append",
        choices=WAIVABLE,
        default=[],
        metavar="PIECE",
        help="build without a piece on purpose (the first page says so); one of: "
        + ", ".join(WAIVABLE),
    )
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="replace a dossier this producer recorded here before",
    )
    return parser


def build(argv: Sequence[str]) -> Tuple[int, str]:
    """``(exit code, terminal report)``. Every refusal is a line of it."""
    args = _parser().parse_args(argv)
    results_root = Path(args.results_root)
    cycle_dir = (
        Path(args.cycle_dir)
        if args.cycle_dir
        else results_root / "panel_cycles" / args.tag
    )
    out = Path(args.out) if args.out else results_root / "dossier" / args.tag
    shown = [str(item) for item in argv]
    try:
        _common.ensure_gitignored(out)
    except _common.OutputRefused as exc:
        return EXIT_REFUSED, "output refused: {}\n".format(exc)
    try:
        dossier = collect(
            tag=args.tag,
            cycle_dir=cycle_dir,
            results_root=results_root,
            judges=[str(name) for name in args.judge],
            witness_dir=args.witness_dir,
            zeroshot_dir=args.zeroshot_dir,
            reader_path=args.reader,
            gaps_path=Path(args.gaps),
            panel_file=args.panel_file,
            waived=[str(piece) for piece in args.without],
        )
        # The names are read apart from the pieces: without the key of the
        # corpus the dossier stands all the same, and the first page says so.
        dossier.names, dossier.unnamed = read_names(dossier.order)
        provenance = _common.render_provenance(
            Path(__file__),
            shown,
            directories=[cycle_dir],
            loaded=dossier.states_loaded,
            model_calls="0 (the dossier makes none)",
        )
        lines: List[str] = [
            provenance,
            _common.labels_note(dossier.panel_file),
            "families: {} (order of the columns below: {})".format(
                len(dossier.families),
                ", ".join(family.name for family in dossier.families),
            ),
            "documents: {} texts, {} judged, {} notice, {} unjudged".format(
                len(dossier.order),
                len(dossier.judged()),
                len(dossier.notices),
                len(dossier.unjudged),
            ),
            "well-posed zero-shot: {} answers, brief {!r}; compared zero-shot: "
            "{} answers, brief {!r}".format(
                len(dossier.witness),
                dossier.witness_prompt,
                len(dossier.comparator),
                dossier.comparator_prompt,
            ),
            "reader table: {}; table of what is left: {}".format(
                "read" if dossier.reader is not None else "absent",
                "read" if dossier.gaps_html is not None else "absent",
            ),
            # A count, never a name: the terminal is not the place they go.
            "names: {} on {}{}".format(
                len(dossier.names),
                len(dossier.order),
                "" if dossier.unnamed is None else " — " + dossier.unnamed,
            ),
            "documents kept by their state: {} on {}".format(
                len(dossier.documents), len(dossier.order)
            ),
        ]
        for doc in dossier.order:
            states = ",".join(
                str((family.rows.get(doc) or {}).get("state") or "-")
                for family in dossier.families
            )
            severe = ",".join(
                str(len(_severe(family.rows.get(doc, {}))))
                for family in dossier.families
            )
            lines.append(
                "{}: states {} | severe kept {} | well-posed {} | compared {}".format(
                    dossier.labels[doc],
                    states or "-",
                    severe or "-",
                    int(doc in dossier.witness),
                    int(doc in dossier.comparator),
                )
            )
        lines.append("gaps: {}".format(len(dossier.gaps)))
        lines.extend(
            "  - {}: {}".format(gap.label or "all", gap.piece.console)
            for gap in dossier.gaps
        )
    except PanelRefused as exc:
        return EXIT_REFUSED, "panel file refused: {}\n".format(exc)
    except Refused as exc:
        kind = "missing piece" if isinstance(exc, Missing) else "record refused"
        hint = (
            " (--without {} builds without it, and the first page says so)".format(
                exc.piece.name
            )
            if isinstance(exc, Missing) and exc.piece.name in WAIVABLE
            else ""
        )
        return EXIT_REFUSED, "{}: {}{}\n".format(kind, exc, hint)
    try:
        # Every page is built in memory before the folder is touched: a record
        # that refuses while a page is written leaves no page behind.
        written = write_dossier(dossier, out, provenance, args.overwrite, shown)
    except Refused as exc:
        return EXIT_REFUSED, "record refused: {}\n".format(exc)
    except OutputExists as exc:
        return EXIT_REFUSED, "output refused: {}\n".format(exc)
    except OSError as exc:
        return EXIT_REFUSED, "output refused: {} ({})\n".format(
            _shown(out), type(exc).__name__
        )
    lines.append(
        "dossier: {} pages written to {}{}".format(
            len(written),
            _shown(out),
            (
                " (exit 3: built with gaps — the first page says which)"
                if dossier.gaps
                else ""
            ),
        )
    )
    return (
        EXIT_WITH_GAPS if dossier.gaps else EXIT_OK,
        "".join("{}\n".format(line) for line in lines),
    )


def main(argv: Optional[Sequence[str]] = None) -> int:
    shown = [str(item) for item in (argv if argv is not None else sys.argv[1:])]
    code, report = build(shown)
    print(report, end="")
    return code


if __name__ == "__main__":  # pragma: no cover — the command line
    raise SystemExit(main())
