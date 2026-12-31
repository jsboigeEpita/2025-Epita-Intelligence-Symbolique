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
debate, the vote, the three acts. The other solvers (formal logic, JTMS,
ATMS, ASPIC+, rankings, bipolar, belief revision) wait: a section without a
reader's question behind it is not drawn.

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

from argumentation_analysis.core.detection_placement import justification_without_tags
from argumentation_analysis.reporting.restitution import native_dung
from argumentation_analysis.reporting.restitution.cited_units import (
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
    "note": "Note",
    "origine": "Origine",
    "passage": "Passage",
    "point": "Point",
    "réplique": "Réplique",
    "revendication": "Revendication",
    "soutenus": "Soutenus",
    "soutien": "Soutien",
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


def _without_unit_ids(value: Any, state: Any) -> Any:
    """Every text the page receives, without the names of the machinery.

    One seam for the whole answer: the rule is the reader's, so it is
    applied where the answer leaves, not in each reader (#4350).
    """
    if isinstance(value, str):
        return _UNIT_ID_RE.sub(lambda match: _unit_phrase(state, match.group(0)), value)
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
            if quote.strip():
                item["passage"] = quote.strip()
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
                item["passage"] = quote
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
        original = _text(record.get("original_argument"))
        if original:
            item["argument"] = original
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
    # #4347 — the course of the run is NOT a section: it is the names of the
    # engine's phases, which are identifiers of the machinery. What the reader
    # needs of it is already said, section by section: which phase did not run,
    # which failed. A section without a reader's question behind it goes.
    # #4350 — the other solvers wait: formal logic, JTMS, ATMS, ASPIC+, the
    # rankings, the bipolar reading and the belief revisions are no longer
    # drawn. What they carried reached the reader in empty parts and in
    # internal names; the report's own acts carry the same readings.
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
