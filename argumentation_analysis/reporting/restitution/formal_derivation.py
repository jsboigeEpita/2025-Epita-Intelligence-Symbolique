# -*- coding: utf-8 -*-
"""Extract the tested-inference content carried by formal-axis state records.

#1914 (constat 1, tranche Acte II) : « Solver badges without derivations ».
The state records of the three logic axes DO carry the concrete tested
content — ``formulas`` (the actual clauses), ``model``, ``axiom_count`` for
PL, ``inferences`` for FOL — but the restitution collapsed them to counts
(« N jeux de phrases PL consistants »). This module extracts a
bounded, reader-orientable rendering of WHAT WAS TESTED so both Acte II
surfaces (the ``TENUE FORMELLE`` anchors and the #1914 role statements) can
hand the conductor the derivation material instead of a bare badge.

Anti-fabrication contract (the #1941 discipline applied to Acte II):

* the fragment is built ONLY from formula strings actually present in the
  record — nothing is invented, reformulated or translated here (the
  conducted LLM translates in its own words; we hand it material);
* placeholder strings the writers emit when they carried no real formula
  (``CL(0 conditionals): …``, ``DL: Knowledge base is consistent.``,
  pasted titles/URLs) are NOT derivations — an axis whose decided records
  carry only placeholders yields ``None`` and the surfaces render the
  honest absence (« contenu testé non disponible »), never a dressed-up
  counter;
* content-derived atoms (underscored identifiers transcribed from the
  corpus) are local processing material — on GitHub-indexed surfaces the
  caller must scrub them (privacy HARD, same rule as render excerpts).
"""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Tuple

from .fr_accord import accord

# Writers emit these lead-ins when the record carries NO real formula —
# a status message, not tested content. Measured on real dumps
# (CL/QBF/DL placeholders, pasted transcript titles with URLs).
_PLACEHOLDER_PREFIXES: Tuple[str, ...] = (
    "CL(",
    "DL:",
    "QBF:",
    "KB ",
    "Knowledge base",
)

_MAX_ATOMS = 3
_ATOM_CHAR_CAP = 56
_TOTAL_FORMULA_CAP = 12

# #2882 — the one default-mode admission rule, shared by the formal axes'
# folded subsections and the Dung canonical line. The issue's R1 as issued
# (« canonique Dung : 1 token, ≤ 40 car. » — the inline predicate
# ``" " not in a and len(a) <= 40``) cannot be adopted bare: confronted with
# the strings it admits (90 real campaign dumps, local inspection), 454 of
# its 519 unique admissions are underscore-joined SENTENCE TRANSCRIPTIONS —
# the FOL/PL atom naming swaps spaces for underscores, so a whole corpus
# proposition is one punctuation-free token (« <mot>_<mot>_<mot> », 3-6
# word-runs, ≤ 40 chars). The Dung side never hits this (its atoms keep
# their spaces: 0/717 real atoms pass R1), which is why the same predicate
# looked safe there. The guard: a string that is a word SEQUENCE (≥ 3 runs
# of ≥ 3 letters) carrying no logic symbol is a transcription whatever its
# separator — machine atoms carry symbols (``p(a)``, ``¬(p∧q)``, ``a->b``)
# or stay under three word-runs (``pred_alpha``).
_CANONICAL_ATOM_CHAR_CAP = 40
_TRANSCRIBED_WORD_RUNS = 3
_LOGIC_SYMBOL_RE = re.compile(r"[∧∨¬→←↔⇒⇐∀∃≡⊕⊤⊥()!&|<>=]")
_WORD_RUN_RE = re.compile(r"[A-Za-zÀ-ÿ]{3,}")


def is_machine_shaped(text: str) -> bool:
    """#2882 — a tested-content string the folded annex may cite by default.

    One definition for both surfaces (the three formal-axis subsections and
    the Dung machinery's canonical line): the R1 bound (one token, ≤ 40
    chars) completed by the transcribed-sentence guard measured above. A
    spaced string never passes (R1's bound — the next-more-permissive rules
    R2-R4 measured +688 to +1955 admissions beyond R1, of which 322-404
    prose-shaped); an underscore-joined sentence never passes either.
    """
    stripped = text.strip()
    if " " in stripped or len(stripped) > _CANONICAL_ATOM_CHAR_CAP:
        return False
    if _LOGIC_SYMBOL_RE.search(stripped):
        return True
    return len(_WORD_RUN_RE.findall(stripped)) < _TRANSCRIBED_WORD_RUNS


# #1914 criterion 6 — the folded appendix carries one subsection per formal
# axis under this stable ref, the twin of ``dung_reader.appendix_ref`` for the
# derivation material (« Annexe Dung[label] » ⇄ « Annexe FOL[dérivations] »).
# Produced here, next to the axis vocabulary, so a citer imports one spelling.
_AXIS_REF_FAMILIES: Tuple[str, ...] = ("FOL", "PL", "modale")


