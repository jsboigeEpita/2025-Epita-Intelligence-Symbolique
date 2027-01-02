"""#4347 — what the « Spectacular » tab draws: the run the visitor asked for.

The tab used to draw an invented analysis (#4347): a state that never came
from a run, a badge that said so in English, and a tab that stayed open when
the API was down because it needed nothing from it.

Here is what replaces it. The tab reads the run the analysis page already
started (``POST /api/report/runs``, #4319) — same identifier, same in-memory
store, same stated reading time, **no second run and no new paid call**. This
module is the reader: it takes the state that run built and gives the page a
**closed list** of fields, section by section.

Three rules hold the reader:

- **The closed list.** The fields that may leave the process are named here,
  once, and nowhere else. A field that is not named does not leave.
- **No internal identifier in what the page shows.** The page draws a passage
  by its words: an argument is shown as its text, never as ``arg_3``. A part
  that has no value is left out — never drawn as « null » — and a value that
  IS an identifier never travels.
- **An absence is named, never filled.** A section the run left empty says
  which of the three causes applies: the phase did not run, it failed (with
  its cause), or it ran and found nothing. A zero never stands for an absence.

**Fewer sections, each answering one question** (#4350): what the analysis
found in the text, which fallacies it saw, what answers each argument, how
solid each argument is, who attacks whom and who is left standing, the
debate, the vote, the three acts. The other solvers (formal logic, ASPIC+,
rankings, bipolar, belief revision) wait: a section without a reader's
question behind it is not drawn. The two solvers of beliefs answer two
questions of their own since #4349 (queue row 411) — which argument is set
aside, by whom, and what falls with it; what the run recorded of the sets of
arguments accepted together. Of these, one says something of the text since
#4370 — the set that leaves out the arguments the fallacy search flagged,
whose arguments are shown by their words; the sets formed by rank and by
mark are **reported and not shown** (they say nothing of the text).

**Every reader reads the shape its phase really writes** — the state writers
(``state_writers`` / ``shared_state``), not a shape remembered from another
record. A decimal stays a decimal (a mark of 0.445 is not 0), and the
writer's own notations are removed before the page: a unit's ``[quote: "…"]``
tail becomes the passage beside the argument, a justification's
``[taxonomy:…]`` / ``[trace:…]`` tags never leave.

The text the run was given does not come back: the state holds it, the reader
does not read it.
"""

from dataclasses import dataclass
import re
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from argumentation_analysis.core.detection_placement import (
    justification_without_tags,
    passage_ends_a_sentence,
    passage_to_sentence_end,
)
from argumentation_analysis.core.fallacy_attribution import reason_of
from argumentation_analysis.core.skip_causes import skip_cause_sentence  # #4420
from argumentation_analysis.reporting.restitution import native_dung
from argumentation_analysis.reporting.restitution.cited_units import (
    CUT_MARKER,
    governance_origin,
    qualitative_support_band,
    truncate_at_boundary,
    unit_statement_and_quote,
)
from argumentation_analysis.reporting.restitution.figure_scales import (
    penalised_sum_on_its_maximum,
    sum_on_its_maximum,
)
from argumentation_analysis.reporting.restitution.virtue_labels import VIRTUE_DISPLAY_FR

from .proposal_models import (
    SpectacularField,
    SpectacularFieldKind,
    SpectacularSection,
    SpectacularSectionStatus,
)


#: A field of the closed list: its key, what the page calls it, how the page
#: draws it.
@dataclass(frozen=True)
class FieldSpec:
    key: str
    label: str
    kind: SpectacularFieldKind


@dataclass(frozen=True)
class SectionSpec:
    """One section of the tab: what it is called, what fills it, what it reads.

    ``capabilities`` names the phases that fill the section. They are the
    engine's own names, so a run that does not carry that phase says so
    instead of showing an empty section with no cause.
    """

    key: str
    title: str
    capabilities: Tuple[str, ...]
    fields: Tuple[FieldSpec, ...]
    read: Callable[[Any], Dict[str, Any]]


# ──── The vocabulary of the page ────
#
#
#: What the page calls the parts of an item, in French. The keys a reader
#: writes are the vocabulary of the machinery; the page shows these.
_ITEM_LABELS = {
    "appréciation": "Appréciation",
    "argument": "Argument",
    "attaque": "Attaque",
    "autres_gagnants": "Autres gagnants",
    "bilan": "Bilan",
    "cible": "Cible",
    "confiance": "Confiance",
    "contre": "Contre-argument",
    "échanges": "Échanges",
    "en_suspens": "En suspens",
    "famille": "Famille",
    "force": "Force",
    "issue": "Issue",
    "justification": "Justification",
    "le_reste": "Le reste",
    "note": "Note",
    "origine": "Origine",
    "passage": "Passage",
    "perd_appui": "Perdrait son appui",
    "point": "Point",
    "réplique": "Réplique",
    "revendication": "Revendication",
    "soutenus": "Soutenus",
    "soutien": "Soutien",
    "tombe_avec": "Tombe avec lui",
    "type": "Type",
    "vise": "Vise",
    "vertus": "Vertus",
    "vainqueur": "Gagnant",
    "écartés": "Écartés",
}


def _labelled(item: Any) -> Any:
    """An item of a section, with its parts named the way the page names them.

    The renaming is recursive: an item may hold items of its own (the
    debate's exchanges), and a part named in English would reach the page.
    """
    if isinstance(item, dict):
        return {
            _ITEM_LABELS.get(str(key), str(key)): _labelled(value)
            for key, value in item.items()
        }
    if isinstance(item, list):
        return [_labelled(entry) for entry in item]
    return item


# Each reader takes the state the run built and gives the fields it may send.
# A reader that finds nothing gives an empty mapping: the section then says
# which cause applies.


def _get(state: Any, name: str, default: Any) -> Any:
    """Read one attribute of the state, whatever the state is."""
    value = getattr(state, name, default)
    return default if value is None else value


def _text(value: Any) -> Optional[str]:
    """A passage, or nothing: never a number, never an object."""
    if isinstance(value, str) and value.strip():
        return value
    return None


