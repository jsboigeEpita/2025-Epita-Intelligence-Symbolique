"""FOL formula sanitizer for Tweety's ``FolParser`` (#4290).

Sits between the model's formulas and the belief set the parser reads, the
twin of :mod:`pl_formula_sanitizer` for the first-order lane.

What the parser reads, measured on this seat's JVM (2026-12-29, the probes
``probe_fol.py`` / ``probe_fol2.py`` / ``probe_fol3.py`` of ``.tmp/p4290/``):

* **Operators.** The parser reads the DOUBLE forms ``&&``, ``||``, ``=>`` and
  ``<=>``. The single forms are swallowed into a NAME: ``P(a) & Q(a) -> P(a)``
  is refused with ``Predicate 'P&Q->P' has not been declared``. So a formula
  that writes ``&``/``|``/``->`` must be mapped ONTO the double forms — not the
  other way round.
* **TERM position.** A name used as an ARGUMENT of another application is read
  as a FUNCTOR and must be declared: ``Functor 'MendBridge' has not been
  declared``. The declaration is ``type(thing=mendbridge(thing))`` — with NO
  space around ``=`` (a space is an illegal character of the functor
  definition: ``Illegal characters in functor definition ' mendbridge'``).
* **A predicate is not a functor.** Declaring the name as a predicate does not
  make it serve in TERM position (``Functor 'mendbridge' has not been
  declared``): the declaration must be a functor declaration.
* **The name is not the defect.** A capitalised functor name is accepted as
  such (``type(thing=MendBridge(thing))`` parses); what was missing was the
  declaration.

What the sanitizer does, therefore:

1. maps the operators onto the forms the parser reads (the ASCII singles and
   the Unicode set), leaving every identifier untouched;
2. finds the applications used in TERM position — the ones a nesting-blind
   scan never sees — legalises their name for the functor grammar
   (``[A-Za-z][A-Za-z0-9]*``) and declares them, so the belief set can read
   them;
3. names every formula it could not repair, and never raises: a formula that
   cannot be read is reported, not swallowed.

The scan is nesting-aware: the formulas of the night-337 run nest an
application inside another (``Hope(town_council,
MendBridge(night_crew))``), and the flat regex the metadata builder used
saw neither the inner application nor the constant it carries.

One limit measured on the same JVM: Tweety's IN-JVM reasoner
(``SimpleFolReasoner``) refuses a signature that holds a functor — ``The
Herbrand base is defined only for signatures without functors`` — and the
handler then answers "degraded, no verdict". The external prover decides such
a set (EProver, the lane's default solver), so the belief set is decided
there; the in-JVM reasoner's own limit is named, not hidden.
"""

import logging
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)

#: An identifier as the model writes it (accents included: they are legalised
#: later, not here).
_IDENT = r"[A-Za-z_À-ÖØ-öø-ÿ][A-Za-z0-9_À-ÖØ-öø-ÿ]*"
_IDENT_RE = re.compile(_IDENT)

#: The functor grammar, measured on the JVM: a letter first, then letters or
#: digits — no underscore, no accent.
_LEGAL_FUNCTOR = re.compile(r"^[A-Za-z][A-Za-z0-9]*$")

#: The operators the parser reads, and the forms it refuses. The Unicode set
#: is the one ``FOLLogicAgent.unicode_to_ascii_fol`` already maps; the ASCII
#: singles are the ones the parser reads as part of a name.
_OPERATOR_REPLACEMENTS: Tuple[Tuple[str, str], ...] = (
    ("<->", "<=>"),
    ("->", "=>"),
    ("¬", "!"),
    ("∧", "&&"),
    ("∨", "||"),
    ("→", "=>"),
    ("↔", "<=>"),
    ("∀", "forall "),
    ("∃", "exists "),
)

#: The single ASCII forms, mapped onto the double ones the parser reads.
#: ``&&`` and ``||`` are left alone (the look-around refuses to match them).
_SINGLE_AMP = re.compile(r"(?<!&)&(?!&)")
_SINGLE_PIPE = re.compile(r"(?<!\|)\|(?!\|)")

