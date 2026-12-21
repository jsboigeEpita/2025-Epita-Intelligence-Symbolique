"""Acte I generator — mise en situation (framing), before the microscope.

Epic #1134 (Restitution) / Track R2 #1136. LLM-conducted, woven per spec §4.
Consumed by the R6 renderer to populate ``RestitutionActs.act1_framing``.

Design (spec §1.1 + §4 + §7, issue #1136, dispatch coord R428):
  - Everything that makes Acte II legible, produced BEFORE citing the text:
    1. **Le texte** — discourse genre, speaker role, channel, context (opaque
       metadata).
    2. **Les enjeux** — what is at stake, for whom, what asymmetry.
    3. **Le spectre attendu** — the fallacies an informed listener should watch
       for given this *genre* of discourse. **Anticipation, not detection** —
       DERIVED by walking the taxonomy: families whose ``common_contexts`` match
       the discourse genre. Never hardcoded (DoD).
    4. **La lecture game-theoretic** — players, interests, expected moves,
       asymmetric info (from stakeholders + the argument inventory structure).
  - Acte I is the ONLY act that may anticipate (spec §1.1). Every framework
    citation still gets a narrative anchor (passes the §4 gate — this module
    self-checks with ``ReadabilityGate``).
  - **LLM-conducted**: the framing VARIES by corpus (no template #1108/#405).
    Fail-loud when no LLM is injected — empty string + explicit status; the
    renderer reports the gap honestly (anti-pendule #1019/#369). Missing
    metadata is named ("contexte non renseigné"), never invented.

Privacy HARD: opaque IDs only (``Speaker_A``, ``era_A``, ``State_Q``). The
prompt carries the OPAQUE_ID_DIRECTIVE (FB-34). Corpus-derived fields
(stakes/stakeholders text) are truncated before entering the prompt. The
taxonomy families are constants (safe to surface).

Testability: ``build_act1_evidence`` is deterministic (no LLM/JVM/API); the LLM
is an injectable async callable ``Callable[[str], Awaitable[str]]`` (FB-29/38),
so unit tests pass a stub and need no kernel.

Mirrors the R3 act-plugin pattern (``act2_narrative_plugin``) — R4 will mirror
this in turn (same 3 infra files, append-only).
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import yaml

# #3430 — the two labels a player's stance can carry, plus the anchor state
# the producer writes when its quote failed the citation rule. Imported as
# constants, never compared against literals, so a rename cannot leave a
# consumer silently accepting an unlabelled stance.
from argumentation_analysis.agents.core.context import (
    ABSENCE_CLAIM_RULE,
    TEXT_BASIS,
)

# #3989 — the arena's place, confronted with the document: Act I states the
# place the document holds, in the arena line and in what the reading
# carried into the prompt.
from argumentation_analysis.agents.core.context.arena_place import (
    ArenaPlaceCheck,
    apply_place_check,
    confront_state_places,
    confronted_stakeholders,
    confronted_strategic_read,
)
from argumentation_analysis.agents.core.reading import (
    ANCHOR_UNANCHORED,
    ANCHOR_UNRELATED,
)

from .act_refusal import is_act_refusal
from .arena_record import ArenaRecord, build_arena_record, format_arena_line
from .figure_scales import score_with_scale  # #3394 — scales ride the figures
from .fr_accord import accord
from .speaker_record import (
    SpeakerRecord,
    build_speaker_record,
    format_speaker_line,
    speaker_naming_rule,  # #3572 — the contract of the record this act quotes
)
from .llm_weaving import LlmCallable, WeaveOutcome, cut_code, weave
from .quote_fidelity import sanitize_act_quotes
from .readability_gate import GateVerdict, ReadabilityGate
from .reading_record import (
    _number_free_bound,
    bound_removal_motif,
    remove_restated_bounds,
    restated_bound_sentences,
    SITE_LABELS_FR,
)
from .virtuous_identification import VirtuousModeAssessment, detect_virtuous_mode

logger = logging.getLogger(__name__)

# Truncation caps for corpus-derived fields entering the prompt.
_STAKE_CAP = 200
_STAKEHOLDER_CAP = 120
_META_CAP = 160

# #3311 — the reader labels for the metadata keys the corpus records. The
# blocks used to hand the writer the RAW snake_case keys with their raw
# values, and 18/90 stored renders printed them (« (era : unknown,
# year_bucket : unknown) ») while the writers' own instructions forbade
# exactly that (#3159: a rule the writer can break is not one). A key
# outside the map is humanised (underscores become spaces) so NO key shape
# can reach a prompt; a placeholder value renders as « non renseigné »,
# never the raw English « unknown ». The #3073 recorded-vs-inferred
# distinction stays — only the field names leave the writer's view.
_META_LABELS: Dict[str, str] = {
    "discourse_type": "type de discours",
    "regime_type": "régime",
    "era": "époque",
    "year_bucket": "tranche d'années",
    # The rest is the key population measured on the 49 campaign states
    # (occurrences: speaker 28, date_or_year 22, title 11, venue 6, then
    # singletons) — English keys read as English without a label, which is
    # the same defect class one keystroke later.
    "speaker": "locuteur",
    "date_or_year": "date ou année",
    "title": "titre",
    "venue": "lieu",
    "author": "auteur",
    "context": "contexte",
    "original_source": "source d'origine",
    "extraction_date": "date d'extraction",
    # #3392 ask 2 — the elements a document's own header lists (the event,
    # the participants, the report's title): extract-level metadata fields,
    # read through the same reader-label view.
    "event": "événement",
    "participants": "participants",
    "report_title": "titre du rapport",
}
_META_PLACEHOLDER = "non renseigné"
_META_PLACEHOLDER_VALUES = frozenset({"unknown", "none", "null", "n/a"})

#: The keys the DOCUMENT's own header carries — the event, the
#: participants, the report's title (#3392 ask 2, #3408 rework). Every
#: other metadata key is a registry field: the header says what the
#: document is about, the registry says what the corpus recorded. A
#: reader surface that lists the registry's fields first makes the
#: reader meet the corpus's bookkeeping before the document itself
#: (#3542 ask 1), so these come first there.
HEADER_METADATA_KEYS = ("event", "participants", "report_title")


def reader_metadata_view(metadata: Dict[str, Any]) -> Dict[str, str]:
    """The metadata block as the WRITER sees it (#3311): reader labels,
    humanised keys, French placeholder values."""
    view: Dict[str, str] = {}
    for key, value in (metadata or {}).items():
        if not value:
            continue
        raw = str(value).strip()
        rendered = (
            _META_PLACEHOLDER
            if raw.lower() in _META_PLACEHOLDER_VALUES
            else _truncate(raw, _META_CAP)
        )
        view[_META_LABELS.get(str(key), str(key).replace("_", " "))] = rendered
    return view


def metadata_fields_with_a_value(metadata: Dict[str, Any]) -> Dict[str, Any]:
    """The recorded metadata fields that hold a VALUE (#3542).

    A placeholder (``unknown``, ``none``, ``null``, ``n/a``) is the
    registry's way of writing « not recorded »: it carries no information,
    so a surface that prints it says nothing while it still takes a clause
    of the reader's paragraph. This returns the fields that hold a value,
    in the record's order; the fields that hold none are LEFT OUT — never
    renamed, never replaced by a guess (the value must come from the
    document, with its quote, or not at all).

    ``reader_metadata_view`` is unchanged: the acts' own view still names
    what is missing (Act I's rule, #3311), because there the writer has to
    say it. This is for the reader surface, which has no such duty.
    """
    return {
        key: value
        for key, value in (metadata or {}).items()
        if str(value if value is not None else "").strip().lower()
        not in _META_PLACEHOLDER_VALUES
    }


# #1914 — cap for the extracted interpretive question (the carrier that
# rides into the Acte III prompt): a runaway paragraph under the marker
# must not balloon the conclusion's data block.
_QUESTION_CAP = 400

# #1914 — the closing marker line the conductor is instructed to emit, and
# the extractor reads back. Markdown bold around it is tolerated.
_QUESTION_LINE_RE = re.compile(
    r"^\s*\**\s*QUESTION INTERPRÉTATIVE\s*[:：]\s*(.+?)\s*\**\s*$",
    re.MULTILINE,
)

# #3432 (ask 3) — Acte I may ANNOUNCE points the rest of the analysis has to
# settle (the panel's `5075cd82` announced a false dilemma as a point to test
# and no later act ever closed it). Only the closing interpretive question was
# carried to Acte III, so an announced point living in the prose reached
# nowhere. One marker per announced point, same deterministic shape as the
# question line, so the carrier is extracted rather than guessed from prose.
_ANNOUNCED_CHECK_LINE_RE = re.compile(
    r"^\s*\**\s*POINT[S]? À TRANCHER\s*[:：]\s*(.+?)\s*\**\s*$",
    re.MULTILINE,
)

# #3432 — a reading that announces ten open points is not a framing, it is a
# list; the bound keeps the Acte III block readable and matches the prompt's
# own instruction ("au plus 3").
ANNOUNCED_CHECKS_CAP = 3

# Single source of truth: the taxonomy families YAML (same data the
# TaxonomyExplorerPlugin loads). We read it directly to stay file-disjoint from
# the SK plugin_framework (heavy JVM deps) and keep the restitution package
# dependency-free. If the file moves, the loader fails-loud (no spectrum).
_FALLACY_FAMILIES_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
    "plugin_framework",
    "core",
    "plugins",
    "standard",
    "taxonomy_explorer",
    "data",
    "fallacy_families.yaml",
)

# Reserved genre sentinel when no genre signal is present → the spectrum is the
# full taxonomy (general watch-list), reported honestly.
_GENRE_UNKNOWN = "__unknown__"


# --- evidence dataclasses ----------------------------------------------------


@dataclass
class ExpectedFamily:
    """One fallacy family an informed listener should watch for (anticipation)."""

    family_id: str
    name_fr: str
    matched_contexts: List[str]  # the common_contexts that matched the genre
    severity_weight: float


@dataclass
class StakeholderInfo:
    """One stakeholder for the game-theoretic read.

    #3154 — the reader carried ONE label (``role or name``) and one detail
    (``interest or description or stake``, keys the producer never writes). Nine
    named parties reached the writer as ``opponent`` ×5 / ``audience`` ×2, with
    no name and no stance. The record now keeps the three fields the producer
    actually writes — ``name``, ``role``, ``stance`` — side by side, plus the
    optional ``detail`` an older record may still carry.
    """

    name: str = ""
    role: str = ""
    stance: str = ""
    detail: str = ""


@dataclass
class Act1Evidence:
    """Deterministic evidence bundle for the Acte I framing."""

    # Le texte
    metadata: Dict[str, str] = field(default_factory=dict)
    genre: str = ""
    genre_source: str = ""  # transparency: which field supplied the genre
    # Les enjeux
    stakes: List[str] = field(default_factory=list)
    rhetorical_register: str = ""
    has_stakes: bool = False
    # #3073 — l'arène n'est plus un champ brut mais l'enregistrement partagé
    # (valeur + provenance) que l'Acte III lit aussi : un seul conteneur, une
    # seule étiquette. Le champ ``discursive_arena`` (la lecture de
    # l'extracteur, imprimée sans provenance) est retiré — c'était le défaut.
    arena: ArenaRecord = field(default_factory=ArenaRecord)
    # #3082 — le locuteur : le même partage pour le producteur jumeau de
    # l'arène (métadonnée d'un côté, stakeholder « speaker » de l'extracteur
    # de l'autre). Un enregistrement, une étiquette, lus par les trois actes.
    speaker: SpeakerRecord = field(default_factory=SpeakerRecord)
    # Spectre attendu (derived from taxonomy common_contexts)
    expected_spectrum: List[ExpectedFamily] = field(default_factory=list)
    spectrum_general: bool = False  # True when genre unknown → full taxonomy
    spectrum_available: bool = True  # False when taxonomy could not load
    # Game-theoretic
    stakeholders: List[StakeholderInfo] = field(default_factory=list)
    arg_count: int = 0
    # #2850 slice A — the two-producer split behind the one count. Zero on a
    # state whose units carry no provenance (pre-slice-A states): the single
    # figure stays the render, never a guessed split.
    arg_count_llm: int = 0
    arg_count_heuristic: int = 0
    # #2850 slice A — the per-phase coverage figure, rendered ONCE (Act I's
    # inventory line): {phase: {"k": …, "N": …, "bands_covered": …,
    # "bands_total": …}}. Empty map → no sentence, never a fabricated one.
    analysis_coverage: Dict[str, Dict[str, int]] = field(default_factory=dict)
    # #3159 (R1108) — how many stakes the RECORD holds. The coverage map's
    # ``stakes.k`` counts the units the stakes extractor read (30 on doc_B);
    # the record's stakes list held 6. The old sentence gave the 30 bare and
    # the render said « L'extracteur dégage trente enjeux » — a figure the
    # record contradicts by five. Zero = the record names none, and the
    # sentence says nothing about a count.
    stakes_count: int = 0
    # #2850 lot 8 — the clause saying what the extraction's k stratified
    # windows read (chars of the union, window count), from the reading
    # record's ``fact_extraction`` entry. Empty when the read was one window
    # or covered the document: the sentence then stays as it was.
    extraction_reading: str = ""
    # DERIVED virtuous flag (spec §5.1) — when the state characterises the text
    # as virtuous, the spectrum framing shifts from "what to watch for" to
    # "what could derail but doesn't" (anticipation that did not materialise).
    virtuous_mode: Optional[VirtuousModeAssessment] = None
    # Epic #1258 / Track 1 #1259 — when True, build_act1_prompt DROPS the
    # opaque-ID directive so the readable restitution names the real speaker/arena.
    deanonymized: bool = True
    # #3377 (Epic #3374) — the TWO persona reads, consumed here instead of
    # being produced by the act. Both are MODEL KNOWLEDGE and the prompt says
    # so block by block: ``historical_context`` dates and situates the document
    # (the M1 gap of #2841, where the zero-shot wins), ``strategic_read``
    # carries the configuration AND the outcome the governance engine computed
    # from it. Empty dicts = the producer did not run or returned nothing; the
    # prompt then says the read is absent rather than inventing one.
    historical_context: Dict[str, Any] = field(default_factory=dict)
    strategic_read: Dict[str, Any] = field(default_factory=dict)
    # #3548 — the corpus reader's record: the OTHER documents of the corpus
    # where a claim of this one already appears, as offsets-only entries
    # (opaque id, span, score). Empty list = the reader did not run or found
    # nothing above its stated threshold; the prompt then carries no echo
    # block rather than an invented one.
    semantic_index_refs: List[Dict[str, Any]] = field(default_factory=list)
    # #3989 — the confrontation's record, when it ran: the strategic block is
    # rendered through it, so no place the document contradicts reaches the
    # prompt — not in the players' names, nor in the engine's lines.
    arena_place_check: Optional[ArenaPlaceCheck] = None


@dataclass
class Act1Result:
    """Outcome of :func:`build_act1_framing`.

    ``status`` is ``"woven"`` | ``"unavailable"`` | ``"empty_state"``.
    ``gate_verdict`` is the honest §4 self-check.
    """

    narrative: str
    status: str
    gate_verdict: Optional[GateVerdict] = None
    degraded: Dict[str, str] = field(default_factory=dict)
    # True when the framing was conducted with the virtuous anticipation shift
    # (spec §5): the spectrum is read as "what could derail but doesn't".
    is_virtuous: bool = False
    # #1914 — the interpretive question the framing closes on, extracted
    # from the marker line. Empty when the LLM emitted no marker or no LLM
    # ran (honest absence — never a fabricated question). The orchestration
    # lanes persist it onto the state; Acte III reads it back and binds its
    # response beat to it.
    interpretive_question: str = ""
    # #3432 (ask 3) — the points the framing ANNOUNCED that the rest of the
    # analysis has to settle, extracted from their marker lines. Empty when
    # the framing announced none (honest absence). Acte III reads the list
    # back and must either report a verdict on each point or say it was not
    # reached — an announced check is never left open in silence.
    announced_checks: List[str] = field(default_factory=list)


# --- taxonomy loader (minimal, file-disjoint) --------------------------------


_families_cache: Optional[List[Dict[str, Any]]] = None


def _load_families() -> List[Dict[str, Any]]:
    """Load the fallacy families from the taxonomy YAML (cached, fail-loud).

    Returns a list of ``{family, name_fr, common_contexts, severity_weight}``
    dicts, or an empty list if the file is unavailable (the caller reports the
    spectrum as unavailable — anti-pendule: never fabricate families).
    """
    global _families_cache
    if _families_cache is not None:
        return _families_cache
    try:
        with open(_FALLACY_FAMILIES_PATH, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or []
    except (OSError, yaml.YAMLError) as exc:
        logger.warning(
            "Acte I: fallacy families taxonomy unavailable (%s) — expected "
            "spectrum will be reported as indisponible (fail-loud).",
            exc,
        )
        _families_cache = []
        return _families_cache
    families: List[Dict[str, Any]] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        fid = entry.get("family")
        if not fid:
            continue
        families.append(
            {
                "family": str(fid),
                "name_fr": str(entry.get("name_fr", fid)),
                "common_contexts": [
                    str(c).lower() for c in (entry.get("common_contexts") or [])
                ],
                "severity_weight": float(entry.get("severity_weight", 0.5)),
            }
        )
    _families_cache = families
    return _families_cache


def reset_taxonomy_cache() -> None:
    """Reset the families cache (test hook)."""
    global _families_cache
    _families_cache = None


# --- deterministic evidence builder (no LLM) ---------------------------------


def _truncate(text: Any, cap: int) -> str:
    if not text:
        return ""
    s = str(text).strip()
    return s if len(s) <= cap else s[:cap].rstrip() + " […]"


def _format_stakeholder_line(sh: "StakeholderInfo") -> str:
    """One game-theoretic bullet: ``- <name> (<role>, <stance>) : <detail>``.

    #3154 — a named party carries name, role and stance; the qualifiers keep
    only what the record has (no empty parentheses). A party with no name keeps
    the older ``role : detail`` shape.
    """
    qualifiers = ", ".join(q for q in (sh.role, sh.stance) if q)
    if sh.name and qualifiers:
        label = f"{sh.name} ({qualifiers})"
    else:
        label = sh.name or qualifiers
    if label and sh.detail:
        return f"  - {label} : {sh.detail}"
    return f"  - {label or sh.detail}"


#: Caps on the persona reads in the Act I prompt. The reads are an ORIENTATION
#: for the writer, not a source document: past these lengths the block would
#: crowd the framing it is supposed to sharpen.
_MODEL_READ_CAP = 240
_STRATEGIC_READ_CAP = 400
_PIVOT_LINES = 3
_COALITION_LINES = 2


def _format_historical_block(context: Dict[str, Any]) -> str:
    """Render the historian's situation — MODEL KNOWLEDGE, never the text's (#3377).

    The block is titled by the caller, so the label lives in one place; here we
    only render what the producer wrote, confidence included. An absent read
    says it is absent: the act may not fill the gap with its own history.
    #3479 — when the producer's deterministic check degraded the dating (the
    document cites a later dated reference as already past), the refutation is
    printed FIRST, quoting the document's reference with its position: the
    writer must not print the refuted year as the document's date. The
    situation stays — it is model knowledge — reframed as uncertain, not
    silenced.
    #3555 — same shape for the venue: when the document states where it is
    being given and the situation names other places, the document's own
    statement is printed FIRST with its passage and position, and the
    situation is marked as naming a refuted place. The situation still
    renders: its dating and stakes stay useful (the issue's own limit), only
    the place is not to be presented as the speech's.
    """
    context = context or {}
    lines: List[str] = []
    place_refuted = False
    place = context.get("place")
    if isinstance(place, dict) and place.get("status") == "refuted":
        place_refuted = True
        stated = place.get("document") or {}
        model_places = [
            str(name) for name in (place.get("model_places") or []) if str(name).strip()
        ]
        passages = stated.get("statements")
        passages_note = (
            f" ({passages} passages)"
            if isinstance(passages, int) and passages > 1
            else ""
        )
        lines.append(
            f"  Lieu CONFRONTÉ (contrôle déterministe) : le document situe "
            f"lui-même la prise de parole à {stated.get('name', '')}"
            f"{passages_note} — « {stated.get('quote', '')} » "
            f"(position {stated.get('offset')}). La situation ci-dessous nomme "
            f"{', '.join(model_places) or 'un autre lieu'} : ne présente pas ce "
            "lieu comme celui du discours — le document fait foi sur le lieu."
        )
    dating = context.get("dating")
    if isinstance(dating, dict) and dating.get("status") == "uncertain":
        refuted = dating.get("refuted_by") or {}
        if refuted.get("month") is not None:
            # #3589 — the day-granular refutation: no year to print, the
            # cited DAY is the bound. The situation stays below, reframed as
            # uncertain, exactly as the year channel keeps it.
            lines.append(
                f"  Datation DÉGRADÉE (contrôle déterministe) : le document cite "
                f"déjà comme passé « {refuted.get('quote', '')} » "
                f"(position {refuted.get('offset')}) — la prise de parole ne peut "
                f"tomber ce jour-là. Datation incertaine, ne date pas le texte "
                f"d'après elle."
            )
        else:
            lines.append(
                f"  Datation DÉGRADÉE (contrôle déterministe) : le document cite "
                f"« {refuted.get('quote', '')} » (position {refuted.get('offset')}) "
                f"comme déjà passé — il date donc au plus tôt de {refuted.get('year')}. "
                f"La situation ci-dessous situait le texte au plus tard en "
                f"{dating.get('model_year')} : datation incertaine, ne date pas le "
                "texte d'après elle."
            )
    situation = _truncate(context.get("situation", ""), _STRATEGIC_READ_CAP)
    if situation:
        prefix = (
            "  Situation (lieu refuté — voir ci-dessus) : "
            if place_refuted
            else "  Situation : "
        )
        lines.append(f"{prefix}{situation}")
    for item in context.get("items") or []:
        if not isinstance(item, dict):
            continue
        claim = _truncate(item.get("claim", ""), _MODEL_READ_CAP)
        if not claim:
            continue
        try:
            confidence = float(item.get("confidence"))
        except (TypeError, ValueError):
            confidence = 0.0
        line = f"  - {claim} (confiance {confidence:.2f})"
        supports = _truncate(item.get("supports", ""), _MODEL_READ_CAP)
        if supports:
            line += f" — explique : {supports}"
        lines.append(line)
    if not lines:
        return (
            "  (aucune situation historique — l'historien n'a rien rendu sur ce "
            "run ; ne comble pas ce vide par une histoire)"
        )
    return "\n".join(lines)


def _borda_lines(
    game: Dict[str, Any], place_check: Optional[ArenaPlaceCheck] = None
) -> List[str]:
    """The points (Borda) block, whatever the Condorcet status (#3530 suite).

    The engine computes ``borda`` on EVERY usable profile (strategist
    :func:`_borda_block`, cycled ones included), but the render used to print
    it only inside the Condorcet-winner branch — measured on the c8 panel: 4
    ``no_condorcet_winner`` documents, 12 points witnesses that never reached
    the prompt. The head states the disagreement when Condorcet concluded,
    and says the points rule is the only one with a winner when it did not.

    #3989 — the players' names travel through the engine's own lines (a
    pivot, a coalition, a ballot): they are stated through the check, so a
    place the document contradicts never reaches the prompt.
    """
    borda = game.get("borda") or {}
    if not isinstance(borda, dict):
        return []
    if borda.get("status") == "capped":
        return [
            "  Énumération aux points (Borda) BORNÉE : "
            f"{borda.get('permutations_per_player')} permutations par "
            "joueur, au-delà de la borne de l'énumération complète — aucun "
            "déplacement comparé ; ne conclus pas à la non-manipulabilité "
            "aux points."
        ]
    if not borda.get("winner"):
        return []

    def _stated(text: Any) -> str:
        return apply_place_check(str(text if text is not None else ""), place_check)

    head = (
        "  Si l'issue se réglait aux points (Borda) — gagnant CALCULÉ : "
        f"« {_stated(borda['winner'])} »"
    )
    condorcet = game.get("winner")
    if condorcet and condorcet != borda["winner"]:
        head += f" ; le gagnant de Condorcet est « {_stated(condorcet)} »"
    elif not condorcet:
        head += (
            f" ; sans gagnant sous Condorcet ({game.get('status')}) — les "
            "points sont ici la seule règle qui désigne"
        )
    lines = [head]
    for pivot in (borda.get("single_player") or [])[:_PIVOT_LINES]:
        ballot = " > ".join(_stated(name) for name in pivot.get("ballot") or [])
        lines.append(
            f"  Pivot aux points (Borda) : {_stated(pivot.get('player'))} "
            f"pourrait reporter « {ballot} » et faire gagner "
            f"« {_stated(pivot.get('winner'))} », que son bulletin classe devant "
            f"« {_stated(borda['winner'])} »"
        )
    for coalition in (borda.get("coalitions") or [])[:_COALITION_LINES]:
        pair = " + ".join(_stated(name) for name in coalition.get("players") or [])
        ballots = " et ".join(
            "« " + " > ".join(_stated(name) for name in ballot) + " »"
            for ballot in (coalition.get("ballots") or [])
        )
        lines.append(
            f"  Coalition aux points (Borda) : {pair} pourraient "
            f"reporter {ballots} et faire gagner "
            f"« {_stated(coalition.get('winner'))} », que leurs bulletins "
            f"classent devant « {_stated(borda['winner'])} »"
        )
    if borda.get("cut") == "pair_search":
        # #3563 review (fix 1) — the pair search can stop on its trial
        # budget while the single-player pass completed (six options:
        # 720 × 720 pairs against a 50 000 budget). Stated after the
        # measured winner and pivots so they are not dropped; silent, the
        # missing pair line would read as "no pair exists".
        lines.append(
            "  Recherche de paires aux points (Borda) BORNÉE : "
            f"{borda.get('pairs_examined')} paires comparées sur un "
            f"budget de {borda.get('pairs_budget')} essais — les pivots "
            "à un joueur ci-dessus sont mesurés, les paires ne sont "
            "pas épuisées ; ne conclus pas à l'absence de manipulation "
            "à deux joueurs."
        )
    return lines


def _naming_quote(player: Dict[str, Any]) -> str:
    """#3556 (c13) — what the text says where it names the player.

    The producer recorded the sentence that carries the name AND the
    reply's own role/interests vocabulary, as a slice of the text at the
    recorded span. Quoted verbatim and truncated, it is the text's words
    AT THE NAMING PLACE — the stance basis is unchanged (#3461) and this
    is never the player's position (#3389: ``quote_occurs_in`` is not
    loosened, no stance citation was verified).
    """
    sentence = _truncate(player.get("naming_sentence", ""), _MODEL_READ_CAP)
    if not sentence:
        return ""
    return f" — en le nommant, le texte dit : « {sentence} »"


def _format_strategic_block(
    read: Dict[str, Any], place_check: Optional[ArenaPlaceCheck] = None
) -> str:
    """Render the strategist's read AND what the engine computed from it (#3377).

    The computed lines are labelled as computed: a winner the engine derived
    carries a different authority from a sentence the model wrote, and the
    writer is told which is which. A non-``ok`` computation is stated, never
    papered over with an invented winner — and a winner computed on a
    COMPLETED profile (#3385) is named as such, next to the winner itself.

    #3989 — the names and the prose travel through the check: a place the
    document contradicts is stated as the document's own. A quote is never
    touched: it is the document's words.
    """
    read = read or {}

    def _stated(text: Any) -> str:
        return apply_place_check(str(text if text is not None else ""), place_check)

    lines: List[str] = []
    reading = _truncate(_stated(read.get("reading", "")), _STRATEGIC_READ_CAP)
    if reading:
        lines.append(f"  Lecture : {reading}")

    players = []
    for player in read.get("players") or []:
        if not isinstance(player, dict):
            continue
        name = _truncate(_stated(player.get("name", "")), _MODEL_READ_CAP)
        if not name:
            continue
        qualifiers = ", ".join(
            _stated(player.get(key, "")).strip()
            for key in ("role", "stance")
            if _stated(player.get(key, "")).strip()
        )
        label = f"{name} ({qualifiers})" if qualifiers else name
        # #3430 — each player says WHERE its stance comes from. The panel
        # measured the writer relaying a model's placement as the document's;
        # a stance the pipeline verified against the text may be quoted, a
        # stance it could not verify is kept but never guillemeted, and a
        # stance nobody claimed for the text says so outright.
        # #3461 — the no-quote label says UNVERIFIED, never ABSENT: the
        # cycle-3b panel's one severe item was Act I writing « le texte ne
        # l'énonce pas » on a stance the document states in so many words.
        # « le texte ne l'énonce pas » is a claim about the TEXT, and no
        # control ran on an unquoted stance. The only negation a control
        # establishes is the unanchored case below (quote_occurs_in failed
        # on the OFFERED quote — #3556 c12: the label says the citation was
        # not found, never that the text lacks the passage).
        quote = _truncate(player.get("quote", ""), _MODEL_READ_CAP)
        if player.get("basis") == TEXT_BASIS and quote:
            label += f" — le texte dit : « {quote} »"
        elif player.get("anchor") == ANCHOR_UNANCHORED:
            # #3556 (c12) — quote_occurs_in failed on the offered string:
            # the measured fact is "this citation was not found verbatim",
            # never "the text does not carry this passage" — the passage may
            # sit there in other words, and the name check below can even
            # prove the text carries the player.
            label += (
                " — citation non ancrée : la citation proposée n'a pas été "
                "retrouvée telle quelle dans le document "
                "(ne le cite PAS entre guillemets)"
            )
            if isinstance(player.get("named_offset"), int) and not isinstance(
                player.get("named_offset"), bool
            ):
                label += " ; le texte nomme ce joueur"
                # #3556 (c13) — the naming sentence itself, when it carries
                # the reply's role/interests vocabulary: what the text says
                # where it names the player, never the stance.
                label += _naming_quote(player)
        elif player.get("anchor") == ANCHOR_UNRELATED:
            # #3556 — the passage IS in the document, but the producer did not
            # find this player in the sentence that carries it: an anchor that
            # is not theirs never reaches the render as their position. The
            # label names the control that ran (name and role, as the reply
            # gives them, searched in the sentence), never a claim about what
            # the text means.
            label += (
                " — citation sans rapport : le document porte ce passage "
                "mais il ne concerne pas ce joueur "
                "(ne le cite PAS comme sa position)"
            )
        elif isinstance(player.get("named_offset"), int) and not isinstance(
            player.get("named_offset"), bool
        ):
            # #3556 — the document NAMES this player, so the position is not
            # "known only from outside the text" — but no citation ran on the
            # stance itself: it stays an unverified reading (#3461).
            label += (
                " — savoir du modèle, sans citation (le texte n'a pas été "
                "vérifié pour cette position) ; le texte nomme ce joueur"
            )
            # #3556 (c13) — the naming sentence, when it carries the reply's
            # role/interests vocabulary: quoted as the text's own words at
            # the naming place, never as the stance.
            label += _naming_quote(player)
        else:
            label += (
                " — savoir du modèle, sans citation (le texte n'a pas été "
                "vérifié pour cette position)"
            )
        players.append(label)
    if players:
        lines.append("  Joueurs :\n    - " + "\n    - ".join(players))

    options = [_stated(option) for option in (read.get("options") or []) if str(option)]
    if options:
        lines.append("  Options : " + " | ".join(options))

    game = read.get("game") or {}
    status = game.get("status")
    if status in ("ok", "ok_completed"):
        winner_line = f"  Gagnant CALCULÉ (Condorcet) : {_stated(game.get('winner'))}"
        completed = game.get("completed") or {}
        if status == "ok_completed":
            # #3385 — the profile was completed (options the players never
            # ranked, appended in declaration order): the winner is computed
            # on ballots partly built by us, and the writer must not present
            # it as a clean computation.
            who = ", ".join(sorted(_stated(name) for name in completed))
            winner_line += f" — profil complété pour {who}"
        lines.append(winner_line)
        # #3524 — a witness is only rendered as a MANIPULATION when its movers
        # would be better off: the engine keeps a pivot only when the mover's
        # own ballot ranks the new winner above the baseline, and a coalition
        # only when BOTH members do (Gibbard–Satterthwaite). The line states
        # that ordering — the source of the preference — and never the
        # players' stance on the subject.
        for pivot in (game.get("single_player") or [])[:_PIVOT_LINES]:
            lines.append(
                f"  Pivot d'un joueur : {_stated(pivot.get('player'))} pourrait porter "
                f"« {_stated(pivot.get('reports'))} » en tête et faire gagner "
                f"« {_stated(pivot.get('winner'))} », que son bulletin classe devant "
                f"« {_stated(game.get('winner'))} »"
            )
        for coalition in (game.get("coalitions") or [])[:_COALITION_LINES]:
            pair = " + ".join(_stated(p) for p in coalition.get("players") or [])
            lines.append(
                f"  Coalition : {pair} pourraient porter "
                f"« {_stated(coalition.get('report'))} » en tête et faire gagner "
                f"« {_stated(coalition.get('winner'))} », que leurs bulletins classent "
                f"devant « {_stated(game.get('winner'))} »"
            )
        dropped = int(game.get("dropped_against_interest") or 0)
        if not game.get("single_player") and not game.get("coalitions"):
            lines.append(
                "  Aucun pivot CALCULÉ sous la règle de Condorcet : profil non "
                "manipulable par un joueur seul ni par une paire SOUS CETTE "
                "RÈGLE — aucun déplacement du gagnant vers une option que "
                "tous ses porteurs préfèrent."
            )
        if dropped:
            # #3524 — the removed candidates are counted, never silent: a
            # reader who sees only the empty list would conclude the profile
            # was never tested. "Au moins un" is the measured bound: in a
            # dropped pair one member may gain, never both.
            lines.append(
                f"  Déplacements ÉCARTÉS ({dropped}) : des bulletins modifiés "
                "y feraient gagner une autre option, mais au moins un des "
                "porteurs de chaque déplacement la classe DERRIÈRE le gagnant "
                "actuel — ce n'est pas une manipulation, ne la présente pas "
                "comme telle."
            )
    elif status:
        # #3530 suite — no winner under CONDORCET, but the points block below
        # may still name one: the line scopes its absence to this rule and no
        # longer forbids presenting any winner at all.
        lines.append(
            f"  Calcul (Condorcet) : non concluant ({status}) — aucun gagnant "
            "sous cette règle."
        )
    # #3530 suite — the points block renders whatever the Condorcet status:
    # the engine computes it on every usable profile, and burying it inside
    # the winner branch left 12 measured witnesses off the prompt on the
    # ``no_condorcet_winner`` documents.
    lines.extend(_borda_lines(game, place_check))

    if not lines:
        return (
            "  (aucune lecture stratégique — le stratège n'a rien rendu sur ce "
            "run ; ne produis pas la tienne)"
        )
    return "\n".join(lines)


def _format_corpus_echo_block(refs: List[Dict[str, Any]]) -> str:
    """#3548 — render the corpus reader's finding: the same claim, elsewhere.

    One line per recorded match, grounding without text: the OTHER
    document's OPAQUE id, the measured position of the passage and the
    similarity score — never the passage itself (the record is offsets-only
    by construction, ask 7; this renderer could not print text it does not
    hold). Labelled CALCULÉE like the governance engine's lines: a
    similarity the retrieval measured, not a reading the model made. An
    empty or malformed record renders nothing — the echo is absent, never
    invented (honest absence).

    #3900: only a ref that carries ``verified: True`` renders. A score above
    the bar is a topic neighbour, not the same claim: on the c23a states
    (R1269, free read on the seat's real embedding route), 5 of the 7
    documents with a match above the bar got a passage that does not make
    their claim, and invented generic political sentences scored as high as
    the true matches. The sentence below says « la même thèse »; it is
    printed only once a precision stage has said so. That stage is
    ``services/corpus_match_verifier.py`` (one model check per candidate):
    it writes ``verified`` true for its closed verdict ``same_claim`` and
    for no other outcome, so a candidate left ``unverified``, ``no_route``
    or ``refused`` stays in the state and Act I says nothing about it.
    """
    lines: List[str] = []
    for ref in refs or []:
        if not isinstance(ref, dict):
            continue
        if ref.get("verified") is not True:
            continue
        doc = str(ref.get("document_id") or "").strip()
        start, end = ref.get("start"), ref.get("end")
        score = ref.get("score")
        if (
            not doc
            or isinstance(start, bool)
            or isinstance(end, bool)
            or not isinstance(start, int)
            or not isinstance(end, int)
            or end <= start
            or not isinstance(score, (int, float))
            or isinstance(score, bool)
        ):
            continue
        shown = f"{float(score):.2f}".replace(".", ",")
        lines.append(
            f"  La même thèse figure déjà dans un autre document du corpus : "
            f"{doc}, passage en position {start}-{end}, similarité {shown} "
            f"(mesurée par recherche sémantique — le corpus, pas ce texte)."
        )
    return "\n".join(lines)


def _derive_genre(
    state: Any, arena_record: ArenaRecord | None = None
) -> Tuple[str, str]:
    """Derive the discourse genre (the concrete discursive domain) from the state.

    The arena is preferred over the register because the taxonomy
    ``common_contexts`` encode *domains* (politique, marketing, scientifique…),
    not Aristotelian registers (délibératif, polémique) — a register alone never
    narrows the expected spectrum. The register is still surfaced separately in
    the framing (``evidence.rhetorical_register`` → stakes_block), so no signal
    is lost. #3073: the arena is read from the shared record — the genre then
    follows the same container both acts quote (a documented arena beats an
    inferred one instead of the reverse). A caller that already holds the
    record (``build_act1_evidence``) passes it; ``build_arena_record`` stays
    the default so direct calls see the same resolution. Returns
    (genre_lowercased, source_label); unknown → (``_GENRE_UNKNOWN``, "").
    """
    arena_record = arena_record or build_arena_record(state)
    if arena_record.value:
        return arena_record.value.lower(), arena_record.source_key
    stakes = getattr(state, "stakes_and_stakeholders", {}) or {}
    if isinstance(stakes, dict):
        register = str(stakes.get("rhetorical_register", "") or "").strip()
        if register:
            return register.lower(), "rhetorical_register"
    metadata = getattr(state, "source_metadata", {}) or {}
    if isinstance(metadata, dict):
        # #3073 — pas de clé « arena » ici : le record l'a déjà consommée, et
        # un « arena: unknown » ne doit pas devenir un genre.
        for key in ("genre", "register", "type", "context"):
            val = str(metadata.get(key, "") or "").strip()
            if val:
                return val.lower(), f"source_metadata.{key}"
    return _GENRE_UNKNOWN, ""


def _derive_expected_spectrum(
    families: List[Dict[str, Any]], genre: str
) -> Tuple[List[ExpectedFamily], bool]:
    """Derive the expected spectrum by matching genre → ``common_contexts``.

    A family is expected when its ``common_contexts`` contains the genre (or the
    genre contains a context — bidirectional substring, FR). When the genre is
    unknown, returns the FULL taxonomy (general watch-list) with
    ``spectrum_general=True`` (honest: "genre non renseigné — spectre général").
    """
    if not families:
        return [], False
    if genre == _GENRE_UNKNOWN or not genre:
        # General watch-list: all families, sorted by severity (most severe
        # first) so the framing foregrounds the highest-stakes watch.
        ordered = sorted(families, key=lambda f: f["severity_weight"], reverse=True)
        return [
            ExpectedFamily(
                family_id=f["family"],
                name_fr=f["name_fr"],
                matched_contexts=[],
                severity_weight=f["severity_weight"],
            )
            for f in ordered
        ], True
    matches: List[ExpectedFamily] = []
    for f in families:
        contexts = f["common_contexts"]
        hit = [c for c in contexts if c and (c in genre or genre in c)]
        if hit:
            matches.append(
                ExpectedFamily(
                    family_id=f["family"],
                    name_fr=f["name_fr"],
                    matched_contexts=hit,
                    severity_weight=f["severity_weight"],
                )
            )
    # If the genre matched nothing, fall back to the general watch-list
    # (honest: the genre is too specific to narrow the spectrum).
    if not matches:
        ordered = sorted(families, key=lambda f: f["severity_weight"], reverse=True)
        return [
            ExpectedFamily(
                family_id=f["family"],
                name_fr=f["name_fr"],
                matched_contexts=[],
                severity_weight=f["severity_weight"],
            )
            for f in ordered
        ], True
    matches.sort(key=lambda m: m.severity_weight, reverse=True)
    return matches, False


def build_act1_evidence(state: Any) -> Act1Evidence:
    """Build the deterministic Acte I framing evidence from a shared state.

    No LLM, no JVM — pure state + taxonomy extraction. Privacy: corpus-derived
    fields (stakes, stakeholders) are truncated; metadata stays opaque.
    """
    metadata = getattr(state, "source_metadata", {}) or {}
    if not isinstance(metadata, dict):
        metadata = {}
    # #3311 — reader labels, never the raw keys: see ``reader_metadata_view``.
    metadata_view = reader_metadata_view(metadata)

    stakes_obj = getattr(state, "stakes_and_stakeholders", {}) or {}
    has_stakes = isinstance(stakes_obj, dict) and bool(
        stakes_obj.get("stakes") or stakes_obj.get("stakeholders")
    )
    # #3989 — the confrontation runs ONCE here: the record the acts state is
    # built from the same check (the arena's record carries it too).
    place_check = confront_state_places(state)
    register = ""
    stakes_list: List[str] = []
    stakeholders: List[StakeholderInfo] = []
    if isinstance(stakes_obj, dict):
        register = str(stakes_obj.get("rhetorical_register", "") or "").strip()
        for s in stakes_obj.get("stakes", []) or []:
            if isinstance(s, dict):
                desc = s.get("description") or s.get("stake_type") or ""
                if desc:
                    stakes_list.append(_truncate(desc, _STAKE_CAP))
            elif isinstance(s, str) and s:
                stakes_list.append(_truncate(s, _STAKE_CAP))
        # #3154 — read the keys the producer writes. The stakes extractor's
        # EXTRACTION_PROMPT asks for ``name`` / ``role`` / ``stance`` /
        # ``evidence_indices`` and nothing else; ``interest`` stay supported as
        # the optional detail of an older record, never as the party's label.
        # #3989 — the list the acts read passes through the check: a place the
        # document contradicts leaves the audience's name.
        for sh in confronted_stakeholders(stakes_obj, place_check):
            if isinstance(sh, dict):
                name = str(sh.get("name") or "").strip()
                role = str(sh.get("role") or "").strip()
                stance = str(sh.get("stance") or "").strip()
                interest = (
                    sh.get("interest") or sh.get("description") or sh.get("stake") or ""
                )
                if name or role or stance or interest:
                    stakeholders.append(
                        StakeholderInfo(
                            name=_truncate(name, _STAKEHOLDER_CAP),
                            role=_truncate(role, _STAKEHOLDER_CAP),
                            stance=_truncate(stance, _STAKEHOLDER_CAP),
                            detail=_truncate(interest, _STAKEHOLDER_CAP),
                        )
                    )

    # #3073 — one record per build: the evidence's ``arena`` and the genre
    # derivation read the SAME resolution (a second build_arena_record call
    # here recomputed a pure function for nothing — cross-review cosmetic).
    arena_record = build_arena_record(state)
    genre, genre_source = _derive_genre(state, arena_record)
    # #3082 — same share for the speaker: one resolution, read by every act.
    speaker_record = build_speaker_record(state)
    families = _load_families()
    spectrum_available = bool(families)
    expected_spectrum, spectrum_general = _derive_expected_spectrum(families, genre)

    args = getattr(state, "identified_arguments", {}) or {}
    arg_count = len(args) if isinstance(args, dict) else 0
    # #2850 slice A — the count now says TWO figures, not one sum: the two
    # producers under one key were invisible, and "94 extraits" read as one
    # extraction (#2848's opening finding). Attribution comes from the
    # provenance side-table; units without a producer entry count in neither
    # figure (the sum can be < arg_count — that gap is the pre-provenance
    # population, stated by not guessing it).
    provenance = getattr(state, "argument_provenance", {}) or {}
    arg_count_llm = sum(
        1 for p in provenance.values() if p.get("producer") == "llm_extract"
    )
    arg_count_heuristic = sum(
        1 for p in provenance.values() if p.get("producer") == "kb_heuristic"
    )

    virtuous_mode = detect_virtuous_mode(state)

    # #3159 (R1108) — the stakes the RECORD holds, read off its own list. One
    # reader, two callers (#3200 re-renders the passage at assembly).
    stakes_count = record_stakes_count(state)

    return Act1Evidence(
        metadata=metadata_view,
        genre=genre,
        genre_source=genre_source,
        stakes=stakes_list,
        rhetorical_register=register,
        has_stakes=has_stakes,
        arena=arena_record,
        speaker=speaker_record,
        expected_spectrum=expected_spectrum,
        spectrum_general=spectrum_general,
        spectrum_available=spectrum_available,
        stakeholders=stakeholders,
        arg_count=arg_count,
        arg_count_llm=arg_count_llm,
        arg_count_heuristic=arg_count_heuristic,
        analysis_coverage=dict(getattr(state, "analysis_coverage", {}) or {}),
        stakes_count=stakes_count,
        # #2850 lot 8 — pre-built clause: one producer, one sentence across
        # the prompt, the graft and the assembly-time refresh.
        extraction_reading=extraction_reading_clause(state),
        virtuous_mode=virtuous_mode,
        deanonymized=bool(getattr(state, "deanonymized", True)),
        # #3377 — the two persona reads, taken as they are. Never merged into
        # the text-derived fields above: a model's deduction and the record's
        # reading keep separate containers, and the prompt labels them apart.
        # #3989 — the strategic read passes through the check: the audience's
        # player and the prose that dated the speech to the wrong address
        # carry the document's place.
        historical_context=dict(getattr(state, "historical_context", {}) or {}),
        strategic_read=dict(
            confronted_strategic_read(
                getattr(state, "strategic_read", {}) or {}, place_check
            )
            or {}
        ),
        # #3548 — the corpus reader's offsets-only record, read as it is.
        # ``list(...)`` copies: the evidence never aliases the state's list.
        semantic_index_refs=list(getattr(state, "semantic_index_refs", None) or []),
        # #3989 — the confrontation's record, for the strategic block below.
        arena_place_check=place_check,
    )


# --- the conducted prompt (spec §4 weaving rule, no template) ----------------

_OPAQUE_ID_DIRECTIVE = (
    "DISCIPLINE D'IDENTIFIANTS OPAQUES (FB-34) — OBLIGATOIRE :\n"
    "- Désigne le locuteur, l'arène, l'époque par des IDs opaques (Speaker_A,\n"
    "  era_A, State_Q…), JAMAIS par un nom réel, une date réelle ou un lieu.\n"
    "- Ne reproduis JAMAIS de passage verbatim du texte source : paraphrase le\n"
    "  cadre en une phrase qui dit quelque chose.\n"
    "- Les familles de sophismes (autorité, peur, généralisation…) sont des\n"
    "  constantes de taxonomie : tu peux les nommer comme ancrage."
)

_WEAVING_RULE = (
    "RÈGLE DE TISSAGE (spec §4) — le contrat anti-énumération :\n"
    "- L'Acte I est le SEUL acte qui peut ANTICIPER (spec §1.1) : tu dis ce\n"
    "  qu'un auditeur averti doit guetter, avant toute détection.\n"
    "- CHAQUE famille du spectre attendu doit être ancrée : dis POURQUOI elle\n"
    "  est attendue pour CE genre de discours (le contexte qui la rend probable).\n"
    "- INTERDIT : une ligne « nom + score isolé », ex. « ad verecundiam (0.8) ».\n"
    "  Ne produis JAMAIS de score entre parenthèses isolé. Le spectre est une\n"
    "  anticipation, pas un tableau de scores.\n"
    "- INTERDIT : numéroter en « Sophisme 1: » / « Argument 2: ». Rédige des\n"
    "  paragraphes thématiques en prose."
)

_FAIL_LOUD_INSTRUCTION = (
    "HONNÊTETÉ (anti-pendule #1019/#369) :\n"
    "- Si une métadonnée manque, DIS-LE explicitement (« registre non renseigné »),\n"
    "  ne l'invente JAMAIS.\n"
    "- Le spectre est soit dérivé du genre, soit général (genre inconnu) — la\n"
    "  note ci-dessous dit lequel. Ne prétends pas une dérivation que tu n'as pas."
)


def coverage_range_sentence(
    coverage_map: Dict[str, Dict[str, int]],
    stakes_count: int = 0,
    extraction_reading: str = "",
) -> str:
    """The coverage range, computed here so the writer only has to copy it (#3159).

    ``k`` is read over the phases that counted *examined* units; the anchor
    census is a located-unit count and the stakes axis is counted apart (it is
    not an analysis phase — R1107 doc_B: phases at 6..15, stakes at 30, and the
    writer said « from 8 to 10 »). One single k across the phases yields one
    figure, never a degenerate range.

    #3159 R1108 — the stakes clause carries BOTH figures with their units:
    ``stakes.k`` is how many units the stakes extractor READ (30 on doc_B),
    while the record's stakes list held 6. The old clause (« Les enjeux,
    comptés à part : 30 ») gave a bare number; the writer read it as thirty
    stakes and the render said « L'extracteur dégage trente enjeux », a figure
    the record contradicts by five. ``stakes_count`` is the record's list
    length — zero means the record names none and no count is said.

    #3293 — ``governance_vote`` is excluded too, for the same reason as
    ``stakes``: the sentence says what each module SELECTED, and the vote
    consumed the quality phase's population instead of selecting one.
    """
    figures = {
        phase: fig
        for phase, fig in coverage_map.items()
        if isinstance(fig, dict) and "k" in fig
        # #3293 — ``governance_vote`` joins ``stakes`` in the exclusions: this
        # sentence reports what each MODULE SELECTED (« selon les modules »),
        # while the vote CONSUMES the quality phase's population. Its k is not
        # a selection, so letting it move the min..max would change the Act I
        # sentence on every run where governance is derivable. The key stays in
        # the per-key coverage list, named for what it is.
        and phase not in ("anchor_census", "stakes", "governance_vote")
    }
    ks = [int(fig["k"]) for fig in figures.values() if isinstance(fig.get("k"), int)]
    if not ks:
        return ""
    lo, hi = min(ks), max(ks)
    if lo == hi:
        sentence = f"Couverture : {accord(lo, 'unité', 'unités')} dans chaque module qui a rendu un compte."
    else:
        sentence = f"Couverture : de {lo} à {hi} unités selon les modules."
    stakes = coverage_map.get("stakes")
    if isinstance(stakes, dict) and isinstance(stakes.get("k"), int):
        sentence += (
            " Les enjeux sont comptés à part : l'extracteur d'enjeux a lu "
            f"{accord(stakes['k'], 'unité', 'unités')}"
        )
        if stakes_count > 0:
            sentence += (
                f", et le registre en nomme "
                f"{accord(stakes_count, 'enjeu', 'enjeux')}"
            )
        sentence += "."
    # #2850 lot 8 — the extraction's own bound, pre-built by
    # :func:`extraction_reading_clause` (counts from the reading record).
    # Appended here so every caller — prompt, graft, assembly-time refresh —
    # speaks the ONE sentence, never three variants a writer could diverge on.
    sentence += extraction_reading
    return sentence


#: A woven range over unit counts — « de 6 à 10 unités », « entre 6 et 15
#: unités », « 6 à 15 unités ». A range is the one coverage figure the writer
#: can only DERIVE (the state holds per-phase k's, never a range), and it is
#: the figure the R1108 render got wrong. French only — the acts speak French.
_COVERAGE_RANGE_RE = re.compile(
    r"\b\d+\s*(?:à|et|–|-)\s*\d+\s+unités?\b", re.IGNORECASE
)

#: Sentence AND line boundaries: a markdown heading carries no terminal
#: punctuation, so a sentence-only split would glue « ### La couverture » onto
#: the paragraph under it and the removal would take the heading with it.
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")


#: The same range AS PROSE WRITES IT, « de 6 à 10 unités » included: withdrawing
#: the figures must not leave the preposition that introduced them (#3310).
_COVERAGE_RANGE_WITH_DE_RE = re.compile(
    r"\bde\s+\d+\s*(?:à|et|–|-)\s*\d+\s+unités?\b", re.IGNORECASE
)

#: The number-free form of a coverage range. « une partie des unités » keeps
#: the direction of the woven claim without restating a figure the pipeline
#: owns (#3310).
_COVERAGE_FREE_PHRASE = "une partie des unités"


def _number_free_coverage_range(sentence: str) -> Optional[str]:
    """The range withdrawn from a sentence, its preposition with it (#3310).

    ``None`` when the sentence carries no range this module knows — the caller
    then falls back to removing the sentence whole.
    """
    rewritten = _COVERAGE_RANGE_WITH_DE_RE.sub(_COVERAGE_FREE_PHRASE, sentence)
    if rewritten == sentence:
        rewritten = _COVERAGE_RANGE_RE.sub(_COVERAGE_FREE_PHRASE, sentence)
    return None if rewritten == sentence else rewritten


def restated_coverage_range_sentences(text: str) -> List[str]:
    """The woven sentences that restate the coverage range (#3159, R1108).

    The range is said by the pipeline's sentence only. #3175 wrote that
    sentence into the prompt and told the writer to copy it verbatim; the very
    next render said « de 6 à 10 unités » over a record at 6..15. An
    instruction the writer can ignore is not a guarantee — so the caller
    removes these sentences (same enforcement shape as #3134/#1605: the
    pipeline's line replaces the woven one, the event is logged, never a
    reader note).
    """
    caught: List[str] = []
    for sentence in _SENTENCE_SPLIT_RE.split(text or ""):
        sentence = sentence.strip()
        if sentence and _COVERAGE_RANGE_RE.search(sentence):
            caught.append(sentence)
    return caught


def act1_restated_sentences(text: str) -> List[str]:
    """Act I's TWO bound grammars, caught together (#2850 lot 8).

    The coverage range (#3159) is the act's own figure; since lot 8 the
    coverage sentence also carries the extraction's char bound (« X des Y
    caractères en N fenêtres »), so a woven restatement of THAT bound is
    caught by the record's own detector — imported, not re-written locally:
    two grammars caught, one mechanism.
    """
    caught = restated_coverage_range_sentences(text)
    caught += [s for s in restated_bound_sentences(text) if s not in caught]
    return caught


def _number_free_act1(sentence: str) -> Optional[str]:
    """Withdraw either grammar's figures, keeping the sentence (#3310 shape).

    The coverage range first (the act's own form), then the record's
    char-bound form — the same ``_number_free_bound`` the other two acts use
    by default, so « 9000 des 56430 caractères » becomes « une partie du
    texte » exactly as it would in Act II.
    """
    return _number_free_coverage_range(sentence) or _number_free_bound(sentence)


#: Reader-facing heading of the grafted coverage line, #3159. Same shape as
#: ``reading_record.READER_BOUNDS_HEADING``: the provenance is part of the
#: heading, so the reader knows the figures are the pipeline's, not the prose's.
#: #3225 — the issue number left the heading: the reader surface carries no
#: issue number, and the writer copies prompt tokens.
COVERAGE_HEADING = "Couverture de l'analyse (chiffres du pipeline)"


def format_coverage_passage(sentence: str) -> str:
    """The coverage passage the act grafts after its prose — record only.

    Empty when the state carries no coverage map: no figure → no sentence,
    never a fabricated range (the rule's absent case, as in #3134).
    """
    if not (sentence or "").strip():
        return ""
    return f"**{COVERAGE_HEADING}**\n{sentence.strip()}"


def insert_coverage_passage(narrative: str, passage: str) -> str:
    """Graft the passage after the prose, BEFORE the closing question (#3159).

    Act I closes on its ``QUESTION INTERPRÉTATIVE`` line — the prompt asks for
    it as the LAST line and Act III binds its response beat to it — so the
    passage goes just above it. No marker: the passage closes the act.
    """
    if not passage:
        return narrative
    matches = list(_QUESTION_LINE_RE.finditer(narrative or ""))
    if not matches:
        return (narrative or "").rstrip() + "\n\n" + passage
    start = matches[-1].start()
    head = (narrative or "")[:start].rstrip()
    tail = (narrative or "")[start:].strip()
    return f"{head}\n\n{passage}\n\n{tail}"


def _state_field(state: Any, key: str) -> Any:
    """Read one field off a state object or a plain dict (both shapes reach us)."""
    if isinstance(state, dict):
        return state.get(key)
    return getattr(state, key, None)


def record_stakes_count(state: Any) -> int:
    """How many stakes the record holds (#3159), read off its own list.

    Single reader for the two callers that need the figure: Act I's evidence
    (the prompt's stakes clause) and the assembly-time re-render (#3200). The
    described entries drop records whose text is unusable, so counting the
    description list would undercount the record.
    """
    stakes_obj = _state_field(state, "stakes_and_stakeholders")
    records = stakes_obj.get("stakes") if isinstance(stakes_obj, dict) else None
    return len(records) if isinstance(records, list) else 0


def extraction_reading_clause(state: Any) -> str:
    """#2850 lot 8 — what the extraction's k stratified windows read, in counts.

    Read from the record's own ``fact_extraction`` entry (the ``windows`` /
    ``chars_read`` extras), never recomputed. The clause exists only when the
    record says SEVERAL windows AND a partial union: a one-window read keeps
    the sentence as it was, and a union that covered the document says whole,
    never a partial bound. Empty clause → nothing appended — the absent case
    forbids invention, same as every record-driven sentence here.
    """
    table = _state_field(state, "reading_window_status")
    entry = table.get("fact_extraction") if isinstance(table, dict) else None
    if not isinstance(entry, dict):
        return ""
    windows = int(entry.get("windows", 0) or 0)
    chars_read = int(entry.get("chars_read", 0) or 0)
    source_chars = len(_state_field(state, "raw_text") or "")
    if windows <= 1 or chars_read <= 0 or source_chars <= 0:
        return ""
    if chars_read >= source_chars:
        return ""
    return (
        f" L'extraction LLM a lu {chars_read} des {source_chars} caractères "
        f"({accord(windows, 'fenêtre')})."
    )


def refresh_coverage_passage(narrative: str, state: Any) -> str:
    """Re-graft the coverage passage from the FINAL coverage map (#3200).

    Act I grafts this passage when it runs, and it runs at DAG level 5
    (``workflows.build_spectacular_workflow``) while most phases that record
    coverage — ``fol``/``pl``/``quality`` at level 3, ``counter`` at 4,
    ``debate`` at 6, ``deep_synthesis`` and ``governance`` at 7 — run later.
    The sentence claims « selon les modules » about the WHOLE analysis, so its
    figures are only true of the finished run: R1109 rendered « de 6 à 10 »
    while the final map held ``synthesis_args`` / ``synthesis_fallacies`` at
    15 (6..15).

    The repair is a placement, not a rule: the passage is recomputed HERE, at
    the single assembly point, from the state the report is rendered from —
    the same map the report's reading record shows. The passage is replaced,
    never dropped; an act that carries none gets one, and a state with no
    coverage map leaves the act untouched (no figure → no sentence, the #3159
    absent case). When the map is unchanged since Act I the two sentences are
    identical, so the output is byte-equal to the original.
    """
    if not (narrative or "").strip():
        return narrative
    coverage_map = _state_field(state, "analysis_coverage")
    if not isinstance(coverage_map, dict):
        return narrative
    sentence = coverage_range_sentence(
        coverage_map,
        record_stakes_count(state),
        extraction_reading_clause(state),
    )
    if not sentence:
        return narrative
    lines = narrative.split("\n")
    # #3393 — the FIRST occurrence becomes the fresh sentence, and every
    # LATER one is deleted with its paragraph. The writer sometimes copies
    # the section the prompt names (:1040) into its own prose, truncated —
    # on the panel the reader then read the section twice, the second copy
    # cut short. One section, said once, at its first position: a render
    # that carries a single occurrence renders exactly as before.
    out: List[str] = []
    replaced = False
    index = 0
    while index < len(lines):
        if COVERAGE_HEADING in lines[index]:
            end = index + 1
            while end < len(lines) and lines[end].strip():
                end += 1
            if not replaced:
                out.extend([f"**{COVERAGE_HEADING}**", sentence.strip()])
                replaced = True
            index = end
        else:
            out.append(lines[index])
            index += 1
    if replaced:
        return "\n".join(out)
    return insert_coverage_passage(narrative, format_coverage_passage(sentence))


def _strip_coverage_blocks(narrative: str, keep_first: bool) -> str:
    """Delete coverage blocks from an act's text, keeping the first optionally.

    Same paragraph-span rule as the #3393 dedup: a block is its heading line
    plus the non-empty lines that follow it.
    """
    if COVERAGE_HEADING not in (narrative or ""):
        return narrative
    lines = (narrative or "").split("\n")
    out: List[str] = []
    kept = False
    index = 0
    while index < len(lines):
        if COVERAGE_HEADING in lines[index]:
            end = index + 1
            while end < len(lines) and lines[end].strip():
                end += 1
            if keep_first and not kept:
                out.extend(lines[index:end])
                kept = True
            index = end
        else:
            out.append(lines[index])
            index += 1
    return "\n".join(out)


def dedupe_coverage_passage_across_acts(
    act1: str, act2: str, act3: str
) -> Tuple[str, str, str]:
    """#3394 cycle 2 — the coverage section prints ONCE in the full text.

    The #3393 dedup runs on Act I alone; the cycle-2 census measured the
    writer copying the section into Acts II and III too — the full text then
    carried it up to three times, each copy competing with the refreshed
    one. Called at the single assembly point (``pipeline_adapter``) where
    all three acts are in hand:

    - Act I's block (refreshed by ``refresh_coverage_passage``) is canonical
      when present; every later act's copy is stripped;
    - with no Act I block (degraded run, or no coverage map and no copy),
      the FIRST block across II → III stays and every other is stripped.

    No insertion, no rewrite: what stays is the writer's own placement,
    untouched — only the repeats go.
    """
    if act1 and COVERAGE_HEADING in act1:
        return (
            act1,
            _strip_coverage_blocks(act2, keep_first=False),
            _strip_coverage_blocks(act3, keep_first=False),
        )
    if act2 and COVERAGE_HEADING in act2:
        return (
            act1,
            _strip_coverage_blocks(act2, keep_first=True),
            _strip_coverage_blocks(act3, keep_first=False),
        )
    return act1, act2, _strip_coverage_blocks(act3, keep_first=True)


def build_act1_prompt(evidence: Act1Evidence) -> str:
    """Build the §4-compliant LLM-conducted prompt for the Acte I framing.

    The prompt varies with the evidence (hence with the corpus) — it is not a
    static template (#1108/#405).
    """
    # --- Mode vertueux (spec §5) — anticipation qui ne se concrétise pas ---
    vm = evidence.virtuous_mode
    is_virtuous = vm is not None and vm.is_virtuous
    if is_virtuous:
        virtuous_section = (
            "MODE VIRTUEUX (spec §5) — ANTICIPATION QUI NE DÉRAPE PAS :\n"
            "Ce texte est caractérisé comme vertueux par le pipeline (zéro\n"
            "sophisme localisé + vertus mesurées). Le spectre ci-dessous reste ce\n"
            "qu'un auditeur averti GUILLETAIT pour ce genre — mais le texte ne\n"
            "dérape pas : l'anticipation ne s'est pas concrétisée. Cadre donc le\n"
            "spectre comme « ce qui aurait pu déraper et ne dérape pas », en\n"
            "honnêteté avec ce qui tient (vertus, robustesse formelle). Ne\n"
            "fabrique JAMAIS de sophisme pour valider l'attente.\n"
            f"Dérivation du flag : {vm.reasoning if vm is not None else ''}\n\n"
        )
        spectrum_coda = (
            " Sur un texte vertueux, ces familles sont l'attente NON concrétisée "
            "— dis ce qui aurait pu déraper et ne dérape pas."
        )
    else:
        virtuous_section = ""
        spectrum_coda = ""

    # --- Le texte (metadata) ---
    if evidence.metadata:
        meta_block = "\n".join(f"  - {k} : {v}" for k, v in evidence.metadata.items())
    else:
        meta_block = (
            "  (aucune métadonnée renseignée — contexte limité au texte analysé)"
        )

    # --- Les enjeux ---
    if evidence.has_stakes:
        stakes_lines = [f"  - {_truncate(s, _STAKE_CAP)}" for s in evidence.stakes] or [
            "  - (enjeux présents mais non décrits)"
        ]
        stakes_block = "\n".join(stakes_lines)
        if evidence.rhetorical_register:
            stakes_block += f"\n  Registre rhétorique : {evidence.rhetorical_register}"
    else:
        stakes_block = "  (enjeux non extraits — cadrage limité au microscope interne)"
    # #3073 — l'arène est l'enregistrement partagé des deux actes : elle se
    # rend ICI avec sa provenance, hors du conditionnel `has_stakes` (une
    # arène peut être renseignée quand les enjeux ne le sont pas), et l'Acte
    # III en cite la même ligne. Une seule ligne, un seul formateur.
    stakes_block += f"\n  {format_arena_line(evidence.arena)}"
    # #3082 — le locuteur, même partage : la même ligne que celle des Actes
    # II et III, rendue hors du conditionnel `has_stakes` pour les mêmes
    # raisons (un locuteur documenté n'est pas un enjeu extrait).
    stakes_block += f"\n  {format_speaker_line(evidence.speaker)}"

    # --- Spectre attendu (derived) ---
    if not evidence.spectrum_available:
        spectrum_block = (
            "  (taxonomie non chargée — spectre anticipé indisponible ; lire "
            "l'Acte II sans filet d'attente)"
        )
        spectrum_note = "Spectre : INDISPONIBLE (taxonomie non chargée)."
    elif evidence.spectrum_general:
        spectrum_block = "\n".join(
            # #3394 — the severity weight arrives on its [0, 1] scale with
            # its direction: « 0,8 sur 1,0 — plus haut = plus grave ». The
            # general spectrum's own note already names the ordering; the
            # number now says what it is an ordering BY.
            f"  - {f.name_fr} (sévérité {score_with_scale(f.severity_weight, 1.0, decimals=1, direction='plus haut = plus grave')})"
            for f in evidence.expected_spectrum
        )
        spectrum_note = (
            "Spectre : GÉNÉRAL (genre non renseigné → toutes les familles, "
            "ordre de sévérité). Dis-le honnêtement : on ne sait pas quel "
            "genre c'est, donc on guette large."
        )
    else:
        spectrum_block = "\n".join(
            f"  - {f.name_fr} — {accord(len(f.matched_contexts), 'contexte attendu', 'contextes attendus')} : "
            f"{', '.join(f.matched_contexts)}"
            for f in evidence.expected_spectrum
        )
        # #3311 — the writer reads the provenance CLASS (enregistrée vs
        # inférée), never the internal field path « source_metadata.genre »
        # that used to ride beside it.
        source_label = (
            "métadonnée enregistrée"
            if evidence.genre_source.startswith("source_metadata")
            else "inférée du texte"
        )
        spectrum_note = (
            f"Spectre : DÉRIVÉ du genre « {evidence.genre} » "
            f"(source : {source_label}). Ces familles sont attendues POUR CE "
            f"genre — ancre chacune sur le contexte qui la rend probable."
        )

    # --- Game-theoretic ---
    # #3154 — the line says who the party is (name), what it is in this
    # discourse (role) and where it stands (stance): ``- <name> (role, stance)``.
    # The old line printed the role alone, so nine distinct parties read as
    # five identical ``opponent`` entries. A record with no name keeps the
    # ``role : detail`` shape it had (the detail, when present, stays after
    # the colon).
    if evidence.stakeholders:
        gt_block = "\n".join(
            _format_stakeholder_line(sh) for sh in evidence.stakeholders
        )
    else:
        gt_block = "  (parties engagées non extraites — cadrage stratégique limité)"
    # #2850 slice A — the inventory says the TWO figures when provenance
    # exists (a by LLM extraction, b by heuristic reading), and carries the
    # coverage sentence ONCE for the whole Acts: each selecting phase's k/N
    # over its bands. No provenance → the single figure, as before.
    if evidence.arg_count_llm or evidence.arg_count_heuristic:
        gt_note = (
            f"Inventaire argumentatif : "
            f"{accord(evidence.arg_count, 'argument extrait', 'arguments extraits')} "
            f"({evidence.arg_count_llm} par extraction LLM, "
            f"{evidence.arg_count_heuristic} par lecture heuristique du texte)."
        )
    else:
        gt_note = (
            f"Inventaire argumentatif : "
            f"{accord(evidence.arg_count, 'argument extrait', 'arguments extraits')}."
        )
    coverage_map = evidence.analysis_coverage
    if coverage_map:
        # Review #2887: the bands are FIXED TEXT positions (thirds of the
        # source), so "1/3 tiers du texte" says head-bound, and the span —
        # the exact (start, end) fraction the selected units occupy — is
        # what a thin spread cannot saturate. No span key = no selected unit
        # carried an offset: the sentence lends no extent it cannot ground.
        def _coverage_fig(phase: str, fig: Any) -> str:
            # #3393 — the phase reaches the writer (and the render, which
            # copies the prompt's parenthesis) under its READER label: a
            # state key here is internal vocabulary on the reader surface
            # (#3311's class, this block's instance — the gate WARNed about
            # each of them on 9 of 9 renders). The table's fallback keeps an
            # unmapped key traceable rather than dropping the module.
            part = f"{SITE_LABELS_FR.get(phase, phase)} : {fig['k']}/{fig['N']} unités"
            # #2973 — une phase sans bandes (le recensement des ancres,
            # anchor_census) n'emprunte pas de tiers de texte : bands_total
            # à 0 dit « pas de concept de bandes ici », pas « 0 bandes
            # couvertes sur 0 ».
            if fig.get("bands_total"):
                part += f", {fig['bands_covered']}/{fig['bands_total']} tiers du texte"
            if "span_start" in fig and "span_end" in fig:
                # French prose reads a comma decimal (« 0,05 »), Python
                # formats a dot — translate at the render, the state keeps
                # the float.
                part += (
                    f", couvrant {fig['span_start']:.2f} à "
                    f"{fig['span_end']:.2f} du texte"
                ).replace(".", ",")
            return part

        # #2979 review (ai-01, R1072): the anchor census counts units LOCATED
        # in the text, not units EXAMINED by a phase. Left in the coverage
        # parenthesis it reads as one more analysis — the « localisée ≠
        # examinée » confusion #2966 removed from Act II (84 units « qui
        # tiennent » against 10 examined). It leaves the list and gets its
        # own clause, worded as anchoring.
        coverage_parts = [
            _coverage_fig(phase, fig)
            for phase, fig in sorted(coverage_map.items())
            if phase != "anchor_census" and isinstance(fig, dict) and "k" in fig
        ]
        anchor_fig = coverage_map.get("anchor_census")
        if isinstance(anchor_fig, dict) and "k" in anchor_fig:
            located = anchor_fig["k"]
            total = anchor_fig["N"]
            clause = f" Ancrage dans le texte : {located}/{total} unités localisées"
            missing = total - located
            if missing > 0:
                clause += f" ({missing} sans position, lecture heuristique)"
            gt_note += clause + "."
        if coverage_parts:
            gt_note += " Couverture de l'analyse (" + " ; ".join(coverage_parts) + ")."
            # #3159 — the range used to be DERIVED BY THE WRITER from the
            # per-phase list, and it contradicted the list it summarised:
            # R1107 doc_B carried phases at 6..15 (stakes 30 apart) and the
            # render said « from 8 to 10 units ». A summary the writer can
            # recompute is a summary it can get wrong; the producer writes it.
            # #3159 R1108 — writing it was not enough: told to copy it verbatim,
            # the next render said « de 6 à 10 unités ». The passage below is
            # now GRAFTED after the prose by the producer, and the woven range
            # is removed, so the writer is asked to restate none of it.
            range_sentence = coverage_range_sentence(
                coverage_map, evidence.stakes_count, evidence.extraction_reading
            )
            if range_sentence:
                gt_note += (
                    " "
                    + range_sentence
                    + f" (chiffres du pipeline — rendus sous « {COVERAGE_HEADING} » "
                    "après ta prose : ne les reformule pas.)"
                )

    opaque_block = f"{_OPAQUE_ID_DIRECTIVE}\n\n" if not evidence.deanonymized else ""

    # #3377 — the two persona reads. Titled as MODEL KNOWLEDGE at the point of
    # use: a reader of the prompt (and, through the render, of the report) must
    # never mistake them for what the text says.
    historical_block = _format_historical_block(evidence.historical_context)
    # #3989 — the block is rendered through the confrontation's record: no
    # place the document contradicts reaches the prompt, not in the players'
    # names nor in the engine's lines.
    strategic_block = _format_strategic_block(
        evidence.strategic_read, evidence.arena_place_check
    )
    # #3548 — the corpus echo: present only when the reader measured a match.
    corpus_block = _format_corpus_echo_block(evidence.semantic_index_refs)
    corpus_section = (
        f"[ÉCHO DU CORPUS — similarité CALCULÉE par recherche sémantique sur "
        f"le corpus chiffré (#3548) ; ni une lecture du texte, ni un savoir "
        f"du modèle]\n{corpus_block}\n\n"
        if corpus_block
        else ""
    )

    return (
        "Tu es l'auteur de l'ACTE I d'un rapport de restitution argumentative —\n"
        "la MISE EN SITUATION, tout le cadrage AVANT d'entrer dans le texte pour\n"
        "rendre l'analyse (Acte II) lisible. Quatre battements en prose :\n"
        "1. Le texte (genre, locuteur, canal, contexte) ; 2. Les enjeux (ce qui\n"
        "se joue, pour qui, quelle asymétrie) ; 3. Le spectre des sophismes\n"
        "attendus pour ce genre (anticipation dérivée de la taxonomie) ;\n"
        "4. La lecture stratégique — DÉJÀ DONNÉE ci-dessous : le profil vient du\n"
        "stratège, le gagnant et les pivots du moteur de gouvernance. Tu la\n"
        "REPRENDS et la rends lisible ; tu n'en produis pas une autre.\n\n"
        f"{opaque_block}"
        f"{_WEAVING_RULE}\n\n"
        f"{_FAIL_LOUD_INSTRUCTION}\n\n"
        f"{virtuous_section}"
        # #3073 — le titre étiquetait tout le bloc « vérifié » alors que les
        # enjeux, le registre et l'arène sont des lectures du texte (le
        # rédacteur répétait « vérifiée », comme instruit, et l'Acte III
        # disait l'inverse). Le bloc dit maintenant sa provenance ligne à
        # ligne : « enregistré » = métadonnée, « inféré » = lecture.
        "DONNÉES DU STATE — provenance étiquetée bloc à bloc "
        "(« métadonnée enregistrée » = lue à la source du corpus ; "
        "« inférée du texte » = lecture de modèle, jamais une donnée "
        "vérifiée) :\n\n"
        f"[LE TEXTE — métadonnées enregistrées]\n{meta_block}\n\n"
        f"[SITUATION HISTORIQUE — SAVOIR DU MODÈLE : lectures non vérifiées "
        f"contre le texte, à ne jamais présenter comme son contenu (#3377, "
        f"#3461)]\n{historical_block}\n\n"
        f"[LES ENJEUX — inférés du texte par l'extracteur (jamais « vérifiés »)]\n{stakes_block}\n\n"
        f"[SPECTRE ATTENDU — dérivation taxonomie]\n{spectrum_note}{spectrum_coda}\n"
        f"{spectrum_block}\n\n"
        f"[LECTURE STRATÉGIQUE — profil et calcul = état (#3377) ; chaque "
        f"partie dit SA provenance : « le texte dit » = citation vérifiée "
        f"contre le document, « savoir du modèle » = lecture sans citation, "
        f"que le texte n'a pas vérifiée, « sans rapport » = citation "
        f"retrouvée mais pas pour ce joueur (#3430, #3461, #3556)]\n{gt_block}\n{gt_note}\n{strategic_block}\n\n"
        f"{corpus_section}"
        "CONSIGNE DE RÉDACTION :\n"
        "- Rédige 4 paragraphes thématiques (un par battement), en prose lisible,\n"
        "  pas une liste de champs.\n"
        "- OUVRE le premier battement (« Le texte ») en nommant le locuteur,\n"
        "  l'arène et l'époque réels — d'après les blocs ci-dessus, chacun avec\n"
        "  sa provenance étiquetée : une arène INFÉRÉE du texte ne s'annonce\n"
        "  jamais comme vérifiée. Un lecteur doit situer immédiatement QUI\n"
        "  parle, OÙ et dans quel CONTEXTE avant toute analyse. Ne reporte pas\n"
        "  l'identification aux actes suivants.\n"
        # #3572 — the rule of the record quoted above, not the constant: a
        # documented speaker never receives the absent case's sentence, and
        # a line carrying two names gets the conflict's branch.
        f"{speaker_naming_rule(evidence.speaker)}\n"
        "- Pour le spectre, ancre chaque famille sur le contexte qui la rend\n"
        "  probable pour ce genre (ex. « dans un discours politique, l'appel à\n"
        "  l'autorité et l'attaque personnelle sont à guetter car… »).\n"
        "- Pour la lecture stratégique, respecte la provenance de CHAQUE\n"
        "  partie : une position assortie d'une citation du texte s'écrit\n"
        "  « le texte présente X comme … » et la citation se reprend telle\n"
        "  quelle ; une position étiquetée « savoir du modèle » s'écrit au\n"
        "  registre de l'historien (« on sait par ailleurs que … »), jamais\n"
        "  comme le propos du texte — SAUF si l'étiquette dit que le texte\n"
        "  NOMME ce joueur : un acteur que le document nomme s'écrit comme\n"
        "  une lecture DU texte, jamais comme un savoir venu d'ailleurs (#3556) ;\n"
        "  quand l'étiquette cite la phrase qui nomme (« en le nommant, le\n"
        "  texte dit »), cette phrase est la parole du texte À L'ENDROIT où\n"
        "  il nomme le joueur — jamais la position du joueur elle-même ;\n"
        "  une position dont la citation n'a pas été retrouvée, ou étiquetée\n"
        "  « sans rapport », se dit sans guillemets — une citation sans\n"
        "  rapport n'est JAMAIS la position de ce joueur.\n"
        "  Aucune position n'est attribuée au texte sans sa citation.\n"
        # #3461 — la négation non contrôlée : le panel 3b n'a retenu qu'un
        # seul item sévère, et c'est celui-ci. Une provenance dit D'OÙ vient
        # une affirmation, jamais ce qui manque au texte. #3748 — le texte de
        # la règle est parti dans UNE constante, que l'historien lit aussi :
        # le rédacteur n'est plus le seul à qui on le dit.
        f"{ABSENCE_CLAIM_RULE}\n"
        "- TERMINE l'Acte I en posant LA QUESTION INTERPRÉTATIVE de ce\n"
        "  document : la question centrale que l'analyse (Acte II) instruit et\n"
        "  que la conclusion (Acte III) devra trancher sur CE discours. Dérive-\n"
        "  la des données ci-dessus (genre, enjeux, parties engagées, spectre\n"
        "  attendu — chacune avec sa provenance étiquetée) : elle doit être\n"
        "  spécifique à ce document — une question réutilisable sur n'importe\n"
        "  quel discours est un échec.\n"
        "  Écris-la en DERNIÈRE ligne de prose, au format exact :\n"
        "  QUESTION INTERPRÉTATIVE : <la question en une phrase>\n"
        "  Si des métadonnées manquent, ancre la question dans ce qui est\n"
        "  étiqueté « métadonnée enregistrée » ; une inférence du texte ne fait\n"
        "  pas une métadonnée — n'invente JAMAIS de contexte pour la formuler.\n"
        "- SI — et seulement si — le cadrage annonce des points précis que la\n"
        "  suite devra TRANCHER (un dilemme à départager, une incohérence à\n"
        "  vérifier, une affirmation à éprouver sur le texte), liste-les APRÈS\n"
        "  la question, une par ligne, au format exact :\n"
        "  POINT À TRANCHER : <le point, en une phrase>\n"
        "  Au plus 3. Chacun doit être porté par CE document et instruisible\n"
        "  par l'analyse — un point que le texte ne permet pas d'éprouver n'est\n"
        "  pas annoncé. N'écris aucune ligne de ce type si le cadrage n'annonce\n"
        "  aucun point : une liste vide est une absence honnête, pas un échec.\n"
        "- Le récit doit VARIER selon le contenu réel ci-dessus : pas de prose\n"
        "  générique recyclable.\n"
        "- Rédige en français, markdown léger (titres thématiques en ###). "
        "300-600 mots selon la richesse réelle.\n"
    )


# --- LLM-conducted weaving (fail-loud) ---------------------------------------


async def weave_act1_framing(
    evidence: Act1Evidence, llm_callable: LlmCallable
) -> WeaveOutcome:
    """Conduct the Acte I framing via the LLM (fail-loud, #1108).

    The outcome carries the narrative, or the observed reason there is none
    (the call raised, or the LLM produced nothing) — #2345.
    """
    return await weave(build_act1_prompt(evidence), llm_callable, "Acte I")


def _extract_interpretive_question(narrative: str) -> str:
    """Extract the closing ``QUESTION INTERPRÉTATIVE :`` line (#1914).

    The marker line stays in the narrative (the reader sees Acte I pose the
    question); this reads it back into the structured carrier. Last
    occurrence wins; no marker → empty string (honest absence — the carrier
    never carries a fabricated question).
    """
    matches = _QUESTION_LINE_RE.findall(narrative or "")
    if not matches:
        return ""
    return _truncate(matches[-1].strip().strip("*").strip(), _QUESTION_CAP)


def _extract_announced_checks(narrative: str) -> List[str]:
    """Extract the ``POINT À TRANCHER :`` lines Acte I announced (#3432).

    Symmetric with :func:`_extract_interpretive_question`, and for the same
    reason: the carrier must be *extracted* from a deterministic marker, never
    guessed from prose. The panel measured the difference — `5075cd82` had its
    framing announce a false dilemma as a point to test, and only the closing
    question rode to Acte III, so no later act ever closed the announced point.

    Order is the Acte I order (the reader's order), duplicates collapse, the
    list is bounded by :data:`ANNOUNCED_CHECKS_CAP`, and no marker line yields
    the EMPTY list — an honest absence, never a fabricated check. The marker
    lines stay in the narrative: the reader sees what the framing announced.
    """
    checks: List[str] = []
    for match in _ANNOUNCED_CHECK_LINE_RE.findall(narrative or ""):
        text = _truncate(match.strip().strip("*").strip(), _QUESTION_CAP)
        if text and text not in checks:
            checks.append(text)
        if len(checks) >= ANNOUNCED_CHECKS_CAP:
            break
    return checks


# --- orchestrator ------------------------------------------------------------


async def build_act1_framing(
    state: Any, llm_callable: Optional[LlmCallable] = None
) -> Act1Result:
    """Build the Acte I framing narrative for ``state``.

    Deterministic evidence is always built. The narrative is LLM-conducted only
    when ``llm_callable`` is provided; otherwise fail-loud (``unavailable``,
    empty narrative) — the renderer reports the gap honestly (#1108).

    A §4 self-check (``ReadabilityGate``) is attached to every woven result so
    the verdict is auditable; it never fabricates a pass.
    """
    evidence = build_act1_evidence(state)

    # Acte I can be produced even with empty metadata (framing degrades to
    # "contexte limité au texte") — but not without an LLM to conduct it.
    if llm_callable is None:
        return Act1Result(
            narrative="",
            status="unavailable",
            degraded={
                "act1_framing": (
                    "Cadrage non conduit — aucun LLM injecté pour l'Acte I "
                    "(fail-loud, #1108)."
                )
            },
        )

    outcome = await weave_act1_framing(evidence, llm_callable)
    if is_act_refusal(outcome.narrative):
        outcome = await weave_act1_framing(evidence, llm_callable)
        if not outcome.narrative or is_act_refusal(outcome.narrative):
            detail = (
                outcome.failure
                if not outcome.narrative
                else "second refus du rédacteur"
            )
            return Act1Result(
                narrative="",
                status="refused",
                degraded={"act1_framing": f"Cadrage refusé après relance — {detail}."},
            )
    # #3658 item 46a — a length-stopped call is recorded as a CUT, under its
    # own code, in both shapes: the cap spent before any text (the act is
    # empty, and the cut is why) and mid-text (the act renders, truncated).
    # The guard reads this code; the prose never has to be matched.
    _cut = {cut_code("act1_framing"): outcome.cut} if outcome.cut else {}
    if not outcome.narrative:
        return Act1Result(
            narrative="",
            status="unavailable",
            degraded={
                "act1_framing": (
                    f"Cadrage indisponible — {outcome.failure} (fail-loud, #1108)."
                ),
                **_cut,
            },
        )
    narrative = outcome.narrative

    # #3389 — every « … » span is compared with the document while the text is
    # still in memory. The check runs on the WRITER'S prose, before the
    # pipeline grafts its own passages below: a reader label the code prints
    # (« Couverture de l'analyse ») is not a citation claim, and the record's
    # wording is not the writer's (#3310's rule for the same seam). An exact
    # quote passes byte-identical; a span the document does not carry (an
    # altered quote, a translation printed as the document's words) loses its
    # guillemets and reads as the paraphrase it is.
    narrative, _quote_motif = sanitize_act_quotes(narrative, state, "Acte I")

    # #3159 (R1108) — the coverage range is the pipeline's sentence, not the
    # writer's. #3175 had the producer write it and told the writer to copy it;
    # the very next render (Sonnet) said « de 6 à 10 unités » over a record at
    # 6..15. Enforcement is the #3134/#1605 shape: a woven range restatement is
    # removed, the pipeline's sentence is grafted after the prose, the removal
    # is logged — never a reader note.
    coverage_sentence = coverage_range_sentence(
        evidence.analysis_coverage, evidence.stakes_count, evidence.extraction_reading
    )
    # #3310 — same enforcement, same repair as the other two acts: the NUMBER
    # leaves a sentence the next one needs as its antecedent, and the cut owns
    # its separator. Act I speaks the range grammar AND, since #2850 lot 8,
    # the extraction's char bound — so it hands the helper the union detector
    # and a number-free form that covers both.
    _bound_removal = remove_restated_bounds(
        narrative,
        detector=act1_restated_sentences,
        number_free=_number_free_act1,
    )
    narrative = _bound_removal.text
    if _bound_removal.removed or _bound_removal.withdrawn:
        logger.info(
            "act1 woven coverage-range restatement: %d sentence(s) removed, "
            "%d bound(s) withdrawn in place (the pipeline's sentence carries "
            "the figures): %s",
            _bound_removal.removed,
            _bound_removal.withdrawn,
            bound_removal_motif(_bound_removal),
        )
    narrative = insert_coverage_passage(
        narrative, format_coverage_passage(coverage_sentence)
    )

    gate = ReadabilityGate()
    verdict = gate.check_body(narrative)
    degraded: Dict[str, str] = dict(_cut)  # #3658 46a — the truncation, if any
    # #3310 — the prose was CHANGED here, and an auditor must be able to find
    # it: act, motive, count, never the sentence (#3249). Filed under the
    # #2046 fabrication-note keys, so it is archived in the appendix and never
    # reaches the reader as a repair note.
    _bound_motif = bound_removal_motif(_bound_removal)
    if _bound_motif:
        degraded["act1_bound_restatement"] = _bound_motif
    # #3389 — the prose was CHANGED here too, and an auditor must find it:
    # act, labels, counts, never a span (#3249, #3389's privacy paragraph).
    if _quote_motif:
        degraded["act1_quote_fidelity"] = _quote_motif
    if verdict.band != "PASS":
        degraded["act1_framing_gate"] = (
            f"Autocontrôle de lisibilité = {verdict.band}: "
            + "; ".join(verdict.reasons[:3])
        )
    if not evidence.has_stakes:
        degraded["act1_framing"] = (
            "Enjeux non extraits (stakes_and_stakeholders vide) — cadrage "
            "limité au microscope interne, fail-loud."
        )
    if not evidence.spectrum_available:
        degraded["act1_framing_spectrum"] = (
            "Spectre attendu indisponible (taxonomie non chargée) — lire "
            "l'Acte II sans filet d'attente."
        )
    vm = evidence.virtuous_mode
    # The virtuous shift (spec §5) is a POSITIVE outcome and is reported by
    # ``is_virtuous`` below — it is deliberately NOT filed under ``degraded``.
    # ``degraded`` used to double as a notes bag, which was harmless while
    # nobody read it; #1608 promoted it to a verdict (the invoker publishes
    # ``bool(degraded)`` and the collector strips the capability out of
    # ``capabilities_used``). A virtue left in here made the BEST-case act
    # report as degraded.
    is_virtuous = vm is not None and vm.is_virtuous

    return Act1Result(
        narrative=narrative,
        status="woven",
        gate_verdict=verdict,
        degraded=degraded,
        is_virtuous=is_virtuous,
        interpretive_question=_extract_interpretive_question(narrative),
        announced_checks=_extract_announced_checks(narrative),
    )
