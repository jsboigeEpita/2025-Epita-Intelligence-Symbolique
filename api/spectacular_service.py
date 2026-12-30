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
  by its words: an argument is shown as its text, never as ``arg_3``. An
  identifier that has no text behind it is replaced by a position (« argument
  2 »), which is a place in a list, not a name in the machinery.
- **An absence is named, never filled.** A section the run left empty says
  which of the three causes applies: the phase did not run, it failed (with
  its cause), or it ran and found nothing. A zero never stands for an absence.

The text the run was given does not come back: the state holds it, the reader
does not read it.
"""

from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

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


# ──── The readers ────
#

#: What the page calls the parts of an item, in French. The keys a reader
#: writes are the vocabulary of the machinery; the page shows these.
_ITEM_LABELS = {
    "arguments": "Arguments",
    "argument": "Argument",
    "assises": "Assises",
    "attaques": "Attaques",
    "base": "Base",
    "croyance": "Croyance",
    "confiance": "Confiance",
    "conclusion": "Conclusion",
    "contenu": "Contenu",
    "cohérent": "Cohérent",
    "cohérentes": "Croyances cohérentes",
    "déclencheur": "Déclencheur",
    "défaite": "Défaite",
    "de": "De",
    "échanges": "Échanges",
    "ensemble": "Ensemble",
    "extensions": "Extensions",
    "extrait": "Extrait",
    "formule": "Formule",
    "formules": "Formules",
    "gagnant": "Gagnant",
    "hypothèse": "Hypothèse",
    "incohérentes": "Croyances incohérentes",
    "issue": "Issue",
    "justification": "Justification",
    "justifications": "Justifications",
    "lecture": "Lecture",
    "logique": "Logique",
    "méthode": "Méthode",
    "nom": "Nom",
    "point": "Point",
    "question": "Question",
    "résumé": "Résumé",
    "résultat": "Résultat",
    "requêtes": "Requêtes",
    "retirées": "Croyances retirées",
    "réplique": "Réplique",
    "scores": "Scores",
    "statut": "Statut",
    "stratégie": "Stratégie",
    "sujet": "Sujet",
    "titre": "Titre",
    "type": "Type",
    "valide": "Valide",
    "validité": "Validité",
    "vers": "Vers",
    "vertus": "Vertus",
}


def _labelled(item: Dict[str, Any]) -> Dict[str, Any]:
    """An item of a section, with its parts named the way the page names them."""
    return {_ITEM_LABELS.get(key, key): value for key, value in item.items()}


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


def _number(value: Any) -> Optional[int]:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    return None


#: The names the engine gives to the extensions of a Dung framework, said in
#: French: the page shows no name of the machinery (#4347).
_DUNG_EXTENSIONS = {
    "grounded": "ancré",
    "preferred": "préféré",
    "stable": "stable",
    "complete": "complet",
    "grounded_complete": "ancré complet",
}

#: The names of the governance methods, said in French (#4347).
_GOVERNANCE_METHODS = {
    "majority": "majorité",
    "plurality": "pluralité",
    "borda": "Borda",
    "condorcet": "Condorcet",
    "quadratic": "quadratique",
    "byzantine": "byzantin",
    "raft": "Raft",
    "approval": "approbation",
    "stv": "transfert de vote unique",
    "copeland": "Copeland",
    "kemeny_young": "Kemeny-Young",
    "schulze": "Schulze",
}


def _translated(name: Any, vocabulary: Dict[str, str]) -> Optional[str]:
    """A name of the engine, said in French when the vocabulary knows it."""
    if not isinstance(name, str) or not name.strip():
        return None
    return vocabulary.get(name.strip().lower().replace(" ", "_"), name.strip())


def _named(state: Any, value: Any, fallback: str) -> str:
    """A name the page can show.

    When the value is a key of the machinery (``arg_3``), the page is given
    the words of what it names; when it is a name in its own right, that name
    is kept. A value that is neither is named by its place.
    """
    if isinstance(value, str) and value.strip():
        arguments = _get(state, "identified_arguments", {})
        if isinstance(arguments, dict):
            text = arguments.get(value)
            if isinstance(text, str) and text.strip():
                return text
        return value.strip()
    return fallback


def _label_of(state: Any, identifier: Any, position: int) -> str:
    """What the page shows instead of an internal identifier.

    The text of the argument when the state holds one; otherwise its place in
    the list (« argument 2 ») — a position, not a name in the machinery.
    """
    if isinstance(identifier, str):
        arguments = _get(state, "identified_arguments", {})
        if isinstance(arguments, dict):
            text = arguments.get(identifier)
            if isinstance(text, str) and text.strip():
                return text
    return f"argument {position + 1}"


def _read_extraction(state: Any) -> Dict[str, Any]:
    arguments = _get(state, "identified_arguments", {})
    extracts = _get(state, "extracts", [])
    return {
        "arguments": [
            text
            for text in (arguments.values() if isinstance(arguments, dict) else [])
            if isinstance(text, str) and text.strip()
        ],
        "extracts": [
            {
                "nom": _text(item.get("name")) or _text(item.get("type")) or "extrait",
                "contenu": _text(item.get("content")) or _text(item.get("text")),
            }
            for item in extracts
            if isinstance(item, dict)
        ],
    }


def _read_formal_logic(state: Any) -> Dict[str, Any]:
    belief_sets = _get(state, "belief_sets", {})
    translations = _get(state, "nl_to_logic_translations", [])
    fol = _get(state, "fol_analysis_results", [])
    syntheses = _get(state, "formal_synthesis_reports", [])
    queries = _get(state, "query_log", [])
    return {
        "belief_sets": [
            {
                "logique": _text(item.get("logic_type")) or "logique",
                "contenu": _text(item.get("content")),
            }
            for item in belief_sets.values()
            if isinstance(item, dict)
        ],
        "translations": [
            {
                "phrase": _text(item.get("original_text")),
                "formule": _text(item.get("formula")),
                "logique": _text(item.get("logic_type")),
                "valide": (
                    item.get("is_valid")
                    if isinstance(item.get("is_valid"), bool)
                    else None
                ),
            }
            for item in translations
            if isinstance(item, dict)
        ],
        "fol": [
            {
                "formules": [
                    f for f in (item.get("formulas") or []) if isinstance(f, str)
                ],
                "cohérent": (
                    item.get("consistent")
                    if isinstance(item.get("consistent"), bool)
                    else None
                ),
                "confiance": _number(item.get("confidence")),
            }
            for item in fol
            if isinstance(item, dict)
        ],
        "syntheses": [
            {
                "titre": _text(item.get("title")),
                "résumé": _text(item.get("summary")),
                "validité": _number(item.get("overall_validity")),
            }
            for item in syntheses
            if isinstance(item, dict)
        ],
        "requêtes": [
            {
                "question": _text(item.get("query")),
                "résultat": _text(item.get("interpreted_result"))
                or _text(item.get("raw_result")),
            }
            for item in queries
            if isinstance(item, dict)
        ],
    }


def _read_fallacies(state: Any) -> Dict[str, Any]:
    fallacies = _get(state, "identified_fallacies", {})
    neural = _get(state, "neural_fallacy_scores", [])
    return {
        "fallacies": [
            {
                "type": _text(item.get("type")),
                "justification": _text(item.get("justification")),
                "gravité": _number(item.get("severity")),
            }
            for item in fallacies.values()
            if isinstance(item, dict)
        ],
        "neural": [
            {
                "famille": _text(item.get("label")),
                "confiance": _number(item.get("confidence")),
                "extrait": _text(item.get("text_segment")),
            }
            for item in neural
            if isinstance(item, dict)
        ],
    }


def _read_jtms(state: Any) -> Dict[str, Any]:
    beliefs = _get(state, "jtms_beliefs", {})
    chain = _get(state, "jtms_retraction_chain", [])
    return {
        "beliefs": [
            {
                # A belief without a name of its own is named by its place, not
                # by the key it holds in the machinery (#4347).
                "croyance": _text(item.get("name")) or f"croyance {position + 1}",
                "valide": (
                    item.get("valid") if isinstance(item.get("valid"), bool) else None
                ),
                "justifications": [
                    j for j in (item.get("justifications") or []) if isinstance(j, str)
                ],
            }
            for position, (key, item) in enumerate(beliefs.items())
            if isinstance(item, dict)
        ],
        "retraits": [
            {
                "déclencheur": _text(item.get("trigger")),
                "retirées": [
                    r for r in (item.get("retracted") or []) if isinstance(r, str)
                ],
            }
            for item in chain
            if isinstance(item, dict)
        ],
    }


def _read_atms(state: Any) -> Dict[str, Any]:
    contexts = _get(state, "atms_contexts", [])
    return {
        "contextes": [
            {
                "hypothèse": _text(item.get("hypothesis")),
                "statut": _text(item.get("status")),
                "cohérentes": [
                    b
                    for b in (item.get("beliefs_coherent") or [])
                    if isinstance(b, str)
                ],
                "incohérentes": [
                    b
                    for b in (item.get("beliefs_incoherent") or [])
                    if isinstance(b, str)
                ],
            }
            for item in contexts
            if isinstance(item, dict)
        ],
    }


def _read_dung(state: Any) -> Dict[str, Any]:
    frameworks = _get(state, "dung_frameworks", {})
    items: List[Dict[str, Any]] = []
    for framework in frameworks.values():
        if not isinstance(framework, dict):
            continue
        arguments = [
            a for a in (framework.get("arguments") or []) if isinstance(a, str)
        ]
        labelled = [
            _label_of(state, argument, position)
            for position, argument in enumerate(arguments)
        ]
        attacks = []
        for attack in framework.get("attacks") or []:
            if not isinstance(attack, dict):
                continue
            source = attack.get("from")
            target = attack.get("to")
            attacks.append(
                {
                    "de": (
                        _label_of(state, source, 0) if isinstance(source, str) else None
                    ),
                    "vers": (
                        _label_of(state, target, 0) if isinstance(target, str) else None
                    ),
                }
            )
        extensions: Dict[str, List[str]] = {}
        raw_extensions = framework.get("extensions")
        if isinstance(raw_extensions, dict):
            for name, extension in raw_extensions.items():
                groups = extension if isinstance(extension, list) else [extension]
                names: List[str] = []
                for group in groups:
                    entries = group if isinstance(group, list) else [group]
                    for entry in entries:
                        if isinstance(entry, str):
                            position = (
                                arguments.index(entry) if entry in arguments else 0
                            )
                            names.append(_label_of(state, entry, position))
                extensions[_translated(name, _DUNG_EXTENSIONS) or str(name)] = names
        items.append(
            {
                "nom": _text(framework.get("name")),
                "arguments": labelled,
                "attaques": attacks,
                "extensions": extensions,
            }
        )
    return {"frameworks": items}


def _read_counter_arguments(state: Any) -> Dict[str, Any]:
    counters = _get(state, "counter_arguments", [])
    return {
        "contre_arguments": [
            {
                "réplique": _text(item.get("counter_content")),
                "stratégie": _text(item.get("strategy")),
                "score": _number(item.get("score")),
            }
            for item in counters
            if isinstance(item, dict)
        ],
    }


def _read_quality(state: Any) -> Dict[str, Any]:
    scores = _get(state, "argument_quality_scores", {})
    items: List[Dict[str, Any]] = []
    for position, (key, item) in enumerate(scores.items()):
        if not isinstance(item, dict):
            continue
        virtues = item.get("scores")
        items.append(
            {
                "argument": _label_of(state, key, position),
                "ensemble": _number(item.get("overall")),
                "vertus": {
                    str(name): _number(value)
                    for name, value in (
                        virtues.items() if isinstance(virtues, dict) else []
                    )
                },
                "lecture": _text(item.get("llm_assessment")),
            }
        )
    return {"scores": items}


def _read_debate(state: Any) -> Dict[str, Any]:
    transcripts = _get(state, "debate_transcripts", [])
    items: List[Dict[str, Any]] = []
    for transcript in transcripts:
        if not isinstance(transcript, dict):
            continue
        exchanges = []
        for exchange in transcript.get("exchanges") or []:
            if not isinstance(exchange, dict):
                continue
            exchanges.append(
                {
                    "point": _text(exchange.get("point")),
                    "réplique": _text(exchange.get("rebuttal")),
                }
            )
        items.append(
            {
                "sujet": _text(transcript.get("topic")),
                "issue": _text(transcript.get("winner")),
                "échanges": exchanges,
            }
        )
    return {"débats": items}


def _read_governance(state: Any) -> Dict[str, Any]:
    decisions = _get(state, "governance_decisions", [])
    items: List[Dict[str, Any]] = []
    for position, decision in enumerate(decisions):
        if not isinstance(decision, dict):
            continue
        scores = decision.get("scores")
        items.append(
            {
                "méthode": _translated(decision.get("method"), _GOVERNANCE_METHODS),
                # The winner and the scores are named by the words of the
                # argument they carry, never by the key it holds (#4347).
                "gagnant": _named(
                    state, decision.get("winner"), f"décision {position + 1}"
                ),
                "scores": {
                    _named(state, name, f"candidat {at + 1}"): _number(value)
                    for at, (name, value) in enumerate(
                        scores.items() if isinstance(scores, dict) else []
                    )
                },
                "base": _text(decision.get("winner_basis")),
            }
        )
    return {"décisions": items}


def _read_narrative(state: Any) -> Dict[str, Any]:
    return {
        "narration": _text(_get(state, "narrative_synthesis", "")),
        "cadre": _text(_get(state, "act1_framing", "")),
        "acte_ii": _text(_get(state, "act2_narrative", "")),
        "acte_iii": _text(_get(state, "act3_conclusion", "")),
    }


def _read_tweety(state: Any) -> Dict[str, Any]:
    def _items(name: str) -> List[Dict[str, Any]]:
        found: List[Dict[str, Any]] = []
        for item in _get(state, name, []):
            if not isinstance(item, dict):
                continue
            line = (
                _text(item.get("interpretation"))
                or _text(item.get("result"))
                or _text(item.get("conclusion"))
                or _text(item.get("message"))
            )
            if line:
                found.append({"résultat": line})
        return found

    return {
        "classements": _items("ranking_results"),
        "révisions": _items("belief_revision_results"),
        "dialogues": _items("dialogue_results"),
        "probables": _items("probabilistic_results"),
        "bipolaires": _items("bipolar_results"),
        "aspic": [
            {
                "conclusion": _text(item.get("conclusion")),
                "défaite": _text(item.get("defeat_status")),
            }
            for item in _get(state, "aspic_results", [])
            if isinstance(item, dict)
        ],
    }


#: The sections of the tab, in the order it draws them, with the fields each
#: one may send: the closed list (#4347).
SECTION_SPECS: Tuple[SectionSpec, ...] = (
    SectionSpec(
        key="extraction",
        title="Extraction",
        capabilities=("fact_extraction",),
        fields=(
            FieldSpec("arguments", "Arguments repérés", "items"),
            FieldSpec("extracts", "Extraits", "items"),
        ),
        read=_read_extraction,
    ),
    SectionSpec(
        key="logique_formelle",
        title="Logique formelle",
        capabilities=(
            "nl_extraction",
            "kb_to_tweety",
            "nl_to_logic_translation",
            "propositional_logic",
            "fol_reasoning",
        ),
        fields=(
            FieldSpec("belief_sets", "Ensembles de croyance", "items"),
            FieldSpec("translations", "Traductions en logique formelle", "items"),
            FieldSpec("fol", "Analyses FOL", "items"),
            FieldSpec("syntheses", "Synthèses formelles", "items"),
            FieldSpec("requêtes", "Requêtes", "items"),
        ),
        read=_read_formal_logic,
    ),
    SectionSpec(
        key="sophismes",
        title="Sophismes",
        capabilities=("hierarchical_fallacy_detection", "neural_fallacy_detection"),
        fields=(
            FieldSpec("fallacies", "Sophismes repérés", "items"),
            FieldSpec("neural", "Détection neuronale", "items"),
        ),
        read=_read_fallacies,
    ),
    SectionSpec(
        key="jtms",
        title="JTMS",
        capabilities=("belief_maintenance",),
        fields=(
            FieldSpec("beliefs", "Croyances", "items"),
            FieldSpec("retraits", "Cascades de retrait", "items"),
        ),
        read=_read_jtms,
    ),
    SectionSpec(
        key="atms",
        title="ATMS",
        capabilities=("atms_reasoning",),
        fields=(FieldSpec("contextes", "Contextes", "items"),),
        read=_read_atms,
    ),
    SectionSpec(
        key="dung",
        title="Dung",
        capabilities=("dung_extensions",),
        fields=(FieldSpec("frameworks", "Cadres d'argumentation", "items"),),
        read=_read_dung,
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
        key="debat",
        title="Débat",
        capabilities=("adversarial_debate",),
        fields=(FieldSpec("débats", "Débats", "items"),),
        read=_read_debate,
    ),
    SectionSpec(
        key="gouvernance",
        title="Gouvernance",
        capabilities=("governance_simulation",),
        fields=(FieldSpec("décisions", "Décisions", "items"),),
        read=_read_governance,
    ),
    SectionSpec(
        key="narration",
        title="Narration",
        capabilities=("narrative_synthesis",),
        fields=(
            FieldSpec("narration", "Narration", "text"),
            FieldSpec("cadre", "Cadre (acte I)", "text"),
            FieldSpec("acte_ii", "Acte II", "text"),
            FieldSpec("acte_iii", "Acte III", "text"),
        ),
        read=_read_narrative,
    ),
    SectionSpec(
        key="tweety",
        title="Tweety avancé",
        capabilities=("aspic_plus_reasoning", "kb_to_tweety"),
        fields=(
            FieldSpec("classements", "Classements", "items"),
            FieldSpec("révisions", "Révisions de croyance", "items"),
            FieldSpec("dialogues", "Dialogues", "items"),
            FieldSpec("probables", "Argumentation probabiliste", "items"),
            FieldSpec("bipolaires", "Argumentation bipolaire", "items"),
            FieldSpec("aspic", "ASPIC+", "items"),
        ),
        read=_read_tweety,
    ),
    # #4347 — the course of the run is NOT a section: it is the names of the
    # engine's phases, which are identifiers of the machinery. What the reader
    # needs of it is already said, section by section: which phase did not run,
    # which failed. A section without a reader's question behind it goes.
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
                value = [
                    _labelled(item) if isinstance(item, dict) else item
                    for item in value
                ]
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