#: Words that are not constants when they stand alone.
_RESERVED_WORDS = frozenset({"forall", "exists", "and", "or", "not", "true", "false"})


def _map_operators_in_text(text: str) -> str:
    """Map the operator forms of ``text`` onto the ones the parser reads."""
    for old, new in _OPERATOR_REPLACEMENTS:
        text = text.replace(old, new)
    text = _SINGLE_AMP.sub("&&", text)
    text = _SINGLE_PIPE.sub("||", text)
    return text


def map_operators(formula: str) -> str:
    """Map the operators of ``formula`` onto the forms the parser reads.

    The mapping is applied to the text BETWEEN the identifiers only: a name is
    never touched (a name may hold a ``-``, and ``jean-paul`` must survive).
    """
    out: List[str] = []
    position = 0
    for match in _IDENT_RE.finditer(formula):
        out.append(_map_operators_in_text(formula[position : match.start()]))
        out.append(match.group(0))
        position = match.end()
    out.append(_map_operators_in_text(formula[position:]))
    return "".join(out)


@dataclass
class FolApplication:
    """One application of a name to arguments, and where it stands.

    ``term_position`` says the application is an ARGUMENT of another
    application — the position the parser reads as a functor. A flat scan
    cannot tell the two apart, and that is the whole defect (#4290).
    """

    name: str
    args: List[str]
    start: int
    end: int
    term_position: bool = False


@dataclass
class FolScan:
    """What a formula holds: its applications, its constants, its variables."""

    applications: List[FolApplication] = field(default_factory=list)
    constants: Set[str] = field(default_factory=set)
    variables: Set[str] = field(default_factory=set)

    @property
    def predicates(self) -> Dict[str, int]:
        """The applications in PREDICATE position, with their arity."""
        found: Dict[str, int] = {}
        for application in self.applications:
            if application.term_position:
                continue
            arity = len(application.args)
            if not arity:
                continue
            if application.name not in found or found[application.name] < arity:
                found[application.name] = arity
        return found

    @property
    def functors(self) -> Dict[str, int]:
        """The applications in TERM position, with their arity."""
        found: Dict[str, int] = {}
        for application in self.applications:
            if not application.term_position:
                continue
            arity = len(application.args)
            if not arity:
                continue
            if application.name not in found or found[application.name] < arity:
                found[application.name] = arity
        return found


def _matching_paren(text: str, open_index: int) -> Optional[int]:
    """The index of the parenthesis closing the one at ``open_index``."""
    depth = 0
    for index in range(open_index, len(text)):
        if text[index] == "(":
            depth += 1
        elif text[index] == ")":
            depth -= 1
            if depth == 0:
                return index
    return None


def _split_args(text: str) -> List[Tuple[str, int]]:
    """Split an argument list on the commas that are not inside parentheses.

    Each part comes with its offset in ``text``: the offsets of the nested
    applications are read from it, so they stay the offsets of the FORMULA.
    """
    parts: List[Tuple[str, int]] = []
    start = 0
    depth = 0
    for index, char in enumerate(text):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        if char == "," and depth == 0:
            parts.append((text[start:index], start))
            start = index + 1
    parts.append((text[start:], start))
    stripped: List[Tuple[str, int]] = []
    for part, offset in parts:
        text_part = part.strip()
        if not text_part:
            continue
        # The offset of the STRIPPED part: the nested applications are read
        # on the stripped text, so their offsets are relative to it.
        stripped.append((text_part, offset + (len(part) - len(part.lstrip()))))
    return stripped


def scan_applications(formula: str) -> List[FolApplication]:
    """Every application of ``formula``, nesting-aware.

    An application that is an argument of another one is marked
    ``term_position``: the parser reads it as a functor, and it is the
    declaration that was missing.
    """
    applications: List[FolApplication] = []
    index = 0
    length = len(formula)
    while index < length:
        match = _IDENT_RE.match(formula, index)
        if match is None:
            index += 1
            continue
        after = match.end()
        if after < length and formula[after] == "(":
            close = _matching_paren(formula, after)
            if close is None:
                index = after
                continue
            args = _split_args(formula[after + 1 : close])
            applications.append(
                FolApplication(
                    name=match.group(0),
                    args=[arg for arg, _ in args],
                    start=match.start(),
                    end=close + 1,
                )
            )
            base = after + 1
            for arg, offset in args:
                for nested in scan_applications(arg):
                    nested.term_position = True
                    nested.start += base + offset
                    nested.end += base + offset
                    applications.append(nested)
            index = close + 1
        else:
            index = after
    return applications