def formal_axis_ref(family: str) -> str:
    """The stable opaque appendix ref of a formal axis (#1914 criterion 6)."""
    return f"Annexe {family}[dérivations]"


# #1605 — the formal containers are shared: a CONDITIONAL-LOGIC (``CL(...)``),
# QBF (``QBF:``) or DESCRIPTION-LOGIC (``DL:``) verdict lands in the PL or FOL
# container. A guest entry is not one of our PL/FOL translations: it must not
# credit the host axis, and it is not counted among our logic translations
# (#4207 method note). Single definition — act3's ``_is_guest_formal_entry``
# and the reading record both read this one.
_GUEST_FORMULA_MARKERS: Tuple[str, ...] = ("dl:", "cl(", "qbf:")


def is_guest_formal_entry(result: Any) -> bool:
    """True when a record in a formal container was written by ANOTHER formalism.

    #1605: ``fol_analysis_results`` also receives Description Logic verdicts
    (``state_writers._write_dl_to_state`` renders them as
    ``formulas=["DL: <message>"]``), and ``propositional_analysis_results``
    receives Conditional-Logic (``CL(...)``) and QBF ones. Sharing a container
    is a storage decision and is fine; letting a GUEST verdict credit the HOST
    axis is not — measured on 2 of 3 real corpora, the ``formal_fol`` axis was
    carried solely by a DL prose entry on runs where the real FOL theory failed
    to parse, so the conclusion was granted first-order support that no
    first-order solver ever produced.

    Conservative on purpose: only an entry whose formulas are *all* guest
    markers is treated as a guest, so a real theory that happens to mention a
    marker keeps its credit.
    """
    if not isinstance(result, dict):
        return False
    formulas = result.get("formulas")
    if not isinstance(formulas, list) or not formulas:
        return False
    return all(
        isinstance(f, str) and f.strip().lower().startswith(_GUEST_FORMULA_MARKERS)
        for f in formulas
    )


def is_real_formula(text: str) -> bool:
    """A formula string qualifies as tested content unless it is a
    writer placeholder (status message, pasted title, URL).

    Public since #3149: the reading-bounds line counts tested formulas, and a
    second definition of « real formula » there would drift from this one.
    """
    stripped = text.strip()
    if not stripped:
        return False
    if any(stripped.startswith(p) for p in _PLACEHOLDER_PREFIXES):
        return False
    if "http://" in stripped or "https://" in stripped:
        return False
    return True


def _readable_atom(formula: str) -> str:
    """Underscored identifiers → spaced words, bounded length.

    The atoms are transcribed identifiers (``device_is_broken``) or short
    clauses — already semi-readable once underscores become spaces. The
    conducted LLM translates them into prose; this only makes them
    hand-over-able."""
    spaced = formula.strip().replace("_", " ")
    if len(spaced) > _ATOM_CHAR_CAP:
        spaced = spaced[: _ATOM_CHAR_CAP - 1].rstrip() + "…"
    return spaced


def _records_with_verdict(
    records: Any,
    verdict_reader: Callable[[Dict[str, Any]], Optional[bool]],
    verdict: bool,
) -> List[Dict[str, Any]]:
    if not isinstance(records, list):
        return []
    return [r for r in records if isinstance(r, dict) and verdict_reader(r) is verdict]


def scan_tested_content(
    records: Any,
    verdict_reader: Callable[[Dict[str, Any]], Optional[bool]],
) -> Tuple[List[str], int]:
    """The formula strings a DECIDED record set carries, verbatim.

    Returns ``(real, placeholders)``: the strings that qualify as tested
    content (in record order, duplicates kept — the caller caps and de-dupes),
    and how many were rejected by :func:`is_real_formula`. One reader of the
    ``formulas`` shape, shared by the readable rendering below and by the
    folded appendix (#1914 criterion 6) — a second loop over the same shape
    would be a second way to misread it. Undecided records (``None``) are
    dropped, never collapsed into a verdict (#1019).
    """
    real: List[str] = []
    placeholders = 0
    for record in records if isinstance(records, list) else []:
        if not isinstance(record, dict):
            continue
        if verdict_reader(record) is None:
            continue
        formulas = record.get("formulas")
        if not isinstance(formulas, list):
            continue
        for formula in formulas:
            if not isinstance(formula, str):
                continue
            if is_real_formula(formula):
                real.append(formula)
            else:
                placeholders += 1
    return real, placeholders


