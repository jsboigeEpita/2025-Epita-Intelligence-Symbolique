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

## The section — what the count line cannot do (item 103)

The line is a tally, not a finding. Measured free on the c23a replay (the
census of PR #3856): 40 findings handed over, not one of their statements in
an act. The same states measured the naive repair — a section carrying every
statement verbatim moves the §4 gate from PASS to FAIL on six acts of nine:
the ABA and SETAF projections print the internal id as a node's name, the
belief revision one prints a formal morphology. « La machinerie vit en
annexe » (#1908) is the repository's own rule, and the producer does not
write under an act what the act's gate refuses.

So the act closes with one section (:func:`render_act3_uncounted_section`),
bounded by the reader's own gate:

* a finding is « uncounted » when the writer's act states no count for its
  lens (``Act3RenderContractReading.silent``) — the omitted findings;
* its statement enters the act when the gate, reading the statement alone,
  finds nothing, AND when the act with its bullet reads as it did without
  (:func:`uncounted_section_reading`) — same band, same reasons. The second
  rule catches what a statement cannot show alone: two populations under one
  syntagme (#2037);
* a statement the gate refuses is counted — in the section's note, and in
  the motif under its class — and printed in the annex (next section); it is
  never dropped silently;
* the section says what it is, never what the prose did with the findings.
  The prose is neither rewritten nor judged, so a statement the writer
  distorted stays visible beside the measured one.

The admission uses the default gate, without reader-check: deterministic and
free, whatever gate the act's builder holds.

## The annex — where the refused live (item 108)

Counted is not a finding either. Measured on the same c23a states, the 19
refused are three whole frames — assumption-based argumentation, belief
revision, collective attacks — that the reader could not see at all. So the
refused are printed, each one verbatim under the title of its frame with the
class of its refusal, in a second fold that closes the document
(:mod:`~.act3_refused_annex`). One plan (:func:`uncounted_section_plan`)
feeds the act's bullets and the annex's findings, so the two surfaces cannot
disagree; the note of the section says where the counted live. The act itself
does not change: no statement is added to it, no prose is rewritten.

The annex is a fold of its own, beside the dimensional appendix: that block
is « agrégats de traçabilité uniquement — pas de contenu de corpus », and a
refused statement quotes the document as the acts do.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Sequence, Tuple

from .fr_accord import accord
from .readability_gate import ReadabilityGate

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

#: The section the act appends for the findings of a lens the writer never
#: counted — one bullet per statement the reader's gate admits.
UNCOUNTED_SECTION_HEADING = "### Ce que les cadres formels établissent"

#: What the section is. It never says what the prose did with the findings:
#: the treatment of the prose is not a measured number (module docstring).
UNCOUNTED_SECTION_LEAD = (
    "Les constats formels établis pour ce document, tels que l'analyse "
    "formelle les formule :"
)

_SECTION_HEAD = UNCOUNTED_SECTION_HEADING + "\n\n" + UNCOUNTED_SECTION_LEAD

#: A section the producer already appended is recognised by its heading AND
#: its lead: a heading of the writer's own is never cut.
_SECTION_ANCHOR = _SECTION_HEAD

#: The motif's closing tag.
_MOTIF_TAG = " (#3560)"

#: The classes a refused statement is counted under in the motif: the forms
#: the gate's reason carries — the gate says « identifiant interne brut » for
#: one hit and « N identifiants internes bruts » for several — and the name.
#: Any other reason reads as « éléments techniques ».
_REFUSAL_CLASSES: Tuple[Tuple[Tuple[str, ...], str], ...] = (
    (("identifiant interne", "identifiants internes"), "identifiants internes"),
    (("machinerie formelle",), "notations techniques"),
)
_REFUSAL_OTHER = "éléments techniques"

#: The class of a statement that is clean alone and moves the act's gate.
_REFUSAL_ACT = "garde de l'acte"

#: The admission's gate — the default one, so no reader-check ever runs.
_READER_GATE = ReadabilityGate()


@dataclass(frozen=True)
class Lens:
    """One lens the prompt handed the writer.

    ``population`` is how many findings of that lens the evidence carries —
    a deterministic count of ``Act3Evidence.structured_findings``.
    """

    capability: str
    label: str
    population: int


@dataclass(frozen=True)
class RefusedFinding:
    """One formal statement the reader's gate refuses in the act (#3560).

    ``frame`` is the title of the frame that established the finding (the
    lens's own label), ``klass`` the class the gate's reason carries, and
    ``statement`` the statement verbatim, on one line. A refused finding is
    never dropped: the motif counts it and the annex prints it.
    """

    frame: str
    klass: str
    statement: str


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
    return "Acte III : " + " ; ".join(parts) + _MOTIF_TAG


def _one_line(statement: str) -> str:
    """A statement on one bullet line: whitespace collapsed, and none of the
    projector's own leading bullet glyph."""
    return " ".join(statement.split()).lstrip("-*• ")


def _bullets(carried: Sequence[Tuple[str, str]]) -> str:
    return "\n".join(f"- **{name}** — {statement}" for name, statement in carried)


def _refusal_class(reasons: List[str]) -> str:
    """The class the motif counts a refused statement under."""
    joined = " ".join(reasons)
    for needles, name in _REFUSAL_CLASSES:
        if any(needle in joined for needle in needles):
            return name
    return _REFUSAL_OTHER


def _section_plan(
    reading: Act3RenderContractReading, evidence: Any, narrative: str
) -> Tuple[List[Tuple[str, str]], List[RefusedFinding]]:
    """The two halves of the section: what it carries, and what it refuses.

    One pass, so the two views cannot disagree: the act's bullets and the
    annex's findings are the same reading of the same evidence.

    Two readings decide, both by the gate alone:

    * the statement alone — a reason refuses it, under that reason's class;
    * the act with the bullet — when its verdict differs from the act's own
      (band or reasons), the statement is clean but does not read beside
      this act: counted under ``garde de l'acte``.
    """
    silent = {lens.capability: lens for lens in reading.silent}
    admitted: List[Tuple[int, str, str]] = []
    refused: List[Tuple[int, RefusedFinding]] = []
    findings = getattr(evidence, "structured_findings", []) or []
    for rank, finding in enumerate(findings):
        lens = silent.get(str(getattr(finding, "capability", "") or ""))
        statement = _one_line(str(getattr(finding, "statement", "") or ""))
        if lens is None or not statement:
            continue
        verdict = _READER_GATE.check_body(statement)
        if verdict.reasons:
            refused.append(
                (
                    rank,
                    RefusedFinding(
                        frame=_lens_name(lens.label),
                        klass=_refusal_class(verdict.reasons),
                        statement=statement,
                    ),
                )
            )
            continue
        admitted.append((rank, _lens_name(lens.label), statement))

    verdict = _READER_GATE.check_body(narrative)
    carried: List[Tuple[str, str]] = []
    for rank, name, statement in admitted:
        candidate = carried + [(name, statement)]
        opened = narrative + "\n\n" + _SECTION_HEAD + "\n\n" + _bullets(candidate)
        if _READER_GATE.check_body(opened) != verdict:
            refused.append(
                (
                    rank,
                    RefusedFinding(frame=name, klass=_REFUSAL_ACT, statement=statement),
                )
            )
            continue
        carried = candidate
    # The annex prints a frame's findings in the evidence's order, whichever
    # of the two readings refused them.
    refused.sort(key=lambda entry: entry[0])
    return carried, [item for _rank, item in refused]


def _refusal_counts(refused: List[RefusedFinding]) -> Dict[str, int]:
    """The refused findings as the motif counts them: per class."""
    counts: Dict[str, int] = {}
    for item in refused:
        counts[item.klass] = counts.get(item.klass, 0) + 1
    return counts


def uncounted_section_reading(
    reading: Act3RenderContractReading, evidence: Any, narrative: str
) -> Tuple[List[Tuple[str, str]], Dict[str, int]]:
    """Split the uncounted findings into the statements the act carries and
    the ones it counts.

    ``narrative`` is the act as it stands without the section — the prose and
    the count line. Returns ``(carried, refused)``: the carried statements as
    ``(lens name, statement)`` in the evidence's order, and the refused ones
    counted per class. Deterministic, no LLM.
    """
    carried, refused = _section_plan(reading, evidence, narrative)
    return carried, _refusal_counts(refused)


def _refusal_note(left: int, total: int) -> str:
    """The note that counts what the section does not copy, and says where
    the counted live.

    One reason for every refused class: the gate did not read the statement
    as prose. Which class, and how many, is the motif's to say. The refused
    are printed in the annex (#1908 — the machinery lives in the annex), so
    the note points there: counted is not dropped.
    """
    if left == 1:
        return (
            f"(1 constat sur {total} n'est pas recopié : tel qu'il est formulé, "
            "il ne se lit pas en prose ; il vit en annexe.)"
        )
    return (
        f"({left} constats sur {total} ne sont pas recopiés : tels qu'ils sont "
        "formulés, ils ne se lisent pas en prose ; ils vivent en annexe.)"
    )


#: The head of the note, in both its numbers — the words are the note's own.
_NOTE_HEAD = re.compile(r"\((\d+) constats? sur (\d+) n")


def read_act3_refusal_note(narrative: str) -> Optional[Tuple[int, int]]:
    """The counts the act's note states — ``(left, total)`` — or ``None`` when
    the act carries no note: nothing was refused, or nothing could be carried
    and the section stayed out.

    Read on the act as the reader receives it. A second surface (the annex)
    is checked against what the act says, not against the structure that
    produced both.
    """
    at = narrative.find(UNCOUNTED_SECTION_HEADING)
    if at < 0:
        return None
    found = _NOTE_HEAD.search(narrative, at)
    if found is None:
        return None
    return int(found.group(1)), int(found.group(2))


def render_act3_uncounted_section(
    carried: Sequence[Tuple[str, str]], refused: Dict[str, int]
) -> str:
    """The section: its lead, the note that counts the refused, one bullet
    per carried statement.

    Empty when nothing is carried. A section holding only a note would say
    no more than the count line already does; the motif keeps the count.
    """
    if not carried:
        return ""
    section = _SECTION_HEAD
    left = sum(refused.values())
    if left:
        section += "\n\n" + _refusal_note(left, left + len(carried))
    return section + "\n\n" + _bullets(carried)


def _section_motif(carried: Sequence[Tuple[str, str]], refused: Dict[str, int]) -> str:
    """What the section did, for the motif — counts and class names only."""
    parts: List[str] = []
    if carried:
        parts.append(
            accord(
                len(carried),
                "constat formel porté dans l'acte",
                "constats formels portés dans l'acte",
            )
        )
    if refused:
        detail = " ; ".join(
            f"{name} : {count}" for name, count in sorted(refused.items())
        )
        parts.append(
            accord(
                sum(refused.values()),
                "constat formel compté, non porté",
                "constats formels comptés, non portés",
            )
            + f" ({detail})"
        )
    return " ; ".join(parts)


def _without_contract(narrative: str, evidence: Any) -> str:
    """The act without what the contract already appended — the section,
    then the count line."""
    prose = narrative
    at = prose.find(_SECTION_ANCHOR)
    if at >= 0:
        prose = prose[:at].rstrip("\n")
    line = render_act3_count_line(read_act3_render_contract(prose, evidence))
    if line and (prose == line or prose.endswith("\n" + line)):
        prose = prose[: -len(line) - 1] if prose != line else ""
    return prose


def uncounted_section_plan(
    narrative: str, evidence: Any
) -> Tuple[List[Tuple[str, str]], List[RefusedFinding]]:
    """What the section carries and what it refuses, read on an act that may
    already carry the section.

    The contract is stripped first and re-applied exactly as the producer
    does it, so the reading is the producer's own. One pass feeds the two
    surfaces: the act's bullets and the annex's findings cannot disagree,
    because they are the same list. Empty halves when the contract holds.
    """
    prose = _without_contract(narrative, evidence)
    reading = read_act3_render_contract(prose, evidence)
    line = render_act3_count_line(reading)
    if not line:
        return [], []
    if prose and not prose.endswith("\n"):
        prose = prose + "\n"
    return _section_plan(reading, evidence, prose + line)


def refused_findings_of(narrative: str, evidence: Any) -> List[RefusedFinding]:
    """The findings the act refuses, one by one, with their class.

    The annex prints them: the gate refuses the machinery in the act, and
    #1908's own rule says the machinery lives in the annex. A refused finding
    is counted in the motif AND printed — never dropped silently.
    """
    return uncounted_section_plan(narrative, evidence)[1]


def apply_act3_render_contract(narrative: str, evidence: Any) -> Tuple[str, str]:
    """Apply the contract to one woven act: the narrative, and the motif.

    The one entry point the act's builder calls, on the FINAL prose (after
    the verdict and bounds passages, before the §4 self-check — the gate
    reads the text the reader receives). Returns the narrative with the
    producer's line appended when a lens was left uncounted, then the
    section carrying what the gate admits of that lens's findings, and the
    motif for the ``degraded`` map (empty when the contract already held).

    Idempotent: applied to an act that already holds the line and the
    section, it returns that act unchanged.
    """
    prose = _without_contract(narrative, evidence)
    reading = read_act3_render_contract(prose, evidence)
    line = render_act3_count_line(reading)
    motif = render_act3_contract_motif(reading)
    if not line:
        return prose, motif
    if prose and not prose.endswith("\n"):
        prose = prose + "\n"
    out = prose + line
    carried, items = _section_plan(reading, evidence, out)
    refused = _refusal_counts(items)
    section = render_act3_uncounted_section(carried, refused)
    if section:
        out = out + "\n\n" + section
    trace = _section_motif(carried, refused)
    if trace:
        motif = motif[: -len(_MOTIF_TAG)] + " ; " + trace + _MOTIF_TAG
    return out, motif