def scan_formula(formula: str) -> FolScan:
    """What ``formula`` holds: applications, constants, variables.

    A term that starts with an upper-case letter is read as a VARIABLE (the
    rule the metadata builder already used); a term that starts with a lower
    case letter or a digit is a CONSTANT and belongs to the sort.
    """
    applications = scan_applications(formula)
    constants: Set[str] = set()
    variables: Set[str] = set()

    for application in applications:
        for arg in application.args:
            if "(" in arg:
                # A nested application: its own arguments are read there.
                continue
            if not _IDENT_RE.fullmatch(arg):
                # A term that is not a name — a number (``400``). It is a
                # constant: the constant legaliser gives it a legal name.
                constants.add(arg)
                continue
            if arg[0].isupper():
                variables.add(arg)
            else:
                constants.add(arg)

    # The identifiers that stand outside every application: the quantified
    # variable (``forall X:``) and the constants of a formula that is not an
    # application at all.
    covered = [(app.start, app.end) for app in applications]
    position = 0
    outside: List[str] = []
    for start, end in sorted(covered):
        outside.append(formula[position:start])
        position = end
    outside.append(formula[position:])
    for chunk in outside:
        for match in _IDENT_RE.finditer(chunk):
            word = match.group(0)
            if word in _RESERVED_WORDS:
                continue
            if word[0].isupper():
                variables.add(word)
            else:
                constants.add(word)

    return FolScan(applications=applications, constants=constants, variables=variables)


def legalize_functor_name(name: str, taken: Set[str]) -> str:
    """A legal functor name for ``name``, distinct from the names in ``taken``.

    The functor grammar is ``[A-Za-z][A-Za-z0-9]*`` (measured on the JVM): an
    underscore or an accent is refused, so ``Mend_Bridge`` becomes ``MendBridge``
    and ``Écart`` becomes ``Ecart``. A name already taken gets a digit
    suffix, and the result never depends on the iteration order.
    """
    if _LEGAL_FUNCTOR.match(name) and name not in taken:
        return name
    from argumentation_analysis.agents.core.logic.modal_kb_identifier_normalizer import (
        fold_to_ascii,
    )

    base = re.sub(r"[^A-Za-z0-9]", "", fold_to_ascii(name))
    if not base or not base[0].isalpha():
        base = f"f{base}" if base else "functor"
    candidate = base
    count = 1
    while candidate in taken or not _LEGAL_FUNCTOR.match(candidate):
        count += 1
        candidate = f"{base}{count}"
    return candidate


@dataclass
class FolSanitizationResult:
    """The result of sanitizing a batch of FOL formulas."""

    sanitized_formulas: List[str] = field(default_factory=list)
    #: The surface name of a functor -> the name it is declared under.
    symbol_mapping: Dict[str, str] = field(default_factory=dict)
    #: The formulas that could not be repaired, with the reason.
    skipped_formulas: List[Tuple[str, str]] = field(default_factory=list)
    total_input: int = 0
    total_sanitized: int = 0
    #: The declared functors, with their arity.
    functors: Dict[str, int] = field(default_factory=dict)

    def declaration_lines(self, sort: str = "thing") -> List[str]:
        """The declarations the functors need, in the parser's syntax.

        ``type(thing=mendbridge(thing))`` — no space around ``=``: the space is
        an illegal character of the functor definition.
        """
        lines: List[str] = []
        for name, arity in self.functors.items():
            sorts = ", ".join([sort] * arity)
            lines.append(f"type({sort}={name}({sorts}))")
        return lines

    def report(self) -> str:
        """One line naming what was done, for the reason a state carries."""
        parts = [
            f"FOL sanitizer: {self.total_sanitized}/{self.total_input} formulas read"
        ]
        if self.functors:
            names = ", ".join(sorted(self.functors))
            parts.append(f"{len(self.functors)} functor(s) declared ({names})")
        if self.skipped_formulas:
            parts.append(f"{len(self.skipped_formulas)} formula(s) left unread")
        return ", ".join(parts)