# A unit literal is an optional negation followed by ONE atom term: a PL/modal
# identifier (``p``) or a FOL ground atom (``mortal(socrates)`` — flat terms
# only, no nested parens: a nested term does not localize and stays honest).
# #3146: whitespace is allowed between ``!`` and the atom — the translator
# writes ``! p``, and rejecting the space made the localizer miss the exact
# pair the run had recorded as the core.
_UNIT_LITERAL = re.compile(
    r"^\s*(!?)\s*([A-Za-z_][A-Za-z0-9_]*(?:\([A-Za-z0-9_,\s]*\))?)\s*$"
)


def _locate_conflict_pair(
    formulas: List[str],
) -> Optional[Tuple[str, str]]:
    """The complementary unit-literal pair of a whole-KB refutation, if any.

    #2960: a refuted record is a whole-KB consistency check — its verdict
    belongs to the formulas IN CONFLICT, not to whichever formula happens to
    come first in list order. The offline localization this pipeline can do
    without a solver is the unit-clause pair (``a`` asserted by one formula,
    ``!a`` by another). A conflict spread over compound formulas is NOT
    localized: the caller renders the honest absence instead of pinning the
    refutation on the record's first formulas.
    """
    seen: Dict[str, Tuple[str, int]] = {}
    for index, formula in enumerate(formulas):
        match = _UNIT_LITERAL.match(formula)
        if not match:
            continue
        polarity, atom = match.groups()
        if atom in seen:
            other_polarity, other_index = seen[atom]
            if other_polarity != polarity:
                return formulas[other_index], formulas[index]
        else:
            seen[atom] = (polarity, index)
    return None


def _recorded_core_formulas(record: Dict[str, Any]) -> List[str]:
    """The formulas the run itself recorded as the conflict core (#3122).

    ``consistency_cause.core.indices`` with ``mus`` true is the minimal
    unsatisfiable core the solver-side deletion sweep computed — the exact
    conflict, already minimised. Re-deriving it offline (the unit-literal
    localizer) is a weaker second producer of the same fact. The degraded
    whole-theory shape (``mus`` false) is NOT a core: nothing was minimised,
    and rendering every formula would pin the refutation on the batch —
    #2960's defect in another font. Placeholder strings stay out (the
    anti-fabrication contract holds on this path too).
    """
    cause = record.get("consistency_cause")
    if not (isinstance(cause, dict) and cause.get("mus") is True):
        return []
    core = cause.get("core")
    if not (isinstance(core, dict) and isinstance(core.get("indices"), list)):
        return []
    formulas = record.get("formulas")
    if not isinstance(formulas, list):
        return []
    out: List[str] = []
    for index in core["indices"]:
        if isinstance(index, int) and 0 <= index < len(formulas):
            formula = formulas[index]
            if isinstance(formula, str) and is_real_formula(formula):
                out.append(formula)
    return out


def _cause_units(cause: Any) -> List[str]:
    """The source units the cause names, when it names any (#3146).

    A ``batch_attribution`` cause names the whole unsplittable batch's
    units; the split causes name their sides. Either way the binding is to
    that unit SET — never to one unit the state did not single out.
    """
    if not isinstance(cause, dict):
        return []
    units: "set[str]" = set()
    for pair in cause.get("pairs") or []:
        if not isinstance(pair, dict):
            continue
        for side in pair.get("sources") or []:
            if isinstance(side, list):
                units.update(u for u in side if isinstance(u, str))
    return sorted(units)


def _quoted_atoms(atoms: List[str], extra: int) -> str:
    """The bounded hand-over rendering shared by the three selection paths."""
    quoted = ", ".join(f"« {a} »" for a in atoms)
    suffix = (
        f" (+{accord(extra, 'autre formule', 'autres formules')})" if extra > 0 else ""
    )
    return quoted + suffix


def extract_tested_content(
    records: Any,
    verdict_reader: Callable[[Dict[str, Any]], Optional[bool]],
    refuted: bool,
    max_atoms: int = _MAX_ATOMS,
) -> Optional[str]:
    """Bounded rendering of what the axis actually tested (see
    :func:`tested_content_and_units` — the same reader, content only)."""
    content, _units = tested_content_and_units(
        records, verdict_reader, refuted, max_atoms
    )
    return content


def tested_content_and_units(
    records: Any,
    verdict_reader: Callable[[Dict[str, Any]], Optional[bool]],
    refuted: bool,
    max_atoms: int = _MAX_ATOMS,
) -> Tuple[Optional[str], List[str]]:
    """``(content, units)`` — the projection the acts read (#1914, #3146).

    The reader itself is :func:`read_tested_content`, which also tells the
    caller WHICH absence it hit (#3179) and how many real formulas it saw.
    This stays a projection so an existing two-value unpack keeps working
    without a second implementation of the rule.
    """
    read = read_tested_content(records, verdict_reader, refuted, max_atoms)
    return read.text, read.units


