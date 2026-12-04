"""The render contract of Act III — a formal finding is carried or counted
(#3560, ask 3).

## The gap this closes

The Act III prompt hands the writer what every structured-argumentation
axis established (``[CE QUE LES CADRES STRUCTURÉS ÉTABLISSENT]``), and
between that prompt and the reader stood the writer's discretion alone. The
64c reading measured it on the panel: 22 document-lens pairs, every one
present in the prompt, none in the act — 0 of 22 rendered, on all four
lenses that passed the bar (DeLP, JTMS, bipolar, ASPIC+) — and nothing in
the act or in its motif said so.

## The contract

Modelled on #3580's Act II contract (:mod:`.movement_render_contract`),
with the limits that contract learned:

* **The prompt.** One clause per lens that carries at least one finding
  (:func:`act3_count_clauses`): the writer either treats the finding in the
  prose or states, in one counted sentence, how many findings of that lens
  it leaves aside — the counted form « N constats de <cadre> non repris sur
  M ».
* **The producer's line.** When the writer leaves the sentence out, the
  producer appends ONE deterministic line stating the population handed
  over, per lens (:func:`render_act3_count_line`) — « (Compte du récit : 2
  constats formels remis au rédacteur — … : 1 ; … : 1.) », the counted form
  Act II already uses.
* **The motif.** :func:`render_act3_contract_motif` records the counts
  alone, filed under ``act3_render_contract`` in the act's ``degraded`` map
  and archived with the #2046 fabrication notes (both twins) — it never
  reaches the reader as a repair note.

## What the pipeline does NOT state

A « treated » count. No lexical measure of « rendered » is proven on this
channel: 64b's lexical probes read 0 of 10 and were classed an unproven
instrument, which is why 64c was read by eye. A treatment number over an
unproven measure is what #3580 refused on the review-item channel, so the
line states structure only — how many findings of each lens the prompt
handed over — and says nothing about how many the prose treats. A writer
that treats a finding and omits the sentence still gets the line: the line
is true of the run either way.

## What IS read, and why it needs no treatment measure

Two numbers of the writer's own sentence are read against the record:

* ``N`` must not exceed the population handed over. A writer cannot leave
  aside more findings of a lens than the prompt gave it — so a count above
  the population is impossible whatever the treatment, and the lens reads
  as uncounted.
* ``M`` must equal that population. The total handed over is a
  deterministic count (#3580's « the line's other number »: a right ``N``
  over a wrong ``M`` passed the Act II gate before it was read).

Both compare the writer's sentence with the evidence, never with the prose.

The lens is named by its reader-facing label — the repository's own
(#1605's map, shared with the absence ledger), without its parenthetical
gloss. The decision's example wrote « DeLP x, JTMS y »; a non-specialist
reader (the Cap, #3374) has no use for an acronym, so the line and the
counted form name the frame in plain French.

Anchors are code constants, never corpus text. The appended line and the
motif carry counts and lens names only (#3249 — ``restitution_acts_degraded``
is a closed producer vocabulary).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple

from .fr_accord import accord

if TYPE_CHECKING:  # pragma: no cover — typing only, never a runtime cycle
    from .act3_conclusion_plugin import Act3Evidence

#: The marker of the consigne's clause — one per lens the prompt carries.
CLAUSE_MARK = "CONSTATS FORMELS"

#: A lens's leading determiner — split off so the genitive can be built
#: (« de la maintenance… », « des relations… », « de l'argumentation… »).
_LEADING_DETERMINER_RE = re.compile(r"^(l'|la\s+|les\s+|le\s+)", re.IGNORECASE)

#: The genitive that fits each leading determiner.
_GENITIVE: Dict[str, str] = {
    "l'": "de l'",
    "la ": "de la ",
    "les ": "des ",
    "le ": "du ",
}

#: The writer's counted sentence, for one lens — « 1 constat des relations de
#: soutien entre arguments non repris sur 1 ». Between the noun and the
#: lens's name, up to three short tokens (the genitive and its article: « de
#: la », « des », « du ») or an article glued to the name (« de l'argumentation
#: »). The tolerance is on the FORM — apostrophe, verb (« non repris » or
#: « non traité »), the optional adjective, the number; the lens's name is
#: read whole. The stated total (« sur M ») is read from the SAME match as
#: its count.
_COUNT_HEAD = r"(\d+)\s+constats?\s+(?:formels?\s+)?(?:(?:\S{1,4})\s+|[ld]['’])*"
_COUNT_TAIL = r"\s+non\s+(?:trait\w*|repris\w*)(?:\s+sur\s+(\d+))?"


@dataclass(frozen=True)
class Lens:
    """One lens the prompt handed the writer.

    ``population`` is how many findings of that lens the evidence carries —
    a deterministic count of ``Act3Evidence.structured_findings``.
    """

    capability: str
    label: str
    population: int


@dataclass
class Act3RenderContractReading:
    """What the contract read on one woven act.

    ``stated_drops`` / ``stated_totals`` hold the writer's own numbers per
    lens (``None`` when the act states no counted sentence for it, or the
    sentence carries no « sur M »).
    """

    lenses: Tuple[Lens, ...] = ()
    stated_drops: Dict[str, Optional[int]] = field(default_factory=dict)
    stated_totals: Dict[str, Optional[int]] = field(default_factory=dict)

    @property
    def silent(self) -> Tuple[Lens, ...]:
        """Lenses handed over that the act does not count.

        Either no counted sentence names the lens, or the sentence's count
        exceeds the population — impossible, whatever the treatment.
        """
        out: List[Lens] = []
        for lens in self.lenses:
            stated = self.stated_drops.get(lens.capability)
            if stated is None or stated > lens.population:
                out.append(lens)
        return tuple(out)

    @property
    def wrong_total(self) -> Tuple[Lens, ...]:
        """Lenses whose counted sentence states a total the prompt did not hand over."""
        return tuple(
            lens
            for lens in self.lenses
            if self.stated_totals.get(lens.capability) is not None
            and self.stated_totals[lens.capability] != lens.population
        )

    @property
    def stated_again(self) -> Tuple[Lens, ...]:
        """The lenses the producer's line names — silent, or counted over a
        wrong total. A lens the writer counted exactly is never in it: the
        line adds what is missing, never a second opinion."""
        wrong = {lens.capability for lens in self.wrong_total}
        return tuple(
            lens
            for lens in self.lenses
            if lens in self.silent or lens.capability in wrong
        )


def _lens_name(label: str) -> str:
    """The lens's reader-facing name, without its parenthetical gloss.

    The gloss helps on an absence line (« … (ce qui tomberait sans une
    prémisse) »); in a count line it would triple the length.
    """
    return label.split(" (")[0].strip() or label


def _split_name(name: str) -> Tuple[str, str]:
    """The genitive that fits the name, and the name without its determiner."""
    match = _LEADING_DETERMINER_RE.match(name)
    if match is None:
        return "de ", name
    head = name[match.end() :].strip()
    if not head:
        return "de ", name
    return _GENITIVE.get(match.group(1).lower(), "de "), head


def _normalize(text: str) -> str:
    return " ".join(text.replace("’", "'").split())


def _lenses(evidence: Any) -> Tuple[Lens, ...]:
    """The lenses the evidence carries, with their population."""
    populations: Dict[str, int] = {}
    labels: Dict[str, str] = {}
    for finding in getattr(evidence, "structured_findings", []) or []:
        capability = str(getattr(finding, "capability", "") or "")
        if not capability:
            continue
        populations[capability] = populations.get(capability, 0) + 1
        labels.setdefault(capability, str(getattr(finding, "label", "") or capability))
    return tuple(
        Lens(capability, labels[capability], populations[capability])
        for capability in sorted(populations)
    )


def _counted_pattern(head: str) -> "re.Pattern[str]":
    return re.compile(_COUNT_HEAD + re.escape(head) + _COUNT_TAIL, re.IGNORECASE)


def read_act3_render_contract(
    narrative: str, evidence: Any
) -> Act3RenderContractReading:
    """Read the woven act against what the prompt carried.

    Deterministic, no LLM, no JVM. ``evidence`` is the bundle
    ``build_act3_evidence`` produced for the SAME state the prompt was built
    from. Reads the writer's counted sentences only — never measures the
    prose's treatment (see the module docstring).
    """
    lenses = _lenses(evidence)
    prose = _normalize(narrative)
    stated_drops: Dict[str, Optional[int]] = {}
    stated_totals: Dict[str, Optional[int]] = {}
    for lens in lenses:
        _genitive, head = _split_name(_lens_name(lens.label))
        match = _counted_pattern(head).search(prose)
        stated: Optional[int] = None
        total: Optional[int] = None
        if match is not None:
            try:
                stated = int(match.group(1))
                if match.group(2) is not None:
                    total = int(match.group(2))
            except (TypeError, ValueError):  # pragma: no cover — digits only
                stated = None
                total = None
        stated_drops[lens.capability] = stated
        stated_totals[lens.capability] = total
    return Act3RenderContractReading(
        lenses=lenses, stated_drops=stated_drops, stated_totals=stated_totals
    )


def act3_count_clauses(evidence: Any) -> str:
    """The consigne's clause per lens — empty when the prompt carries none.

    One clause per lens with at least one finding, naming the frame and
    teaching the counted form with the genitive that fits its name. A
    briefing with no formal finding gets no clause: never instruct the
    writer about a side nothing stated.
    """
    clauses: List[str] = []
    for lens in _lenses(evidence):
        name = _lens_name(lens.label)
        genitive, head = _split_name(name)
        noun = "constat" if lens.population == 1 else "constats"
        pronoun = "le" if lens.population == 1 else "les"
        clauses.append(
            f"- {CLAUSE_MARK} — {name} : le bloc CE QUE LES CADRES STRUCTURÉS\n"
            f"  ÉTABLISSENT te remet "
            f"{accord(lens.population, 'constat formel', 'constats formels')} de ce\n"
            f"  cadre. Traite-{pronoun} dans ta prose, ou compte ce que tu laisses\n"
            f"  de côté dans la forme exacte\n"
            f"  « N {noun} {genitive}{head} non repris sur {lens.population} »\n"
            f"  (N = ce que tu laisses de côté). Un constat laissé de côté sans son\n"
            f"  compte est une perte silencieuse, jamais un choix mesuré.\n"
        )
    return "".join(clauses)


def render_act3_count_line(reading: Act3RenderContractReading) -> str:
    """The producer's line — the population handed over, per lens.

    Empty when every lens is counted by the writer's own sentence, over the
    total the prompt handed over. Structure only: how many findings of each
    lens were handed over, never how many the prose treats.
    """
    lenses = reading.stated_again
    if not lenses:
        return ""
    total = sum(lens.population for lens in lenses)
    detail = " ; ".join(
        f"{_lens_name(lens.label)} : {lens.population}" for lens in lenses
    )
    return (
        f"(Compte du récit : "
        f"{accord(total, 'constat formel', 'constats formels')} remis au "
        f"rédacteur — {detail}.)"
    )


def render_act3_contract_motif(reading: Act3RenderContractReading) -> str:
    """The motive recorded in the act's ``degraded`` map — empty when clean.

    Act, counts and what the pipeline did — never a quote of the prose
    (#3249). The lens names are the repository's own labels.
    """
    parts: List[str] = []
    for lens in reading.stated_again:
        name = _lens_name(lens.label)
        stated = reading.stated_drops.get(lens.capability)
        total = reading.stated_totals.get(lens.capability)
        handed = accord(
            lens.population, "constat formel remis", "constats formels remis"
        )
        if stated is None:
            parts.append(f"{handed} au rédacteur sans compte du rédacteur ({name})")
        elif stated > lens.population:
            parts.append(f"compte du rédacteur : {stated} pour {handed} ({name})")
        if total is not None and total != lens.population:
            parts.append(f"total du rédacteur : {total} pour {handed} ({name})")
    if not parts:
        return ""
    return "Acte III : " + " ; ".join(parts) + " (#3560)"


def apply_act3_render_contract(narrative: str, evidence: Any) -> Tuple[str, str]:
    """Apply the contract to one woven act: the narrative, and the motif.

    The one entry point the act's builder calls, on the FINAL prose (after
    the verdict and bounds passages, before the §4 self-check — the gate
    reads the text the reader receives). Returns the narrative with the
    producer's line appended when a lens was left uncounted, and the motif
    for the ``degraded`` map (empty when the contract already held).
    """
    reading = read_act3_render_contract(narrative, evidence)
    line = render_act3_count_line(reading)
    motif = render_act3_contract_motif(reading)
    if not line:
        return narrative, motif
    if narrative and not narrative.endswith("\n"):
        narrative = narrative + "\n"
    return narrative + line, motif