class FOLFormulaSanitizer:
    """Repairs the formulas the FOL parser would refuse.

    Usage::

        result = FOLFormulaSanitizer().sanitize_batch(formulas)
        belief_set = result.declaration_lines() + [""] + result.sanitized_formulas
    """

    def sanitize_formula(self, formula: str) -> Optional[str]:
        """Repair one formula; ``None`` when it cannot be read at all."""
        if not formula or not isinstance(formula, str):
            return None
        if formula.count("(") != formula.count(")"):
            return None
        return map_operators(formula)

    def sanitize_batch(self, formulas: List[str]) -> FolSanitizationResult:
        """Repair a batch of formulas and declare the functors they use.

        The names in TERM position are legalised and declared; the operators
        are mapped onto the forms the parser reads. A formula that cannot be
        repaired is reported in ``skipped_formulas`` and left out of the
        belief set — never silently.
        """
        result = FolSanitizationResult(total_input=len(formulas))
        # A formula that cannot be read is named and left out BEFORE the
        # batch is scanned: an unreadable formula must not lend a name to the
        # readable ones (its applications are read on a broken parenthesis
        # balance, and the name it holds would push a real functor aside).
        texts: List[str] = []
        for text in formulas:
            if not isinstance(text, str) or not text.strip():
                continue
            if text.count("(") != text.count(")"):
                result.skipped_formulas.append(
                    (text, "unbalanced parentheses — the formula is not a formula")
                )
                logger.warning(
                    "Skipped FOL formula (unbalanced parentheses): '%s'", text[:80]
                )
                continue
            texts.append(text)

        # The names the batch uses as predicates: a functor may not carry one
        # of them (the parser reads a name in TERM position as a functor, and
        # a name declared twice is refused).
        predicate_names: Set[str] = set()
        for text in texts:
            predicate_names.update(scan_formula(text).predicates)

        taken: Set[str] = set(predicate_names)
        symbol_mapping: Dict[str, str] = {}
        functors: Dict[str, int] = {}

        for text in texts:
            scan = scan_formula(text)
            term_applications = [
                app for app in scan.applications if app.term_position and app.args
            ]
            renames: List[Tuple[int, int, str]] = []
            for application in term_applications:
                declared = symbol_mapping.get(application.name)
                if declared is None:
                    declared = legalize_functor_name(application.name, taken)
                    symbol_mapping[application.name] = declared
                    taken.add(declared)
                renames.append(
                    (
                        application.start,
                        len(application.name),
                        declared,
                    )
                )
                arity = len(application.args)
                if functors.get(declared, 0) < arity:
                    functors[declared] = arity

            repaired = text
            if renames:
                # From the last name to the first: the offsets stay valid.
                pieces: List[str] = []
                position = 0
                for start, length, declared in sorted(renames):
                    pieces.append(repaired[position:start])
                    pieces.append(declared)
                    position = start + length
                pieces.append(repaired[position:])
                repaired = "".join(pieces)

            sanitized = self.sanitize_formula(repaired)
            if sanitized is None:
                result.skipped_formulas.append(
                    (text, "unbalanced parentheses — the formula is not a formula")
                )
                logger.warning(
                    "Skipped FOL formula (unbalanced parentheses): '%s'", text[:80]
                )
                continue
            result.sanitized_formulas.append(sanitized)

        result.total_sanitized = len(result.sanitized_formulas)
        result.symbol_mapping = dict(symbol_mapping)
        result.functors = dict(functors)
        logger.info(
            f"FOLFormulaSanitizer: {result.total_sanitized}/{result.total_input} "
            f"formulas sanitized, {len(result.skipped_formulas)} skipped"
        )
        return result


def sanitize_fol_formulas(formulas: List[str]) -> FolSanitizationResult:
    """Repair a batch of FOL formulas (the function form of the class)."""
    return FOLFormulaSanitizer().sanitize_batch(formulas)