# #3179 — the two absences ``None`` used to conflate. They say different
# things about the run, so they get different names and the acts word them
# differently: the first is an outage of the record, the second is a verdict
# whose subject could not be pinned to a specific inference.
ABSENT_NO_FORMULA = "no_formula"  # placeholder-only or empty record set
ABSENT_CONFLICT_NOT_LOCALISED = "conflict_not_localised"  # real formulas, no pair


class TestedContent(NamedTuple):
    """What an axis tested, and — when there is no rendering — which absence.

    ``text`` is the bounded rendering (``None`` when absent); ``absence`` is
    one of the ``ABSENT_*`` constants when ``text`` is ``None``, else
    ``None``; ``units`` are the opaque unit ids a recorded core names;
    ``n_formulas`` is how many REAL formulas the decided records carry
    (``0`` for a placeholder-only or empty set).
    """

    text: Optional[str]
    units: List[str]
    absence: Optional[str]
    n_formulas: int


def read_tested_content(
    records: Any,
    verdict_reader: Callable[[Dict[str, Any]], Optional[bool]],
    refuted: bool,
    max_atoms: int = _MAX_ATOMS,
) -> TestedContent:
    """Bounded rendering of what the axis actually tested, with the source
    units a recorded core names, and the absence it hit when there is none.

    ``refuted=True`` selects the REFUTED records (the decisive derivation:
    what failed); ``refuted=False`` the verified ones (a sample of what
    passed, never any unit claim).

    #2960: for a refuted record the content is the CONFLICT — never the
    record's first formulas in list order: a KB-level refutation pinned on
    whatever comes first names an inference the solver never singled out.
    #3146: the conflict the run itself minimised comes FIRST —
    ``consistency_cause.core.indices`` (``mus`` true) IS the tested content,
    and its source units ride along so the act binds the verdict to the
    batch's moves instead of « attached to no move ». When no core is
    recorded, the offline unit-literal localizer is the fallback; when the
    conflict does not localize either (compound formulas, spread conflict),
    there is no localizable tested content and the decisive role must not
    fire against a specific inference.

    #3179: the caller learns WHICH absence it got — ``ABSENT_NO_FORMULA``
    (nothing real to show: placeholder-only or empty) or
    ``ABSENT_CONFLICT_NOT_LOCALISED`` (real formulas, no localisable
    conflict), together with how many real formulas the records carry. The
    two used to be one ``None`` and one sentence claiming the content was
    absent while the state held it.
    """
    selected = _records_with_verdict(records, verdict_reader, verdict=not refuted)
    real, placeholders = scan_tested_content(selected, verdict_reader)
    if refuted:
        for record in selected:
            core = _recorded_core_formulas(record)
            if not core:
                continue
            atoms = [_readable_atom(f) for f in core[:max_atoms]]
            return TestedContent(
                _quoted_atoms(atoms, len(core) - len(atoms)),
                _cause_units(record.get("consistency_cause")),
                None,
                len(real),
            )
        conflict = _locate_conflict_pair(real)
        if conflict is None:
            absence = ABSENT_CONFLICT_NOT_LOCALISED if real else ABSENT_NO_FORMULA
            return TestedContent(None, [], absence, len(real))
        atoms = [_readable_atom(f) for f in conflict]
    else:
        atoms = [_readable_atom(f) for f in real[:max_atoms]]
    if not atoms:
        return TestedContent(None, [], ABSENT_NO_FORMULA, len(real))
    return TestedContent(
        _quoted_atoms(atoms, len(real) + placeholders - len(atoms)),
        [],
        None,
        len(real),
    )


def fol_inference_sentence(record: object) -> str:
    """#3545 (ask 6) — one act sentence per ``inferences`` record.

    The conclusion-query wiring (``_fol_entailment_inferences``) records the
    tri-state verdict per marked unit; this is its one reader:

    * ``not_entailed`` — "la conclusion ne s'ensuit pas des prémisses
      énoncées";
    * ``entailed`` — "la conclusion s'ensuit des prémisses énoncées";
    * ``no_verdict`` (and anything that is not a record) — nothing: a query
      the reasoner never answered supports no sentence (#2447), and a
      sentence without an ``inferences`` record behind it is the act the
      issue forbids.

    The wording carries the ``s'ensuit`` motif the panel measurement grepped
    for (0 of 10 documents) — the sentence is the render's answer to it.
    """
    if not isinstance(record, dict):
        return ""
    verdict = str(record.get("verdict") or "").strip()
    if verdict == "entailed":
        return "la conclusion s'ensuit des prémisses énoncées"
    if verdict == "not_entailed":
        return "la conclusion ne s'ensuit pas des prémisses énoncées"
    return ""