def _decimal(value: Any) -> Optional[float]:
    """A mark, as it was written: a decimal stays a decimal (#4350).

    The reader used to end on ``int(value)``: of the 749 decimals on the
    panel's ten recorded states, 313 were shown as ``0`` — a counter-
    argument's 0.445, a confidence's 0.6, a quality's 3.7 read as 3. A mark
    is not a count, and a count is not a mark.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _stored_unit(state: Any, identifier: Any) -> Optional[str]:
    """The text the state stores for an argument, by its identifier.

    ``None`` when the identifier names no argument the state holds: the page
    never shows the identifier itself.
    """
    if not isinstance(identifier, str) or not identifier.strip():
        return None
    arguments = _get(state, "identified_arguments", {})
    if isinstance(arguments, dict):
        text = arguments.get(identifier)
        if isinstance(text, str) and text.strip():
            return text
    return None


#: The identifiers the state mints for the things this tab shows. A model's
#: own words may quote one (« l'argument arg_46 tient ») — the page shows
#: what the argument says, never the name the machinery gave it (#4350).
_UNIT_ID_RE = re.compile(r"\b(arg|fallacy|ca|dung)_(\d+)\b")

#: What the page calls a thing the state names but does not describe: an
#: absence is named, never filled.
_UNNAMED_UNITS = {
    "arg": "un argument",
    "ca": "un contre-argument",
    "dung": "un graphe d'arguments",
    "fallacy": "un sophisme",
}

#: How much of a unit's words the page shows in place of its name.
_UNIT_WORDS_CAP = 160


def _unit_words(state: Any, identifier: str) -> Optional[str]:
    """What the unit the identifier names says — or nothing.

    The state holds the words of the things this tab shows: an argument by
    its statement, a fallacy by the passage it was seen in, a
    counter-argument by what it answers. What the state does not hold is
    named as an absence.
    """
    kind = identifier.rsplit("_", 1)[0]
    if kind == "arg":
        return _unit_statement(state, identifier)
    if kind == "fallacy":
        fallacies = _get(state, "identified_fallacies", {})
        record = fallacies.get(identifier) if isinstance(fallacies, dict) else None
        if isinstance(record, dict):
            return _text(record.get("problematic_quote")) or _text(record.get("type"))
        return None
    if kind == "ca":
        for record in _get(state, "counter_arguments", []):
            if isinstance(record, dict) and record.get("id") == identifier:
                return _text(record.get("counter_content"))
        return None
    return None


def _unit_phrase(state: Any, identifier: str) -> str:
    """What the page shows in place of an identifier.

    The words of the unit when the state holds them, a named absence when
    it does not.
    """
    words = _unit_words(state, identifier)
    if words:
        return f"« {truncate_at_boundary(words, _UNIT_WORDS_CAP)} »"
    kind = identifier.rsplit("_", 1)[0]
    return _UNNAMED_UNITS.get(kind, "un élément de l'analyse")


# --- #4423 — the marks the writers leave in the texts they hand over ------

#: The label a quality score carries: ``[quality=…]`` in front of the text
#: the score was given for.
_QUALITY_MARK = re.compile(r"\[quality=[^\]]*\]\s*")

#: The opening a fallacy's own reading carries: ``our reading of it [type]:``.
#: The label may arrive cut (the page caps what it shows), so the opening is
#: removed whether its bracket is closed or not.
_READING_MARK = re.compile(r"our reading of it \[([^\]\[]*)\]?:?")

#: The opening the passage a reading answers carries: ``passage: «…»``.
_PASSAGE_MARK = re.compile(r"passage: «[^»]*»\s*")

#: The notation a writer appends to a unit's text: the statement, then the
#: passage it quotes. It may arrive cut (the producer's echo stops at 200
#: characters), so the head alone takes the rest with it.
_QUOTE_MARK = re.compile(r'\[quote:\s*".*?"\]\s*', re.DOTALL)
_QUOTE_HEAD = re.compile(r'\[quote:\s*".*$', re.DOTALL)


def _without_writer_marks(text: Any) -> str:
    """The text without the marks the writers leave in it.

    #4423 — the writers stamp their own words on what they hand over: the
    label of a quality, the opening of a reading, the passage it quotes,
    the trace of the descent. The page shows what the thing says — a
    reader that shows the stamp shows the machinery, not the finding.

    The marks are the run's words: they are removed here, once, for every
    reader — the same rule as the names of the machinery (#4350).
    """
    said = str(text or "")
    said = _QUALITY_MARK.sub("", said)
    said = _READING_MARK.sub("", said)
    said = _PASSAGE_MARK.sub("", said)
    said = justification_without_tags(said)
    if "| Reasoning path" in said:
        # The descent's trace: the reason ends before it (the report's own
        # rule, #4271 — the trace is the run's words, not the finding's).
        said = reason_of(said)
    said = _QUOTE_MARK.sub("", said)
    said = _QUOTE_HEAD.sub("", said)
    return said.strip()


def _without_unit_ids(value: Any, state: Any) -> Any:
    """Every text the page receives, without the names of the machinery.

    One seam for the whole answer: the rule is the reader's, so it is
    applied where the answer leaves, not in each reader (#4350).
    """
    if isinstance(value, str):
        said = _UNIT_ID_RE.sub(lambda match: _unit_phrase(state, match.group(0)), value)
        return _without_writer_marks(said)
    if isinstance(value, list):
        return [_without_unit_ids(item, state) for item in value]
    if isinstance(value, dict):
        return {key: _without_unit_ids(inner, state) for key, inner in value.items()}
    return value


def _unit_statement(state: Any, identifier: Any) -> Optional[str]:
    """An argument's own words, by its identifier — the statement alone.

    The stored text carries the extractor's notation (the passage it
    quoted); the page shows the argument, and the passage beside it.
    """
    stored = _stored_unit(state, identifier)
    if stored is None:
        return None
    statement, _quote = unit_statement_and_quote(stored)
    return statement.strip() or None


def _passage_for_the_page(state: Any, quote: str) -> str:
    """The passage the page shows beside an argument.

    #4424 — the state keeps a unit's quote cut (the writer stores 100
    characters), so the passage the page drew stopped mid-word and read as
    the end of the document's own sentence. The resolver carries it to the
    end of the sentence when the document carries the words; where the
    passage cannot be carried, it says it stops there — a passage that
    stops without saying so misreports the text.
    """
    text = quote.strip()
    if not text:
        return ""
    resolved = passage_to_sentence_end(state, text)
    if resolved is not None and resolved.text.strip():
        return resolved.text.strip()
    if passage_ends_a_sentence(text):
        return text
    return text + CUT_MARKER


def _read_extraction(state: Any) -> Dict[str, Any]:
    """What the analysis found in the text: the arguments, and the claims.

    The state holds the arguments as ``{arg_N: "statement [quote: "…"]"}``
    (``_write_fact_extraction_to_state``): the page shows the statement and,
    beside it, the passage the extractor quoted. The claims are the
    extractor's own (``extracts``): a claim, and the passage it was taken
    from.
    """
    arguments = _get(state, "identified_arguments", {})
    items: List[Dict[str, Any]] = []
    if isinstance(arguments, dict):
        for identifier, stored in arguments.items():
            if not isinstance(stored, str) or not stored.strip():
                continue
            statement, quote = unit_statement_and_quote(stored)
            item: Dict[str, Any] = {"argument": statement.strip()}
            passage = _passage_for_the_page(state, quote)
            if passage:
                item["passage"] = passage
            items.append(item)
    claims: List[Dict[str, Any]] = []
    for extract in _get(state, "extracts", []):
        if not isinstance(extract, dict) or extract.get("type") != "claim":
            continue
        content = _text(extract.get("content"))
        if content is None:
            continue
        claim: Dict[str, Any] = {"revendication": content}
        source = _text(extract.get("source_quote"))
        if source:
            claim["passage"] = source
        claims.append(claim)
    return {"arguments": items, "revendications": claims}


def _read_fallacies(state: Any) -> Dict[str, Any]:
    """The fallacies the descent found: family, passage, justification.

    The state holds them as the phase wrote them (``add_fallacy``): the
    family and the type of the fault, the passage it was seen in, the
    justification, the confidence, and the argument it was placed on (which
    the page shows by its words, when the state resolves it).
    """
    fallacies = _get(state, "identified_fallacies", {})
    items: List[Dict[str, Any]] = []
    if isinstance(fallacies, dict):
        for _identifier, record in fallacies.items():
            if not isinstance(record, dict):
                continue
            item: Dict[str, Any] = {}
            kind = _text(record.get("type"))
            if kind:
                item["type"] = kind
            family = _text(record.get("family"))
            if family:
                item["famille"] = family
            quote = _text(record.get("problematic_quote"))
            if quote:
                # #4423 — the passage is the document's own words: the
                # writer appends them in a notation, and the notation goes
                # off the page with the other marks.
                _statement, quoted = unit_statement_and_quote(quote)
                item["passage"] = (
                    _passage_for_the_page(state, quoted.strip())
                    if quoted.strip()
                    else quote
                )
            target = _unit_statement(state, record.get("target_argument_id"))
            if target:
                item["cible"] = target
            justification = record.get("justification")
            if isinstance(justification, str):
                text = justification_without_tags(justification).strip()
                if text:
                    item["justification"] = text
            confidence = _decimal(record.get("confidence"))
            if confidence is not None:
                item["confiance"] = confidence
            if item:
                items.append(item)
    return {"sophismes": items}


#: What a counter-argument aims at, in the page's words. The state holds the
#: component in the vocabulary of the machinery (``premise``, ``inference``,
#: ``conclusion`` — the canonical trio of #1649).
_TARGET_COMPONENT = {
    "premise": "une prémisse",
    "inference": "le raisonnement",
    "conclusion": "la conclusion",
}


def _read_counter_arguments(state: Any) -> Dict[str, Any]:
    """What answers each argument: the answer, its force, what it aims at.

    The state holds them as the phase wrote them (``add_counter_argument``):
    the argument that was answered (the producer's own echo of it), the
    counter-argument, the strength the evaluator gave it, and the component
    it attacks.
    """
    items: List[Dict[str, Any]] = []
    for record in _get(state, "counter_arguments", []):
        if not isinstance(record, dict):
            continue
        counter = _text(record.get("counter_content"))
        if counter is None:
            continue
        item: Dict[str, Any] = {"contre": counter}
        # #4423 — the argument the objection answers, in its own words: the
        # unit the state holds. The producer's echo is a cut of that text
        # (it stops at 200 characters) and it carries the writers' marks —
        # the page does not show it as if it were the argument.
        statement = _unit_statement(state, record.get("target_arg_id"))
        if statement:
            item["argument"] = statement
        else:
            echo = _text(record.get("original_argument"))
            if echo:
                said = _without_writer_marks(echo)
                if said and not passage_ends_a_sentence(said):
                    said += CUT_MARKER
                item["argument"] = said
        component = _text(record.get("attacked_component"))
        if component:
            item["vise"] = _TARGET_COMPONENT.get(component.lower(), component)
        force = _decimal(record.get("score"))
        if force is not None:
            item["force"] = force
        items.append(item)
    return {"contre_arguments": items}


def _quality_note(
    record: Dict[str, Any], overall: float, virtues: Dict[str, Any]
) -> str:
    """The mark with its scale: the sum over the virtues that were evaluated.

    The evaluator's ``note_finale`` is the SUM of the evaluated virtues (each
    of them between 0 and 1) and the state stores no average: the scale is
    the number of virtues that were evaluated, and the report's own
    formatter says it (« 3,70 sur 6 »). A penalised mark says so, with the
    mark it moved from.
    """
    penalty = record.get("fallacy_penalty")
    if isinstance(penalty, dict) and penalty.get("applied"):
        return penalised_sum_on_its_maximum(
            overall, penalty.get("original_score"), len(virtues)
        )
    return sum_on_its_maximum(overall, len(virtues))


def _read_quality(state: Any) -> Dict[str, Any]:
    """How solid each argument is: its mark, and the virtues behind it.

    The state holds them as the phase wrote them (``add_quality_score``): the
    per-virtue marks (each of them between 0 and 1, named in French by the
    report's own table), the sum of them, and the evaluator's reading.
    """
    scores = _get(state, "argument_quality_scores", {})
    items: List[Dict[str, Any]] = []
    if isinstance(scores, dict):
        for identifier, record in scores.items():
            if not isinstance(record, dict):
                continue
            raw = record.get("scores")
            virtues = raw if isinstance(raw, dict) else {}
            item: Dict[str, Any] = {}
            argument = _unit_statement(state, identifier)
            if argument:
                item["argument"] = argument
            overall = _decimal(record.get("overall"))
            if overall is not None:
                note = _quality_note(record, overall, virtues)
                if note:
                    item["note"] = note
            named = {
                VIRTUE_DISPLAY_FR.get(str(name), str(name)): _decimal(value)
                for name, value in virtues.items()
            }
            named = {name: value for name, value in named.items() if value is not None}
            if named:
                item["vertus"] = named
            assessment = _text(record.get("llm_assessment"))
            if assessment:
                item["appréciation"] = assessment
            if item:
                items.append(item)
    return {"scores": items}


def _read_semantic_lens(state: Any) -> Dict[str, Any]:
    """What the semantic lens did (#4420).

    The visit of row 409 asked the provider for eighteen embeddings and got
    eighteen refusals: the phase was logged a success and this tab said
    nothing at all. The lens's own writer keeps its outcome in the state —
    ``ran``, or ``skipped`` with its cause — and the tab says it, in one
    French sentence per cause (the closed list of ``core.skip_causes``; never
    the provider's message, which can carry an address or a key).

    A state written before the outcome was kept holds the lens's spans when
    it ran: they are read then, as the annexe reads them.
    """
    status = _get(state, "semantic_index_status", None)
    spans = _get(state, "semantic_priority_spans", []) or []
    count = len(spans) if isinstance(spans, (list, tuple)) else 0
    ran = None
    if isinstance(status, dict) and status:
        outcome = status.get("status")
        if outcome == "skipped":
            return {
                "etat": (
                    "La lentille sémantique n'a pas été utilisée : "
                    f"{skip_cause_sentence(status.get('cause'))}."
                )
            }
        if outcome == "ran":
            ran = True
    if ran or count > 0:
        return {
            "etat": (
                "La lentille sémantique a été appliquée au document "
                f"({count} passage(s) prioritaire(s))."
            )
        }
    return {}


def _dung_unit(state: Any, framework: Dict[str, Any], identifier: Any) -> Optional[str]:
    """The words of a node of the attack graph.

    The graph names its nodes by the state's unit ids (``arg_N``), and the
    frame carries their labels beside them (``argument_labels``). The page
    shows the words, never the id: a node whose words the state does not
    hold is left out.
    """
    if not isinstance(identifier, str) or not identifier.strip():
        return None
    stored = _stored_unit(state, identifier)
    if stored is None:
        labels = framework.get("argument_labels")
        if isinstance(labels, dict):
            value = labels.get(identifier)
            stored = value if isinstance(value, str) else None
    if stored is None:
        return None
    statement, _quote = unit_statement_and_quote(stored)
    return statement.strip() or None


def _dung_bilan(standing: int, rejected: int, undecided: int) -> str:
    """The graph's verdict, in the reader's words: counts, no solver's name.

    The graph settles against the arguments it labels ``out`` and leaves the
    ones it does not settle in the balance (#3153 — an argument the graph
    does not settle is not a rejection). The semantics' own name is not
    shown: the page speaks of the graph, not of the solver that read it.
    The sentence agrees in number with what it counts.
    """
    total = standing + rejected + undecided
    noun = "argument" if total == 1 else "arguments"
    verb = "reste debout" if standing == 1 else "restent debout"
    parts = [f"{standing} des {total} {noun} du graphe {verb}"]
    if rejected == 1:
        parts.append("1 est écarté par une attaque")
    elif rejected:
        parts.append(f"{rejected} sont écartés par une attaque")
    if undecided == 1:
        parts.append("1 reste en suspens : le graphe ne tranche pas le désaccord")
    elif undecided:
        parts.append(
            f"{undecided} restent en suspens : le graphe ne tranche pas le désaccord"
        )
    return " ; ".join(parts) + "."


def _read_dung(state: Any) -> Dict[str, Any]:
    """Who attacks whom, and who is left standing.

    The native Dung frames (``verification_*``) are read through the shared
    decoder (``native_dung``): the primary frame's attacks, and the grounded
    labelling that says which arguments the graph settles against. The
    sidecar formalisms (arbitration, SetAF, weighted, social) share the
    container but are a different formalism: they are not drawn here.
    """
    frameworks = _get(state, "dung_frameworks", {})
    primary = native_dung.select_primary_native(frameworks)
    if not isinstance(primary, dict):
        return {}
    attacks: List[Dict[str, Any]] = []
    for edge in primary.get("attacks") or []:
        if not (isinstance(edge, (list, tuple)) and len(edge) == 2):
            continue
        source = _dung_unit(state, primary, edge[0])
        target = _dung_unit(state, primary, edge[1])
        if source is None or target is None:
            continue
        attacks.append({"attaque": source, "cible": target})
    labelling = native_dung.grounded_labelling(primary) or {}
    standing = [arg for arg, position in labelling.items() if position == "in"]
    rejected = [arg for arg, position in labelling.items() if position == "out"]
    undecided = [arg for arg, position in labelling.items() if position == "undec"]
    found: Dict[str, Any] = {}
    if attacks:
        found["attaques"] = attacks
    if labelling:
        found["bilan"] = _dung_bilan(len(standing), len(rejected), len(undecided))
    texts = [
        text
        for text in (_dung_unit(state, primary, arg) for arg in standing)
        if text is not None
    ]
    if texts:
        # The sentence above counts the standing arguments; this field names
        # them (#4349): the reader sees which ones, by their words.
        found["debout"] = texts
    texts = [
        text
        for text in (_dung_unit(state, primary, arg) for arg in rejected)
        if text is not None
    ]
    if texts:
        found["écartés"] = texts
    texts = [
        text
        for text in (_dung_unit(state, primary, arg) for arg in undecided)
        if text is not None
    ]
    if texts:
        found["en_suspens"] = texts
    return found


#: The debate's two voices, in the page's words. The engine names them
#: ``Agent A`` / ``Agent B``; the page names the role each one plays.
_DEBATE_OUTCOMES = {
    "agent a": "celui qui défend le point",
    "agent b": "celui qui le conteste",
    "draw": "match nul",
}


def _debate_outcome(state: Any, winner: Any) -> Optional[str]:
    """How the debate ended, in the page's words.

    The engine's own word for it is ``Agent A`` / ``Agent B`` / ``draw`` — or,
    on some runs, the identifier of the argument that won. The page says the
    role, or the argument's own words.
    """
    if not isinstance(winner, str) or not winner.strip():
        return None
    text = winner.strip()
    known = _DEBATE_OUTCOMES.get(text.lower())
    if known:
        return known
    return _unit_statement(state, text)


#: The labels the debate's own prompt gives what it offers (#4423): the
#: arguments ``A1``..``A6`` over the SELECTION, the fallacies ``F1``..``F5``
#: and the counter-arguments ``CA1``..``CA5`` over the phase's order. The
#: page shows the unit's words, never the label the prompt gave it.
_DEBATE_CODE_RE = re.compile(r"\b(CA|F|A)(\d{1,2})\b")

#: What the page calls the kind of thing a label names.
_DEBATE_CODE_KINDS = {"A": "arg", "F": "fallacy", "CA": "ca"}


def _debate_label(state: Any, prefix: str, number: int) -> Optional[str]:
    """The unit the debate's prompt labelled — or nothing.

    The arguments are numbered over the selection the debate was given (the
    state records which units it submitted); the fallacies and the
    counter-arguments over the order the phase produced them, which is the
    order the state holds them in.
    """
    if prefix == "A":
        coverage = _get(state, "analysis_coverage", {})
        entry = coverage.get("debate") if isinstance(coverage, dict) else None
        ids = entry.get("unit_ids") if isinstance(entry, dict) else None
        if isinstance(ids, list) and 0 < number <= len(ids):
            identifier = ids[number - 1]
            return identifier if isinstance(identifier, str) else None
        return None
    if prefix == "F":
        fallacies = _get(state, "identified_fallacies", {})
        if isinstance(fallacies, dict):
            keys = list(fallacies.keys())
            if 0 < number <= len(keys):
                return str(keys[number - 1])
        return None
    if prefix == "CA":
        records = _get(state, "counter_arguments", [])
        if isinstance(records, list) and 0 < number <= len(records):
            record = records[number - 1]
            if isinstance(record, dict):
                identifier = record.get("id")
                return identifier if isinstance(identifier, str) else None
    return None


def _debate_codes(state: Any, text: str) -> str:
    """The text with the prompt's labels replaced by the units' words.

    A label the state cannot resolve becomes a named absence: the page
    says what it does not hold, never the machinery's name.
    """
    said = str(text or "")
    if not said:
        return said

    def _phrase(match: "re.Match[str]") -> str:
        prefix, number = match.group(1), int(match.group(2))
        identifier = _debate_label(state, prefix, number)
        if identifier is None:
            return _UNNAMED_UNITS.get(
                _DEBATE_CODE_KINDS.get(prefix, ""), "un élément de l'analyse"
            )
        return _unit_phrase(state, identifier)

    return _DEBATE_CODE_RE.sub(_phrase, said)


def _read_debate(state: Any) -> Dict[str, Any]:
    """The debate: what each voice said, and how it ended.

    The transcript's topic is never carried: it is the first hundred
    characters of the text the run was given, and the text the run was given
    does not come back (the same rule the debate page reads, #4339).
    """
    items: List[Dict[str, Any]] = []
    for transcript in _get(state, "debate_transcripts", []):
        if not isinstance(transcript, dict):
            continue
        exchanges: List[Dict[str, Any]] = []
        for exchange in transcript.get("exchanges") or []:
            if not isinstance(exchange, dict):
                continue
            said = {
                "point": _text(exchange.get("point")),
                "réplique": _text(exchange.get("rebuttal")),
            }
            # #4423 — the model answered the labels of the prompt; the page
            # shows what those things say.
            said = {
                key: _debate_codes(state, value) if value else value
                for key, value in said.items()
            }
            said = {key: value for key, value in said.items() if value}
            if said:
                exchanges.append(said)
        item: Dict[str, Any] = {}
        if exchanges:
            item["échanges"] = exchanges
        outcome = _debate_outcome(state, transcript.get("winner"))
        if outcome:
            item["issue"] = outcome
        if item:
            items.append(item)
    return {"débats": items}


def _support_band(decision: Dict[str, Any], winner: Any) -> Optional[str]:
    """How wide the winner's support was — the report's own band.

    The support is the count of the deciding methods that elected the
    winner, over the number of methods that decided; the two consensus
    protocols are named apart (they are not scrutins). The band is the
    report's own wording, so the page and the report say the same thing.
    """
    support_by_option = decision.get("support_by_option")
    if not isinstance(support_by_option, dict) or not isinstance(winner, str):
        return None
    support = support_by_option.get(winner)
    if not isinstance(support, int) or isinstance(support, bool):
        return None
    methods_by_option = decision.get("methods_by_option")
    methods = (
        methods_by_option.get(winner) if isinstance(methods_by_option, dict) else None
    )
    protocols = decision.get("consensus_protocols")
    decided = decision.get("n_methods_decided")
    return qualitative_support_band(
        support,
        decided if isinstance(decided, int) and not isinstance(decided, bool) else None,
        decision.get("winner_basis"),
        supporting_methods=methods if isinstance(methods, list) else None,
        n_consensus_protocols=len(protocols) if isinstance(protocols, dict) else 0,
    )


def _other_winners(state: Any, decision: Dict[str, Any]) -> List[str]:
    """The other winners of a vote that diverged, by their own words."""
    winners = decision.get("winners")
    if not isinstance(winners, list):
        return []
    winner = decision.get("winner")
    found: List[str] = []
    for name in winners:
        if not isinstance(name, str) or name == winner:
            continue
        statement = _unit_statement(state, name)
        if statement:
            found.append(statement)
    return found


def _read_vote(state: Any) -> Dict[str, Any]:
    """The vote: who won, on what support, and where it diverged.

    The state holds the decision as the phase wrote it (``add_governance_decision``):
    the winner (a unit the page shows by its words, when the verdict is a
    vote), where it came from, the methods that decided, and the support
    they gave it.
    """
    items: List[Dict[str, Any]] = []
    for decision in _get(state, "governance_decisions", []):
        if not isinstance(decision, dict):
            continue
        item: Dict[str, Any] = {}
        _warning, origin, _note, kind = governance_origin(
            decision.get("winner_provenance"), decision.get("method_provenance")
        )
        winner = decision.get("winner")
        if kind == "vote" and isinstance(winner, str):
            statement = _unit_statement(state, winner)
            if statement:
                item["vainqueur"] = statement
        if origin:
            item["origine"] = origin
        support = _support_band(decision, winner)
        if support:
            item["soutien"] = support
        others = _other_winners(state, decision)
        if others:
            item["autres_gagnants"] = others
        if item:
            items.append(item)
    return {"décisions": items}


def _read_acts(state: Any) -> Dict[str, Any]:
    """The three acts, as the run wrote them."""
    found: Dict[str, Any] = {}
    for key, name in (
        ("acte_i", "act1_framing"),
        ("acte_ii", "act2_narrative"),
        ("acte_iii", "act3_conclusion"),
    ):
        text = _text(_get(state, name, ""))
        if text:
            found[key] = text
    return found


#: How the network of beliefs names an argument of the text: the unit's
#: identifier, a colon, then its own copy of the words (``arg_12:…``). The
#: page shows the statement the state holds for the unit, never that copy.
_BELIEF_UNIT_RE = re.compile(r"^(arg_\d+):")

#: The cause the network writes when **our** fallacy search sets an argument
#: aside (``invoke_callables``, the belief phase): the family the detector
#: retained, and the unit it retained it on.
_SET_ASIDE_CAUSE_RE = re.compile(r"^set False by fallacy (.+) on unit (\S+)$")


def _unit_of_belief(name: Any) -> Optional[str]:
    """The unit a belief of the network names, when it names an argument."""
    if not isinstance(name, str):
        return None
    match = _BELIEF_UNIT_RE.match(name)
    return match.group(1) if match else None


def _fallacies_placed_on(state: Any, unit: str) -> List[Dict[str, Any]]:
    """The fallacies the descent placed on one argument — the unit it names."""
    placed: List[Dict[str, Any]] = []
    fallacies = _get(state, "identified_fallacies", {})
    if isinstance(fallacies, dict):
        for record in fallacies.values():
            if isinstance(record, dict) and record.get("target_argument_id") == unit:
                placed.append(record)
    return placed


def _answers_to(state: Any, unit: str) -> List[str]:
    """The counter-arguments that answer one argument: our reason in words."""
    answers: List[str] = []
    for record in _get(state, "counter_arguments", []):
        if not isinstance(record, dict) or record.get("target_arg_id") != unit:
            continue
        counter = _text(record.get("counter_content"))
        if counter and counter not in answers:
            answers.append(counter)
    return answers


def _set_aside_bilan(count: int, fallen: int) -> str:
    """The count, and the truth about what falls — in the reader's words.

    What sets an argument aside is our own fallacy search, never the text:
    the sentence says who did it. And what falls with it is a fact about
    what the run **recorded**: on every state recorded on the seat (31/12 —
    183 files, 121 of them carrying beliefs), 135 arguments were set aside,
    and every belief that fell with them (131 names) was the network's own
    bookkeeping — no argument of the text ever falls with a withdrawn
    argument. The sentence says that plainly (« the run recorded no other
    argument that falls with it ») instead of drawing an empty cascade.
    """
    noun = "argument" if count == 1 else "arguments"
    pronoun = "lui" if count == 1 else "eux"
    verb = "a" if count == 1 else "ont"
    parts = [f"{count} {noun} {verb} été mis de côté par la recherche de sophismes"]
    if not fallen:
        parts.append(
            f"L'analyse n'a enregistré aucun autre argument qui tombe avec {pronoun}"
        )
    elif fallen == 1:
        parts.append(f"avec {pronoun} tombe 1 autre argument")
    else:
        parts.append(f"avec {pronoun} tombent {fallen} autres arguments")
    return ". ".join(parts) + "."


def _read_set_aside(state: Any) -> Dict[str, Any]:
    """Which argument is set aside, why, and what falls with it.

    Read by hand on three recorded states before this reader was written
    (#4349, queue row 411). The network's withdrawals (``jtms_retraction_chain``)
    all have one author: **our** fallacy search. It sets an argument of the
    text to false as soon as a fallacy is placed on it, and writes the cause
    (« set False by fallacy <family> on unit <unit> »); what falls with the
    argument is the network's own bookkeeping, and no other argument. So the
    reader says:

    - which argument — by its words, never by the network's copy of them;
    - why — the family the detector retained, the justification it wrote,
      and the counter-arguments that answer the argument: our words, shown
      as ours (the sentence says the search did it);
    - what falls with it — the arguments of the text the cascade names, and
      the count when it names none.

    Only that cause is read. A withdrawal with another cause is not an
    argument our fallacy search set aside, and this reader does not know
    what it is: it is not shown as one. The network's own beliefs — the
    fallacy labels, the defeats, the rebuttals, the contradiction marker —
    are the machinery's bookkeeping: none of them is an argument, none is
    shown.

    « What rests on what » is read beside it (``jtms_counterfactual_withdrawals``,
    #3547): the argument that was withdrawn on a copy of the network, the
    arguments that lost their only justification with it, and whether the
    rest still stands. These are the supports the run read **in the text** —
    not taken by rank — and they are not joined to the arguments set aside
    (on every state recorded on the seat, 56 supports and 0 of them has a
    set-aside argument as its premise): the page draws them as a second
    field, not as their cascade.
    """
    items: List[Dict[str, Any]] = []
    fallen_total = 0
    for entry in _get(state, "jtms_retraction_chain", []):
        if not isinstance(entry, dict):
            continue
        causes = entry.get("causes")
        causes = causes if isinstance(causes, dict) else {}
        for name in entry.get("retracted") or []:
            if not isinstance(name, str):
                continue
            cause = causes.get(name)
            match = _SET_ASIDE_CAUSE_RE.match(cause) if isinstance(cause, str) else None
            unit = _unit_of_belief(name) if match else None
            if match and match.group(2) != unit:
                # The cause names the unit it acted on: when it is not the
                # one the belief names, this reader does not know what was
                # set aside — it is not shown as an argument.
                unit = None
            words = _unit_statement(state, unit) if unit else None
            if unit is None or words is None:
                continue
            item: Dict[str, Any] = {"argument": words}
            placed = _fallacies_placed_on(state, unit)
            record = placed[0] if placed else {}
            kind = _text(record.get("type")) or (match.group(1) if match else None)
            if kind:
                item["type"] = kind
            family = _text(record.get("family"))
            if family:
                item["famille"] = family
            justification = record.get("justification")
            if isinstance(justification, str):
                text = justification_without_tags(justification).strip()
                if text:
                    item["justification"] = text
            answers = _answers_to(state, unit)
            if answers:
                item["contre"] = answers
            fallen: List[str] = []
            for fallen_name in entry.get("cascaded") or []:
                fallen_unit = _unit_of_belief(fallen_name)
                fallen_words = (
                    _unit_statement(state, fallen_unit) if fallen_unit else None
                )
                if fallen_words and fallen_words not in fallen:
                    fallen.append(fallen_words)
            if fallen:
                item["tombe_avec"] = fallen
                fallen_total += len(fallen)
            items.append(item)
    found: Dict[str, Any] = {}
    if items:
        found["bilan"] = _set_aside_bilan(len(items), fallen_total)
        found["retraits"] = items
    return found


#: What the page calls the rest of the arguments when one is withdrawn.
_REST_STANDS = {True: "tient", False: "ne tient pas"}


def _read_supports(state: Any) -> Dict[str, Any]:
    """What rests on what: withdraw one argument, what loses its only support.

    The state holds them as the pass wrote them (``state_writers``): the
    premise by its unit, the beliefs that fell with it on the copy of the
    network (each by its unit), and whether any other argument still stands.
    A record whose premise or falls are not arguments of the text is not
    shown: the page never shows the network's bookkeeping.
    """
    items: List[Dict[str, Any]] = []
    for record in _get(state, "jtms_counterfactual_withdrawals", []):
        if not isinstance(record, dict):
            continue
        premise = _unit_statement(state, record.get("premise_unit_id"))
        if premise is None:
            continue
        loses: List[str] = []
        for fallen in record.get("falls") or []:
            if not isinstance(fallen, dict):
                continue
            words = _unit_statement(state, fallen.get("unit_id"))
            if words and words not in loses:
                loses.append(words)
        if not loses:
            continue
        item: Dict[str, Any] = {"argument": premise, "perd_appui": loses}
        measured = record.get("rest_stands")
        rest = _REST_STANDS.get(measured) if isinstance(measured, bool) else None
        if rest:
            item["le_reste"] = rest
        items.append(item)
    return {"appuis": items}


def _read_set_aside_with_supports(state: Any) -> Dict[str, Any]:
    """The section's two readings, each with its own cause of absence: the
    arguments set aside (and what falls with them), then what rests on what."""
    found = dict(_read_set_aside(state))
    found.update(_read_supports(state))
    return found


#: The engine's own names for the sets it forms (#4370): the one that accepts
#: every argument, and the one that leaves out the arguments the fallacy
#: search flagged.
_WHOLE_SET = "h_full_trust"
_FLAGGED_LEFT_OUT = "h_fallacy_excluded"

#: The sets the engine forms by rank and by mark — all but the last, the best
#: marked, the first alone. What they conclude rests on the place of an
#: argument in the text, not on what it says: the page says so instead of
#: drawing them.
_RANK_SETS = (
    "Les ensembles formés par rang et par note — tous sauf le dernier, les "
    "mieux notés, le premier seul — ne sont pas montrés : ce qu'ils en "
    "concluent s'appuie sur la place des arguments dans le texte, non sur ce "
    "qu'ils disent."
)


def _ensemble_of(
    records: List[Dict[str, Any]], hypothesis_id: str
) -> Optional[Dict[str, Any]]:
    """The set the engine named, among the ones the run recorded."""
    for record in records:
        if str(record.get("hypothesis_id", "")) == hypothesis_id:
            return record
    return None


def _atms_record(state: Any) -> Dict[str, Any]:
    """The ATMS phase's own coverage record, as the step wrote it."""
    coverage = _get(state, "analysis_coverage", {})
    if not isinstance(coverage, dict):
        return {}
    entry = coverage.get("atms")
    return entry if isinstance(entry, dict) else {}


def _others(number: int) -> str:
    """What is left of a set, in the page's words."""
    return "l'autre" if number == 1 else f"les {number} autres"


def _retained(number: int) -> str:
    """The arguments the step took, in the page's words."""
    if number == 1:
        return "l'argument retenu"
    return f"les {number} arguments retenus"


def _ensembles_constat(count: int, size: int, held: int, failed: int) -> str:
    """What the run recorded of « accepting these arguments together », and
    whose label a set that contradicts itself names — in the reader's words.

    A set that contradicts itself does so for one recorded reason (129 of
    the 129 recorded): it accepts an argument **our own** search flagged. The
    sentence says so when a set does — a count alone would let the text take
    the blame for our label.
    """
    noun = "ensemble" if count == 1 else "ensembles"
    sentence = f"L'analyse a essayé {count} {noun} d'arguments acceptés ensemble"
    if size:
        arguments = "argument" if size == 1 else "arguments"
        sentence += f", bâti{'s' if count > 1 else ''} sur {size} {arguments}"
    if count == 1:
        if held:
            sentence += " : il tient"
        elif failed:
            sentence += " : il se contredit"
    elif held and not failed:
        sentence += f" : les {count} tiennent"
    elif failed and not held:
        verb = "se contredit" if count == 1 else "se contredisent"
        sentence += f" : les {count} {verb}"
    else:
        parts = []
        if held == 1:
            parts.append("1 tient")
        elif held:
            parts.append(f"{held} tiennent")
        if failed == 1:
            parts.append("1 se contredit")
        elif failed:
            parts.append(f"{failed} se contredisent")
        if parts:
            sentence += " : " + ", ".join(parts)
    sentence += "."
    if failed:
        sentence += (
            " Un ensemble ne se contredit ici que parce qu'il accepte un "
            "argument que notre recherche de sophismes a signalé."
        )
    return sentence


def _ensembles_flagged_sentence(state: Any, records: List[Dict[str, Any]]) -> str:
    """What the run recorded of the set that leaves out the arguments the
    fallacy search flagged — #4370.

    The step records on the state which of the arguments it took its own
    search flagged (``flagged_unit_ids``), and forms the set without them
    when one of them is among the arguments it took and one is left. The
    reader reads that record and the set the step wrote; it does not
    re-derive the rule from the state's records (the first six detections,
    in the step's own order): a reader that re-derived it would answer a
    question the run was never asked.

    Five cases, all said: the set was formed (how many of the arguments
    taken were flagged, how many are left, whether they hold, and whether
    the whole set holds), none of the arguments taken was flagged, all of
    them were, the search flagged one and no set was formed (their names
    coincide), or the run recorded none of it — a run made before the step
    said it. An absence is named, never filled.
    """
    record = _atms_record(state)
    taken = record.get("unit_ids")
    size = len(taken) if isinstance(taken, list) else None
    flagged = record.get("flagged_unit_ids")
    count = len(flagged) if isinstance(flagged, list) else None
    excluded = _ensemble_of(records, _FLAGGED_LEFT_OUT)
    whole = _ensemble_of(records, _WHOLE_SET)

    if size is None and whole is not None:
        assumptions = whole.get("assumptions")
        if isinstance(assumptions, list):
            size = len(assumptions)
    remaining: Optional[int] = None
    holds: Optional[bool] = None
    if excluded is not None:
        assumptions = excluded.get("assumptions")
        remaining = len(assumptions) if isinstance(assumptions, list) else None
        measured = excluded.get("coherent")
        holds = measured if isinstance(measured, bool) else None

    if size == 1:
        none = "L'argument retenu n'est signalé par notre recherche de sophismes"
        every = "Notre recherche de sophismes signale l'argument retenu"
        some = ""
    elif size is not None:
        none = (
            f"Aucun des {size} arguments retenus n'est signalé par notre "
            "recherche de sophismes"
        )
        every = f"Notre recherche de sophismes signale les {size} arguments retenus"
        some = (
            f"Notre recherche de sophismes signale {count} des {size} arguments "
            "retenus"
        )
    else:
        none = "Aucun argument retenu n'est signalé par notre recherche de sophismes"
        every = f"Notre recherche de sophismes signale {_retained(count or 0)}"
        some = every

    if excluded is None:
        if count is None:
            return (
                "Cette analyse n'a pas dit quels arguments retenus notre "
                "recherche de sophismes a signalés."
            )
        if count == 0:
            return none + " : il n'y a rien à laisser de côté."
        if size is not None and count >= size:
            return every + " : il ne reste aucun ensemble à accepter ensemble."
        them = "le" if count == 1 else "les"
        return (
            some
            + f", mais l'analyse n'a pas formé d'ensemble qui {them} laisse de côté."
        )

    if count == 0:
        sentence = none
    else:
        head = some if some else every
        if remaining is None:
            # What the set holds was not recorded as a list: nothing more is said.
            sentence = head + "."
        elif not remaining:
            sentence = head + " : il ne reste aucun ensemble à accepter ensemble."
        else:
            if holds is True:
                verb = (
                    "ne se contredit pas"
                    if remaining == 1
                    else "ne se contredisent pas"
                )
            elif holds is False:
                verb = "se contredit" if remaining == 1 else "se contredisent"
            else:
                verb = "reste" if remaining == 1 else "restent"
            if count is not None:
                pronoun = "lui" if count == 1 else "eux"
                sentence = f"{head} ; sans {pronoun}, {_others(remaining)} {verb}."
            else:
                sentence = (
                    "Sans les arguments que notre recherche de sophismes a signalés, "
                    f"{_others(remaining)} {verb}."
                )
    if whole is not None:
        whole_holds = whole.get("coherent")
        if whole_holds is False:
            sentence += " L'ensemble entier, lui, se contredit."
        elif whole_holds is True:
            sentence += " L'ensemble entier ne se contredit pas non plus."
    sentence += (
        " Ce que ces ensembles disent du texte vient de là : ici, un ensemble "
        "ne se contredit que s'il garde un argument signalé."
    )
    return sentence


def _ensembles_members(
    state: Any, records: List[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """The arguments of the set that holds, by their own words.

    #4370 — the set that leaves out the arguments the fallacy search flagged
    is formed only when one of them is among the arguments the step took;
    what is left then holds. The page shows what holds, by the words of the
    arguments — never their identifiers.
    """
    record = _atms_record(state)
    taken = record.get("unit_ids")
    flagged = record.get("flagged_unit_ids")
    if not isinstance(taken, list) or not isinstance(flagged, list):
        return []
    if _ensemble_of(records, _FLAGGED_LEFT_OUT) is None:
        # No set was formed: the page shows no members, and says so.
        return []
    excluded_ids = {str(one) for one in flagged}
    items: List[Dict[str, Any]] = []
    for unit_id in taken:
        if str(unit_id) in excluded_ids:
            continue
        words = _unit_statement(state, unit_id)
        if words:
            items.append({"argument": words})
    return items


def _read_ensembles(state: Any) -> Dict[str, Any]:
    """What the run recorded of the sets of arguments accepted together.

    **One set is reported, the others are not drawn.** The reader counts —
    how many sets, on how many arguments, how many hold — and says what the
    set that leaves out the flagged arguments holds (and whether the whole
    set holds too). The sets formed by rank and by mark are not drawn: what
    they conclude rests on the place of an argument in the text, not on what
    it says, and the page says so.

    The members of the set that holds are sent by their own words — the
    page shows the arguments, never their identifiers.
    """
    records = [
        record
        for record in _get(state, "atms_contexts", [])
        if isinstance(record, dict)
    ]
    if not records:
        return {}
    sizes = [
        len(record.get("assumptions") or [])
        for record in records
        if isinstance(record.get("assumptions"), list)
    ]
    held = sum(1 for record in records if record.get("coherent") is True)
    failed = sum(1 for record in records if record.get("coherent") is False)
    found: Dict[str, Any] = {
        "constat": " ".join(
            [
                _ensembles_constat(len(records), max(sizes, default=0), held, failed),
                _ensembles_flagged_sentence(state, records),
                _RANK_SETS,
            ]
        )
    }
    members = _ensembles_members(state, records)
    if members:
        found["ensemble"] = members
    return found


#: The sections of the tab, in the order it draws them, with the fields each
#: one may send: the closed list (#4347).
SECTION_SPECS: Tuple[SectionSpec, ...] = (
    SectionSpec(
        key="extraction",
        title="Extraction",
        capabilities=("fact_extraction",),
        fields=(
            FieldSpec("arguments", "Arguments repérés", "items"),
            FieldSpec("revendications", "Revendications vérifiables", "items"),
        ),
        read=_read_extraction,
    ),
    SectionSpec(
        key="sophismes",
        title="Sophismes",
        capabilities=("hierarchical_fallacy_detection",),
        fields=(FieldSpec("sophismes", "Sophismes repérés", "items"),),
        read=_read_fallacies,
    ),
    SectionSpec(
        key="contre_arguments",
        title="Contre-arguments",
        capabilities=("counter_argument_generation",),
        fields=(FieldSpec("contre_arguments", "Contre-arguments", "items"),),
        read=_read_counter_arguments,
    ),
    SectionSpec(
        key="qualite",
        title="Qualité",
        capabilities=("argument_quality",),
        fields=(FieldSpec("scores", "Scores de qualité", "items"),),
        read=_read_quality,
    ),
    SectionSpec(
        key="dung",
        # #4363 — the title is the reader's word for the section: the page
        # never explains "Dung", and the same title names the phase when it
        # fails ("la phase « … » n'a pas abouti").
        title="Attaques entre arguments",
        capabilities=("dung_extensions",),
        fields=(
            FieldSpec("attaques", "Qui attaque qui", "items"),
            FieldSpec("bilan", "Qui reste debout", "text"),
            FieldSpec("debout", "Les arguments qui restent debout", "items"),
            FieldSpec("écartés", "Arguments écartés", "items"),
            FieldSpec("en_suspens", "Arguments en suspens", "items"),
        ),
        read=_read_dung,
    ),
    # #4349 (queue row 411) — the two solvers of beliefs have their reader's
    # questions now. « Which argument is set aside, why, and what falls with
    # it »: the answer is read from the network, and it says that the author
    # of a withdrawal is our own fallacy search. « Under which set of
    # accepted arguments does the reasoning hold »: the sets the run
    # recorded say nothing of the text, so the section reports them in one
    # sentence and shows none of them — an artefact is reported, not shown.
    SectionSpec(
        key="retraits",
        title="Arguments mis de côté",
        capabilities=("belief_maintenance",),
        fields=(
            FieldSpec("bilan", "Le compte, et ce qui tombe", "text"),
            FieldSpec("retraits", "Arguments mis de côté", "items"),
            FieldSpec("appuis", "Ce qui repose sur quoi", "items"),
        ),
        read=_read_set_aside_with_supports,
    ),
    SectionSpec(
        key="ensembles",
        title="Arguments acceptés ensemble",
        capabilities=("atms_reasoning",),
        fields=(
            FieldSpec("constat", "Ce que l'analyse a enregistré", "text"),
            FieldSpec(
                "ensemble",
                "Les arguments qui restent quand on écarte ceux que notre recherche signale",
                "items",
            ),
        ),
        read=_read_ensembles,
    ),
    SectionSpec(
        key="debat",
        title="Débat",
        capabilities=("adversarial_debate",),
        fields=(FieldSpec("débats", "Débats", "items"),),
        read=_read_debate,
    ),
    SectionSpec(
        key="vote",
        title="Vote",
        capabilities=("governance_simulation",),
        fields=(FieldSpec("décisions", "Décisions", "items"),),
        read=_read_vote,
    ),
    SectionSpec(
        key="actes",
        title="Les trois actes",
        capabilities=("act1_framing", "act2_narrative", "act3_conclusion"),
        fields=(
            FieldSpec("acte_i", "Acte I — cadrage", "text"),
            FieldSpec("acte_ii", "Acte II — récit", "text"),
            FieldSpec("acte_iii", "Acte III — conclusion", "text"),
        ),
        read=_read_acts,
    ),
    # #4420 — the semantic lens is named on the tab, like the other lenses:
    # the visit of row 409 had it refuse every embedding and the tab said
    # nothing, so a reader of the tab believed every lens had been pointed at
    # the text. Its own writer keeps the outcome; this section says it.
    SectionSpec(
        key="lentille_semantique",
        title="La lentille sémantique",
        capabilities=("semantic_indexing",),
        fields=(FieldSpec("etat", "État de la lentille", "text"),),
        read=_read_semantic_lens,
    ),
    # #4347 — the course of the run is NOT a section: it is the names of the
    # engine's phases, which are identifiers of the machinery. What the reader
    # needs of it is already said, section by section: which phase did not run,
    # which failed. A section without a reader's question behind it goes.
    # #4350 — the other solvers wait: formal logic, ASPIC+, the rankings,
    # the bipolar reading and the belief revisions are no longer drawn. What
    # they carried reached the reader in empty parts and in internal names;
    # the report's own acts carry the same readings. The two solvers of
    # beliefs left that waiting class on 31/12 (#4349, queue row 411): see
    # the two sections that follow « Attaques entre arguments ».
)


def _phase_index(phases: Sequence[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    """The phases of the run, by capability."""
    index: Dict[str, List[Dict[str, Any]]] = {}
    for phase in phases:
        capability = phase.get("capability")
        if isinstance(capability, str):
            index.setdefault(capability, []).append(phase)
    return index


def _status_of_section(
    spec: SectionSpec, index: Dict[str, List[Dict[str, Any]]], has_data: bool
) -> Tuple[SpectacularSectionStatus, Optional[str]]:
    """What the section says about an absence: the cause, named.

    - ``failed`` — the phase ran and failed; the cause names the phase and
      the typed sense of the failure (``timeout`` or ``exception``), never a
      passage of the text;
    - ``phase_not_run`` — no phase of the run carries that capability, or the
      one that does was skipped;
    - ``empty`` — the phase ran and found nothing;
    - ``written`` — the phase ran and wrote something.
    """
    if not index:
        # The run reports no phase: nothing is said about the phases, so the
        # section says what it holds, and nothing more.
        return ("written" if has_data else "empty"), None
    matching = [
        phase for capability in spec.capabilities for phase in index.get(capability, [])
    ]
    if not matching:
        return "phase_not_run", None
    failed = [phase for phase in matching if phase.get("status") == "failed"]
    if failed:
        phase = failed[0]
        sense = phase.get("error_kind")
        suffix = {
            "timeout": " (délai dépassé)",
            "exception": " (exception)",
        }.get(sense if isinstance(sense, str) else "", "")
        # The phase is named by what it feeds, not by its name in the engine:
        # the page shows French words, never a name of the machinery.
        return "failed", f"la phase « {spec.title} » n'a pas abouti{suffix}"
    ran = [phase for phase in matching if phase.get("status") == "completed"]
    if not ran:
        # Every phase that could fill it was skipped: it did not run.
        return "phase_not_run", None
    return ("written" if has_data else "empty"), None


def spectacular_sections(
    state: Any, phases: Sequence[Dict[str, Any]]
) -> List[SpectacularSection]:
    """The sections of the tab, read from the state the run built.

    ``phases`` are the run's own phases (name, status, capability, typed
    failure sense). A section whose reader fails says so, by type: the reader
    is a projection of the state, and a drift in the state's shape must be
    named, not swallowed.
    """
    index = _phase_index(phases)
    sections: List[SpectacularSection] = []
    for spec in SECTION_SPECS:
        try:
            found = spec.read(state)
        except Exception as exc:  # noqa: BLE001 — the cause is named, not raised
            sections.append(
                SpectacularSection(
                    key=spec.key,
                    title=spec.title,
                    status="failed",
                    cause=f"la lecture de cette section a échoué ({type(exc).__name__})",
                )
            )
            continue
        values = found if isinstance(found, dict) else {}
        fields: List[SpectacularField] = []
        has_data = False
        for field in spec.fields:
            value = values.get(field.key)
            if isinstance(value, list):
                # The parts of an item are named the way the page names them.
                value = [_labelled(item) for item in value]
            # A text may quote the machinery's own name of a thing (#4350):
            # the page shows what the thing says, never its identifier.
            value = _without_unit_ids(value, state)
            if value is None or (isinstance(value, (list, dict)) and not value):
                continue
            has_data = True
            fields.append(
                SpectacularField(
                    key=field.key,
                    label=field.label,
                    kind=field.kind,
                    value=value,
                )
            )
        status, cause = _status_of_section(spec, index, has_data)
        sections.append(
            SpectacularSection(
                key=spec.key,
                title=spec.title,
                status=status,
                cause=cause,
                fields=fields,
            )
        )
    return sections
