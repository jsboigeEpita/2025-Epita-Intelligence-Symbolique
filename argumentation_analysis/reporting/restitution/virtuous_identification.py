"""R5 volet-1 — identify *virtuous-text* candidates in the corpus (spec §5.1).

Epic #1134 (Restitution), Track R5 (#1139). The restitution engine and report
must run on **virtuous texts** (the positive case), not only on fallacy-laden
prose. On a virtuous text the report's headline is the measured *virtue*, not
the absence of fallacies.

This module answers the **identification** half of R5: *which corpus entries are
virtuous-text candidates?* The owner's standing question — *« le dataset en
contient, peut-être pas assez »* — is answered here, honestly.

Spec §5.1 is unambiguous about what "virtuous" means::

    a corpus input is flagged "virtuous" [...] a low (or zero) localized-fallacy
    count **combined with** a non-trivial formal/quality axis [...]. The flag is
    **derived, never asserted**: a text is virtuous iff the pipeline's own output
    says so. If the dataset lacks enough virtuous inputs, R5 reports that gap
    (fail-loud), it does not synthesize one.

The true virtuous flag therefore **requires a pipeline run** (fallacy descent +
formal/quality axes). This module does NOT run the pipeline — it is a cheap,
deterministic **candidate generator** that narrows the corpus to the entries
worth confirming. The output is explicitly a *candidate* list with the honest
caveat that confirmation is pending (fail-loud on the gap, #1019/#369). It never
asserts a text is virtuous on lexical evidence alone.

Privacy HARD (CLAUDE.md dataset-privacy): the module works on **already-decrypted
in-memory definitions** passed by the caller; it never touches disk, never prints
a ``source_name``/path, and emits only **opaque IDs** (``src_N_ext_M``). No
``raw_text`` / ``full_text`` / ``extract_text`` value ever leaves through this
module's outputs — only *lengths* and *signal counts*.

File-disjoint from the act generators (R2/R3/R4) and the renderer (R6): no edits
to ``workflows.py`` / ``invoke_callables.py`` / ``state_writers.py`` / plugins.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .fr_accord import accord
from argumentation_analysis.core.fallacy_attribution import (  # #3180
    MOVE_AUTHOR_CHARACTER,
    MOVE_AUTHOR_SPEAKER,
    is_reported_move,
    is_speaker_move,
    move_author_of,
)


def _read(state: Any, name: str, default: Any = None) -> Any:
    """Read one field off a state, in either form (object or mapping).

    The acts read the live state object; a recorded state (the panel's dump)
    is a mapping. A count that reads only one of the two forms reads ZERO on
    the other — the shape of the defect #4251 measures.
    """
    if isinstance(state, Mapping):
        return state.get(name, default)
    return getattr(state, name, default)


# --- schema ---------------------------------------------------------------

# The dataset carries prose under two coexisting schemas:
#   schema A (early sources): extract_name / extract_text / markers
#   schema B (later sources): full_text / metadata / num_extract
# ``extract_text`` is the primary prose field for schema A — do NOT assume
# ``full_text`` (FB-39 lesson: verify the field name, do not assume).
_TEXT_FIELDS: Sequence[str] = (
    "extract_text",
    "full_text",
    "text",
    "content",
    "raw_text",
)

# Cheap lexical fallacy-signal indicators (FR + EN, rule-based, no LLM).
# Counts, never verdicts: a high count ⇒ the text is likely fallacy-laden
# (not a virtuous candidate); a low count on a substantive text ⇒ a candidate
# worth confirming by the pipeline. NB: these patterns are LEXICAL — a text can
# be structurally fallacious (non sequitur, equivocation, circularity) with zero
# lexical hit, and conversely a long text in an unmatched language/register can
# score zero for the wrong reason. The screen's PRECISION is unknown without a
# pipeline run; it is a recall-oriented candidate generator, not a classifier.
_LEXICAL_SIGNALS: Sequence[tuple[str, str]] = (
    (r"\btous\b|\btoutes\b|\bjamais\b|\bpersonne ne\b|\bchacun\b", "generalisation"),
    (r"\bexperts?\b|\bscientifiques?\b|\bautorit", "appel_autorite_lex"),
    (r"\bpeur\b|\bmenace\b|\bdanger\b|\bcatastrophe", "peur_alarmisme"),
    (r"\bsi\b.{0,40}\balors\b|\bglissement\b", "pente_glissante"),
    (r"\bdevons\b|\bil faut\b|\bforc", "faux_debat_imperatif"),
    (r"\bcomme tout le monde\b|\btout le monde sait\b", "ad_populum_lex"),
)
# compiled lazily so the module imports with zero side effects
_COMPILED: Optional[List[tuple[Any, str]]] = None


def _compiled_signals() -> List[tuple[Any, str]]:
    global _COMPILED
    if _COMPILED is None:
        import re

        _COMPILED = [(re.compile(p, re.IGNORECASE), n) for p, n in _LEXICAL_SIGNALS]
    return _COMPILED


def _extract_prose(extract: Mapping[str, Any]) -> Optional[str]:
    """Return the prose held by an extract, whichever field carries it.

    Returns ``None`` when no text-bearing field has a non-blank value (the
    extract is metadata-only). Never prints the value — callers only see the
    opaque metrics derived downstream.
    """
    for k in _TEXT_FIELDS:
        v = extract.get(k)
        if isinstance(v, str) and v.strip():
            return v
    return None


def _lexical_signal_count(text: str) -> Dict[str, int]:
    """Count cheap lexical fallacy signals by type. Empty dict if none."""
    low = text.lower()
    out: Dict[str, int] = {}
    for rx, name in _compiled_signals():
        n = len(rx.findall(low))
        if n:
            out[name] = n
    return out


# --- candidate model ------------------------------------------------------


@dataclass
class ExtractProfile:
    """Opaque profile of one extract — metrics only, never content."""

    opaque_id: str
    char_count: int
    has_text: bool
    signal_total: int
    signal_by_type: Dict[str, int] = field(default_factory=dict)

    @property
    def signal_density(self) -> float:
        """Lexical signals per 1000 chars (0.0 when no text)."""
        if self.char_count <= 0:
            return 0.0
        return round(self.signal_total / (self.char_count / 1000.0), 3)

    @property
    def in_sweet_spot(self) -> bool:
        """Substantive enough to mount an argument, small enough for one pipeline
        analysis (not a book). Bounds are module defaults — see ``identify``."""
        return _MIN_CANDIDATE_CHARS <= self.char_count <= _MAX_CANDIDATE_CHARS

    @property
    def low_signal(self) -> bool:
        return self.signal_density <= _MAX_CANDIDATE_DENSITY


# tunable candidate-screen defaults (documented, overridable via ``identify``)
_MIN_CANDIDATE_CHARS = 2000  # ~300-400 words: enough for premise+conclusion+schemes
_MAX_CANDIDATE_CHARS = 50000  # pipeline-feasible single analysis; larger = book
_MAX_CANDIDATE_DENSITY = 0.2  # lexical signals / 1000 chars


@dataclass
class VirtuousCandidate:
    """An extract that passes the cheap candidate screen — NOT confirmed virtuous."""

    opaque_id: str
    char_count: int
    signal_total: int
    signal_density: float

    def as_row(self) -> Dict[str, Any]:
        return {
            "opaque_id": self.opaque_id,
            "chars": self.char_count,
            "signal_total": self.signal_total,
            "signal_density": self.signal_density,
        }


@dataclass
class VirtuousInventory:
    """Opaque inventory of the corpus + the virtuous-candidate narrowing.

    ``candidates`` is a CANDIDATE list (cheap lexical screen). The DERIVED
    virtuous flag (spec §5.1) requires a pipeline run; ``rarity`` reports the
    honest gap when the candidate pool is thin.
    """

    total_sources: int
    total_extracts: int
    text_extracts: int
    metadata_only_extracts: int
    candidates: List[VirtuousCandidate] = field(default_factory=list)
    excluded_too_short: int = 0
    excluded_too_long: int = 0
    excluded_high_signal: int = 0
    size_brackets: Dict[str, int] = field(default_factory=dict)

    @property
    def candidate_count(self) -> int:
        return len(self.candidates)

    @property
    def rarity(self) -> str:
        """Honest rarity signal (fail-loud on a thin pool, never fabricates).

        * ``THIN``  — ≤ 2 candidates: the corpus barely supports a virtuous
          track; flag the gap, do not pad it.
        * ``SCARCE`` — 3–5 candidates: usable but document the scarcity.
        * ``ADEQUATE`` — ≥ 6 candidates.
        """
        n = self.candidate_count
        if n <= 2:
            return "THIN"
        if n <= 5:
            return "SCARCE"
        return "ADEQUATE"


def _opaque_id(source_index: int, extract_index: int) -> str:
    return f"src_{source_index}_ext_{extract_index}"


def _bracket(chars: int) -> str:
    if chars <= 0:
        return "no_text"
    if chars < 2000:
        return "tiny(<2k)"
    if chars < 50000:
        return "sweet(2k-50k)"
    if chars < 200000:
        return "large(50k-200k)"
    return "book(>200k)"


def identify(
    definitions: Sequence[Mapping[str, Any]],
    *,
    min_chars: int = _MIN_CANDIDATE_CHARS,
    max_chars: int = _MAX_CANDIDATE_CHARS,
    max_density: float = _MAX_CANDIDATE_DENSITY,
) -> VirtuousInventory:
    """Narrow a decrypted corpus to virtuous-text candidates (cheap screen).

    Args:
        definitions: the **decrypted in-memory** extract definitions (as returned
            by ``load_extract_definitions`` with the derived key). The module
            never decrypts itself.
        min_chars / max_chars: the sweet-spot bounds for a candidate (substantive
            but pipeline-feasible as one analysis).
        max_density: max lexical-signal density (per 1000 chars) for a candidate.

    Returns:
        A :class:`VirtuousInventory` with opaque profiles and the candidate list.
        Nothing in the result reveals corpus content or source identity.

    The candidates are **unconfirmed** — the spec §5.1 virtuous flag is derived
    from pipeline output (fallacy_count + non-trivial formal/quality axis). This
    function only narrows; confirmation is a separate, gated step.
    """
    inv = VirtuousInventory(
        total_sources=len(definitions),
        total_extracts=0,
        text_extracts=0,
        metadata_only_extracts=0,
    )
    candidates: List[VirtuousCandidate] = []

    for si, src in enumerate(definitions):
        extracts = src.get("extracts", []) or []
        inv.total_extracts += len(extracts)
        for ei, ex in enumerate(extracts):
            oid = _opaque_id(si, ei)
            prose = _extract_prose(ex)
            if prose is None:
                inv.metadata_only_extracts += 1
                inv.size_brackets["no_text"] = inv.size_brackets.get("no_text", 0) + 1
                continue
            inv.text_extracts += 1
            n = len(prose)
            sig = _lexical_signal_count(prose)
            total = sum(sig.values())
            density = round(total / (n / 1000.0), 3) if n else 0.0
            b = _bracket(n)
            inv.size_brackets[b] = inv.size_brackets.get(b, 0) + 1

            if n < min_chars:
                inv.excluded_too_short += 1
                continue
            if n > max_chars:
                inv.excluded_too_long += 1
                continue
            if density > max_density:
                inv.excluded_high_signal += 1
                continue
            candidates.append(
                VirtuousCandidate(
                    opaque_id=oid,
                    char_count=n,
                    signal_total=total,
                    signal_density=density,
                )
            )

    # stable order: lowest density first, then longest (more to analyse)
    candidates.sort(key=lambda c: (c.signal_density, -c.char_count))
    inv.candidates = candidates
    return inv


def render_inventory_report(inv: VirtuousInventory) -> str:
    """Render the opaque inventory as Markdown (for a gitignored artifact).

    Emits opaque IDs and metrics only. Includes the honest rarity signal and the
    mandatory caveat that candidates are unconfirmed (the DERIVED flag needs a
    pipeline run, spec §5.1).
    """
    lines: List[str] = []
    lines.append("# R5 volet-1 — virtuous-text candidate inventory (opaque)")
    lines.append("")
    lines.append("> Privacy HARD: opaque IDs only. No source name, no corpus text.")
    lines.append(
        "> This is a CANDIDATE list (cheap lexical screen). The virtuous flag is "
        "DERIVED from pipeline output (spec §5.1) — unconfirmed here."
    )
    lines.append("")
    lines.append("## Corpus composition")
    lines.append("")
    lines.append(f"- sources: **{inv.total_sources}**")
    lines.append(f"- extracts (total): **{inv.total_extracts}**")
    lines.append(
        f"- extracts with text: **{inv.text_extracts}** "
        f"(metadata-only: {inv.metadata_only_extracts})"
    )
    lines.append("- size brackets:")
    for b in sorted(inv.size_brackets):
        lines.append(f"  - `{b}`: {inv.size_brackets[b]}")
    lines.append("")
    lines.append("## Candidate screen (sweet spot + low lexical signal)")
    lines.append("")
    lines.append(
        f"bounds: `{_MIN_CANDIDATE_CHARS}`–`{_MAX_CANDIDATE_CHARS}` chars, "
        f"density ≤ `{_MAX_CANDIDATE_DENSITY}`/1k chars."
    )
    lines.append("")
    lines.append(
        f"excluded — too short (<{_MIN_CANDIDATE_CHARS}): {inv.excluded_too_short} · "
        f"too long (>{_MAX_CANDIDATE_CHARS}): {inv.excluded_too_long} · "
        f"high signal: {inv.excluded_high_signal}"
    )
    lines.append("")
    lines.append(
        f"**Rarity signal: {inv.rarity}** ({inv.candidate_count} candidate(s))"
    )
    lines.append("")
    if inv.candidates:
        lines.append("| opaque_id | chars | signal_total | density/1k |")
        lines.append("|---|---|---|---|")
        for c in inv.candidates:
            lines.append(
                f"| {c.opaque_id} | {c.char_count} | {c.signal_total} | {c.signal_density} |"
            )
    else:
        lines.append(
            "_(no candidate at this screen — corpus may lack virtuous inputs)_"
        )
    lines.append("")
    lines.append("## Caveat (load-bearing)")
    lines.append("")
    lines.append(
        "The lexical screen is a **recall-oriented candidate generator**. Its "
        "PRECISION is unknown: a long text scoring `density 0.0` often reflects a "
        "language/register mismatch, not virtue; a structurally fallacious text "
        "(non sequitur, circularity) can score zero lexically. **Do not assert a "
        "candidate is virtuous without a pipeline run** confirming `fallacy_count` "
        "≈ 0 AND a non-trivial formal/quality axis (spec §5.1). The next step is "
        "a (budget-gated) pipeline run on the top candidates to derive the flag."
    )
    lines.append("")
    return "\n".join(lines)


# ===========================================================================
# volet-2 — DERIVED virtuous flag from pipeline output (spec §5.1)
# ===========================================================================
#
# Volet-1 (``identify``) is the cheap lexical CANDIDATE screen over the
# *dataset* — it narrows which entries are worth a pipeline run. Volet-2 is the
# *report mode*: once a pipeline has run, the DERIVED flag says whether the
# output characterises the text as virtuous. The two answer the same question
# ("is this virtuous?") at different stages, with different inputs (dataset
# definitions vs a run ``state``) — hence they live together in this module.
#
# Spec §5.1 is unambiguous: a corpus input is virtuous iff its PIPELINE OUTPUT
# shows (a) a low/zero localized-fallacy count AND (b) a non-trivial formal or
# quality axis. The flag is **derived, never asserted**. Spec §5 adds: the
# virtuous variant is NOT a separate skeleton — it is the same 3 acts with the
# emphasis shifted by what the state actually contains. ``detect_virtuous_mode``
# is the single source of truth that each act consults to shift its emphasis.

# Transparent, fixed thresholds (anti-pendule: no curve, no tuning).
# A text is virtuous-titled iff it has ZERO localized fallacies AND a
# non-trivial quality/formal axis. We do NOT title on virtue when a fallacy is
# located — that would hide a real weakness behind a virtue headline. The
# non-trivial-axis guard prevents an empty run (0 fallacies, 0 quality, 0
# formal) from being misread as virtuous (spec §5.1: "so an empty run is not
# misread as virtuous").
_VIRTUOUS_MAX_LOCALIZED_FALLACIES = 0


@dataclass
class VirtuousModeAssessment:
    """DERIVED virtuous-mode flag (spec §5.1) — from pipeline output, never asserted.

    A corpus input is virtuous iff its pipeline output shows (a) zero localized
    fallacies AND (b) a non-trivial **quality** axis — measured virtues the
    evaluator scored > 0 — AND (c, #2975) a fallacy pass that COVERED the
    population (its #2966 coverage record lists every identified unit as
    examined; without the record, or on a partial sample, the flag stays down
    and the reasoning says why). The quality axis is the *title material*: Acte III
    titles on the virtues (spec §5 / DoD #1139), which requires measured virtues
    to title on. This keeps the flag aligned with the G2 non-triviality gate
    (quality is a G2 axis) and with the DoD ("les vertus sont en titre"). A
    consistent PL/FOL theory is not a third signal (#4125): it says that the few
    formulas translated do not contradict each other, which
    ``specialist_roles`` classes as non-discriminating.

    The flag is **derived from state**, never from lexical evidence alone, and
    never fabricated. It governs *emphasis* in the report (the acts title on the
    virtues instead of on the absence of fallacies), per spec §5: "the same 3
    acts with the emphasis shifted by what the state actually contains". It
    never authorises fabricating a fallacy to fill a beat (anti-pendule
    #1019/#369).
    """

    is_virtuous: bool
    fallacy_count: int
    quality_virtues_present: bool
    reasoning: str
    # #3180 — reported detections (a move by another party) are not the
    # speaker's and never count against virtue; they are carried so no reader
    # has to wonder where the detection went.
    reported_fallacy_count: int = 0
    # #4251 — the speaker's fallacies that name no passage, and the fallacies
    # the text attributes to one of its characters. Both are in the record
    # and both disqualify the verdict; they are carried so a reader of the
    # assessment sees what the count left out.
    unattached_fallacy_count: int = 0
    character_fallacy_count: int = 0


def _quality_virtue_names(state: Any) -> List[str]:
    """Return the measured virtue names across all scored arguments.

    Reads the canonical writer key ``scores`` (shared_state.add_quality_score,
    #1150/#1151) with a ``scores_par_vertu`` legacy fallback. A virtue counts
    when at least one argument scored it > 0. De-duplicated, order-preserving.
    Empty when no usable per-virtue map is present.
    """
    quality = _read(state, "argument_quality_scores") or {}
    if not isinstance(quality, dict):
        return []
    names: List[str] = []
    for _arg, qs in quality.items():
        if not isinstance(qs, dict):
            continue
        spv = qs.get("scores")
        if not isinstance(spv, dict):
            spv = qs.get("scores_par_vertu")
        if not isinstance(spv, dict):
            continue
        for vname, vval in spv.items():
            if isinstance(vval, (int, float)) and float(vval) > 0:
                names.append(str(vname))
    seen: set[str] = set()
    unique: List[str] = []
    for n in names:
        if n not in seen:
            seen.add(n)
            unique.append(n)
    return unique


def _localized_fallacy_count(state: Any) -> int:
    """Count the speaker's fallacies that sit on a passage of the document.

    A passage is the row's own ``target_argument_id``, or — when the row names
    none — the unit its quoted words sit on (:func:`fallacy_passage_attachments`).

    #3180 — a fallacy the detector placed in REPORTED speech (``move_author:
    reported``) is not this discourse's fallacy either; what ``reported``
    covers is the table's to say (``MOVE_AUTHOR_DEFINITIONS_FR``, #3754), not
    this docstring's. Denouncing a tu quoque is not committing one, and
    counting it here disqualified virtue-titling for the most virtuous move a
    text can make. Records with no ``move_author`` keep the speaker
    attribution: the absent field is not a third state.

    #4251 — the row that names no passage used to be dropped from this count
    and from the verdict, while the report named it elsewhere: the reader was
    told both « no fallacy » and « this fallacy ». The count now reads the
    row's own words, and a row whose words sit on no unit is not counted here
    but is named by :func:`unattached_speaker_fallacies` — never silently.
    """
    fallacies = _read(state, "identified_fallacies") or {}
    if not isinstance(fallacies, dict):
        return 0
    attachments = fallacy_passage_attachments(state)
    return sum(
        1
        for fid, d in fallacies.items()
        if isinstance(d, dict)
        and is_speaker_move(d)
        and ((d.get("target_argument_id") or "") or str(fid) in attachments)
    )


# --- #4251: the passage a detection sits on ---------------------------------

#: A quotation shorter than this proves no repetition: two words sit in half
#: of any document. The floor is the one passage grouping uses (#4200).
_QUOTE_WORD_FLOOR = 5

#: The words that carry a meaning. A word shorter than this, or one of the
#: French function words, says nothing about WHERE a detection sits.
_WORD_MIN_LEN = 4

#: The French function words: they are in every unit, so they cannot
#: discriminate one passage from another.
_STOP_WORDS = frozenset(
    """le la les un une des et ou mais car donc si que qui est sont a ont au aux
    ce cette ces pour par dans sur avec sans plus moins tout tous toute toutes
    son sa ses leur leurs il elle ils elles on nous vous je me te se en y ne pas
    qu comme alors aussi encore deja tres bien peut etre avoir fait faire dire
    dit l d j m n s t c""".split()
)

#: Below this many meaningful words, a quotation cannot discriminate.
_MATCH_MIN_WORDS = 3


def _row_quotes(row: Mapping[str, Any]) -> List[str]:
    """The words a detection quotes, in the order they are trusted.

    ``problematic_quote`` first — it is the passage the row names — then the
    quotations its ``justification`` carries. Folded for citation, so a
    capitalisation, a typographic quote or a wrapped line does not hide a
    match.
    """
    from .quote_fidelity import normalise_for_citation

    candidates: List[str] = []
    quote = str(row.get("problematic_quote") or "").strip()
    if quote:
        candidates.append(quote)
    justification = str(row.get("justification") or "")
    candidates.extend(re.findall(r"[\"“«'‘]([^\"”»’']{12,400})[\"”»’']", justification))
    out: List[str] = []
    seen = set()
    for candidate in candidates:
        words = normalise_for_citation(candidate)
        if len(words.split()) < _QUOTE_WORD_FLOOR or words in seen:
            continue
        seen.add(words)
        out.append(words)
    return out


def _content_words(text: str) -> List[str]:
    """The meaningful words of a text, de-duplicated, in order.

    Short words and the French function words are dropped: they sit in every
    passage, so they cannot tell one passage from another. The punctuation
    leaves the word: a passage ends on « dossier. » and a citation quotes
    « dossier » — the same word.
    """
    out: List[str] = []
    seen = set()
    for raw in text.split():
        word = raw.strip(".,;:!?()[]«»\"'“”’…-–—")
        if len(word) < _WORD_MIN_LEN or word in _STOP_WORDS or word in seen:
            continue
        seen.add(word)
        out.append(word)
    return out


def _holds(unit_words: Sequence[str], quote_words: Sequence[str]) -> bool:
    """True when the unit's passage HOLDS the quoted words.

    The words must be there, and in the same order: a passage that carries
    them holds the citation, a passage that carries something else does not.
    The empty words — the function words, the short ones — are not asked for:
    they say nothing about WHICH passage it is. The test is deliberately
    strict: a detection is attached to a unit only when the reader can
    check the words on the passage the report shows.
    """
    if len(quote_words) < _MATCH_MIN_WORDS:
        return False
    remaining = list(unit_words)
    for word in quote_words:
        for index, candidate in enumerate(remaining):
            if candidate == word:
                del remaining[: index + 1]
                break
        else:
            return False
    return True


def fallacy_passage_attachments(state: Any) -> Dict[str, List[str]]:
    """The units each passage-less detection sits on (#4251).

    A row that names no ``target_argument_id`` is looked up by the words it
    quotes: the units whose recorded passage HOLDS those words — the words
    are there, in the same order (:func:`_holds`). The attachment holds when
    exactly one unit holds them, or when every unit that holds them belongs
    to ONE passage group — several groups mean the words are not a passage
    of their own, and the row stays without a passage.

    What is not found stays without a passage: the report then tells it as a
    finding on the whole text, never as the absence of a finding.

    No model call: the words are already in the record.
    """
    fallacies = _read(state, "identified_fallacies") or {}
    if not isinstance(fallacies, dict):
        return {}
    from argumentation_analysis.core.passage_groups import passage_groups

    from .lens_convergence import unit_passages

    passages = unit_passages(state)
    if not passages:
        return {}
    groups = passage_groups(passages.keys(), passages)
    group_of = {unit: i for i, group in enumerate(groups) for unit in group}
    unit_words = {
        unit: _content_words(words)
        for unit, words in passages.items()
        if len(words.split()) >= _QUOTE_WORD_FLOOR
    }
    out: Dict[str, List[str]] = {}
    for fid, row in fallacies.items():
        if not isinstance(row, dict):
            continue
        if str(row.get("target_argument_id") or "").strip():
            continue
        for phrase in _row_quotes(row):
            quote_words = _content_words(phrase)
            if len(quote_words) < _MATCH_MIN_WORDS:
                continue
            matched = [
                u for u, words in unit_words.items() if _holds(words, quote_words)
            ]
            if not matched:
                continue
            if len(matched) == 1 or len({group_of.get(u) for u in matched}) == 1:
                out[str(fid)] = sorted(matched)
                break
    return out


def unattached_speaker_fallacies(state: Any) -> Tuple[int, int]:
    """The speaker's fallacies that sit on no recorded argument (#4251).

    Two counts: those whose row quotes a passage of the document, and those
    that name none. Only the second kind is a finding on the whole text; the
    first has a place, outside the arguments we kept (#4284). Both disqualify
    the virtuous verdict, and the reason printed names them. A reported move
    keeps its rule — it is not counted, it is said; a character's fallacies are
    counted by :func:`_character_fallacy_count` and named there.
    """
    fallacies = _read(state, "identified_fallacies") or {}
    if not isinstance(fallacies, dict):
        return 0, 0
    from argumentation_analysis.core.detection_placement import quotation_of_document

    attachments = fallacy_passage_attachments(state)
    quoting = silent = 0
    for fid, d in fallacies.items():
        if not isinstance(d, dict) or is_reported_move(d):
            continue
        if not is_speaker_move(d):
            continue
        if (d.get("target_argument_id") or "") or str(fid) in attachments:
            continue
        if quotation_of_document(state, d.get("problematic_quote")):
            quoting += 1
        else:
            silent += 1
    return quoting, silent


def _character_fallacy_count(state: Any) -> int:
    """The fallacies the text attributes to one of its characters (#4251).

    The verdict used to count the speaker's only, so a text whose record held
    a character's sophisms was declared virtuous while another section of the
    same report named them. The reader was told both things.
    """
    fallacies = _read(state, "identified_fallacies") or {}
    if not isinstance(fallacies, dict):
        return 0
    return sum(
        1
        for d in fallacies.values()
        if isinstance(d, dict) and move_author_of(d) == MOVE_AUTHOR_CHARACTER
    )


def _reported_fallacy_count(state: Any) -> int:
    """#3180 — the fallacies the text REPORTS, not the ones it commits.

    Excluded from ``_localized_fallacy_count`` so they cannot disqualify
    virtue-titling; this count exists so the reasoning can still SAY they were
    found (a detection the report drops silently is the #1019 defect this whole
    family is about).
    """
    fallacies = _read(state, "identified_fallacies") or {}
    if not isinstance(fallacies, dict):
        return 0
    return sum(
        1
        for _f, d in fallacies.items()
        if isinstance(d, dict)
        and (d.get("target_argument_id") or "")
        and is_reported_move(d)
    )


def _fallacy_examined_ids(state: Any) -> Optional[set[str]]:
    """#2975 — opaque ids the per-argument fallacy pass actually examined.

    Reads the coverage record #2966 added (``analysis_coverage``
    ``["fallacy_per_argument"]["unit_ids"]``: the ids the pass SUBMITTED, not
    the ones it merely skipped over). ``None`` = no record (states older than
    #2966, or a caller that does not record): absence of the record is not
    coverage — callers degrade to honest silence, never to a cleanliness
    claim. An empty set (record present, nothing examined) is a real answer.
    """
    cov = _read(state, "analysis_coverage")
    entry = cov.get("fallacy_per_argument") if isinstance(cov, dict) else None
    if not isinstance(entry, dict):
        return None
    ids = entry.get("unit_ids")
    if not isinstance(ids, list):
        return None
    return {str(u) for u in ids}


def detect_virtuous_mode(state: Any) -> VirtuousModeAssessment:
    """DERIVED virtuous-mode flag from pipeline output (spec §5.1).

    The single source of truth for "is this text virtuous?" across the three
    act plugins (Acte I anticipation, Acte II why-it-holds, Acte III virtue
    titling). Operates on a shared ``state`` (pipeline output); never on lexical
    evidence (that is volet-1's cheap screen, which only narrows candidates).

    Returns a :class:`VirtuousModeAssessment`. ``reasoning`` is an opaque
    one-line justification (counts + which axis qualifies) so each act can
    surface it honestly — it carries no source name and no corpus text.

    Anti-pendule: the flag is AND of two real signals (zero localized fallacies
    AND a non-trivial axis). It never inflates: an empty run is explicitly
    non-virtuous, and a single located fallacy disqualifies virtue-titling.
    #2975 adds the third conjunct: « zéro sophisme localisé » is a signal only
    on the population the fallacy pass EXAMINED — a run that examined 3 units
    of 94 and found nothing has established nothing about the other 91, and
    the flag drives Acte I framing, Acte II's centre and Acte III's titling.
    The flag now requires the pass's coverage record (#2966) to cover the
    population; the reasoning names the coverage it stands on.
    """
    fallacy_count = _localized_fallacy_count(state)
    reported_count = _reported_fallacy_count(state)
    # #4251 — the two populations the verdict used to read as zero: a
    # fallacy of the speaker that names no passage, and a fallacy the text
    # attributes to one of its characters. Both are in the record; the
    # report named them elsewhere while this verdict said "none".
    quoting_count, silent_count = unattached_speaker_fallacies(state)
    unattached_count = quoting_count + silent_count
    character_count = _character_fallacy_count(state)
    virtues = _quality_virtue_names(state)
    quality_present = bool(virtues)
    examined = _fallacy_examined_ids(state)
    population = set(_read(state, "identified_arguments") or {})
    covered = examined is not None and bool(population) and population <= examined

    # The mode still requires every recorded row; printed coverage counts
    # passages, without changing that decision (#4199).
    from argumentation_analysis.core.passage_groups import passage_groups
    from .lens_convergence import unit_passages

    groups = passage_groups((str(unit) for unit in population), unit_passages(state))
    seen_passages = (
        sum(bool(set(group) & examined) for group in groups)
        if examined is not None
        else 0
    )

    low_fallacies = fallacy_count <= _VIRTUOUS_MAX_LOCALIZED_FALLACIES
    # Quality drives the titling flag (the title material).
    is_virtuous = (
        low_fallacies
        and not unattached_count
        and not character_count
        and quality_present
        and covered
    )

    if is_virtuous:
        reasoning = (
            f"0 sophisme localisé sur une détection couvrante "
            f"({accord(len(groups), 'passage examiné', 'passages examinés')} "
            f"= toute la population ; toutes les lignes examinées) + vertus mesurées "
            f"({', '.join(sorted(virtues))}) → mode vertueux (titre sur les "
            "vertus, spec §5)."
        )
    else:
        reasons: List[str] = []
        if not low_fallacies:
            reasons.append(
                f"{accord(fallacy_count, 'sophisme localisé', 'sophismes localisés')} → ne titre pas sur les vertus"
            )
        # #4251 — the reason names WHAT was found, never a bare zero: a
        # fallacy of the speaker that names no passage, and a fallacy the
        # text attributes to one of its characters.
        # #4284 — and it says « sans passage » only of the ones that have none.
        if silent_count:
            reasons.append(
                f"{accord(silent_count, 'sophisme du locuteur relevé sans passage', 'sophismes du locuteur relevés sans passage')} "
                "→ ne titre pas sur les vertus"
            )
        if quoting_count:
            reasons.append(
                f"{accord(quoting_count, 'sophisme du locuteur relevé hors des arguments retenus', 'sophismes du locuteur relevés hors des arguments retenus')} "
                "→ ne titre pas sur les vertus"
            )
        if character_count:
            reasons.append(
                f"{accord(character_count, 'sophisme porté par un personnage du texte', 'sophismes portés par des personnages du texte')} "
                "→ ne titre pas sur les vertus"
            )
        if not quality_present:
            reasons.append("aucune vertu mesurée (argument_quality_scores vide)")
        if examined is None:
            reasons.append(
                "couverture de la détection non enregistrée → le silence n'est "
                "pas une vertu (#2975)"
            )
        elif not covered:
            reasons.append(
                f"détection non couvrante sur les lignes enregistrées "
                f"({accord(seen_passages, 'passage examiné', 'passages examinés')} "
                f"sur {len(groups)}) "
                f"→ le silence n'est pas une vertu (#2975)"
            )
        reasoning = "Mode non-vertueux : " + " ; ".join(reasons) + "."

    # #3180 — the reported detections are named in every branch: absent from the
    # speaker's count, never absent from the reasoning.
    if reported_count:
        reasoning += (
            f" Par ailleurs {accord(reported_count, 'sophisme RAPPORTÉ', 'sophismes RAPPORTÉS')} "
            "(geste d'un tiers que le texte dénonce) : non compté(s) ici, "
            "ce n'est pas le locuteur qui les commet."
        )

    return VirtuousModeAssessment(
        is_virtuous=is_virtuous,
        fallacy_count=fallacy_count,
        quality_virtues_present=quality_present,
        reasoning=reasoning,
        reported_fallacy_count=reported_count,
        unattached_fallacy_count=unattached_count,
        character_fallacy_count=character_count,
    )
