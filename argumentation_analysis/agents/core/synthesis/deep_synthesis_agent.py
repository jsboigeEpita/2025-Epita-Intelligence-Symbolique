"""DeepSynthesisAgent — multi-page grounded analysis aggregator.

Consumes a ``UnifiedAnalysisState`` snapshot (and optional conversation
transcript) produced by a spectacular conversational run, and emits a
structured markdown report covering 9 analytical dimensions.  Each claim
in the report is grounded by a textual citation, a formal artefact, or a
scored counter-argument.

The section structure is template-driven (deterministic formatting of
state data).  An optional LLM call via SK kernel is used *only* for
section 9 (final synthesis thesis).
"""

from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Any, ClassVar, Dict, List, Optional, Tuple

from semantic_kernel import Kernel
from pydantic import PrivateAttr

from argumentation_analysis.agents.core.counter_argument.objection_aim import (
    printable_counters,
)
from argumentation_analysis.services.jtms.belief_names import is_discourse_belief

from types import SimpleNamespace

from ..abc.agent_bases import BaseAgent
from ..semantic_setup import prompt_settings
from argumentation_analysis.core.detection_placement import (
    document_text,
    passage_in_document,
)
from argumentation_analysis.core.logic_types import canonical_logic_type  # #2970
from argumentation_analysis.core.modal_axis import (  # #4301
    modal_axis_asked,
    modal_results_asked,
)
from argumentation_analysis.agents.core.counter_argument.definitions import (
    strategy_label_fr,
)
from argumentation_analysis.core.fallacy_attribution import (  # #3180
    author_pair_on_document,  # #3919
    is_reported_move,
    is_speaker_move,
    move_author_label_of,
    move_author_note,
    move_author_of,
    register_test_note,  # #3391
    taxonomy_definition_note,  # #3394
)
from argumentation_analysis.utils.taxonomy_loader import (  # #3493
    generic_fallacy_name,
)
from argumentation_analysis.reporting.restitution.figure_scales import (  # #3394
    penalised_sum_on_its_maximum,
    sum_on_its_maximum,
)
from argumentation_analysis.reporting.restitution.speaker_record import (  # #3336
    build_speaker_record,
    format_speaker_line,
)
from argumentation_analysis.reporting.restitution.arena_record import (  # #3390
    build_arena_record,
    is_fiction_arena,
)

# #3989 — the arena's place, confronted with the document: the synthesis
# states the place the document holds, in its arena line and in its parties.
from argumentation_analysis.agents.core.context.arena_place import (
    confront_state_places,
    confronted_stakeholders,
)
from argumentation_analysis.reporting.restitution.cited_units import (  # #2967
    CITED_UNIT_TEXT_CAP,
    CUT_MARKER,
    cited_unit_ids,
    truncate_at_boundary,
)
from .deep_synthesis_models import (
    ArgumentMapEntry,
    BeliefRetraction,
    ConvergentVerdict,
    CounterArgumentEntry,
    CrossTextParallel,
    DeepSynthesisReport,
    DungStructure,
    FallacyDiagnosis,
    FormalFinding,
    SourceOverview,
)

logger = logging.getLogger("DeepSynthesisAgent")

# #3184 — the ONE belief-revision method whose producer always runs: the
# conversational `_run_belief_revision_from_state` is pure Python (no JVM, no
# size bound), so it has no not-computed state, and an empty `revised` from it
# is a real total contraction. The pipeline handler (`levi`; states recorded
# before #4303 carry the withdrawn name, which ran the same pattern) always
# returns at least the incoming belief, so ITS unmarked empty `revised` still
# reads as not computed (the R1108 dumps).
_ALWAYS_RUNS_REVISION_METHOD = "fallacy_contraction"


def writer_fallacy_type(fdata: Any) -> str:
    """The leaf name the synthesis writer may print for one record (#3493).

    One function, one producer: the acts' label (``fallacy_taxonomy_label``)
    reads the same rule, ``generic_fallacy_name``. A leaf whose name embeds an
    example in guillemets reaches the prompt as the procedure's generic line,
    never as the text's words — the detector, the state and the export keep
    the taxonomy's real name.
    """
    data = fdata if isinstance(fdata, dict) else {}
    return generic_fallacy_name(
        str(data.get("type") or "unknown"), data.get("taxonomy_path")
    )


# #3370 — room a Dung line must keep for its extension lists before printing
# them; below this the cut is stated as a bare marker instead of a fragment
# that names nothing. The complement (the arguments no extension contains)
# is budgeted first, so it is never the side the budget cuts.
_MIN_MEMBERS_ROOM = 20


def _six_section_naming_line(deanonymized: bool) -> str:
    """#3336 — the naming sentence of the 6-section user prompt.

    The line used to be unconditional (« Opaque IDs only — recall the
    opaque-ID discipline above … »). In deanonymized mode the discipline
    above is NOT prepended (``OPAQUE_ID_DIRECTIVE`` is conditional since
    #1259), so the sentence both pointed at nothing and re-ordered opaque
    labels on its own — the last unconditional copy of the rule. The mode
    picks the sentence; the opaque one is byte-for-byte what it was.
    """
    if deanonymized:
        return (
            "Designate the speaker by the name the SPEAKER LINE below gives, "
            "in every paragraph. When the line says the name is inferred, say "
            "so once.\n"
        )
    return (
        "Opaque IDs only — recall the opaque-ID discipline above applies "
        "to every paragraph.\n"
    )


def _stored_mark(value: Any) -> Optional[float]:
    """The mark a stored counter-argument carries, or ``None`` (#4279).

    The state stores ``None`` when the evaluator gave no mark (the key the
    objection answered designates no passage); anything that is not a number
    reads the same. Nothing is invented in its place.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


class DeepSynthesisAgent(BaseAgent):
    """Aggregates spectacular-run state into a multi-page grounded markdown report."""

    # FB-34 #1118 — opaque-ID discipline. Injected at the TOP of every LLM
    # synthesis prompt so it dominates the model's attention (the prior
    # directive was a single line buried at the end, and FB-32 showed a live
    # run still named corpus entities). This is SHARPENING an existing
    # instruction — not a post-hoc regex scrubber (that would be a template
    # counterweight, anti-pendule). The LLM stays the only producer; we only
    # constrain its vocabulary.
    OPAQUE_ID_DIRECTIVE: ClassVar[str] = (
        "OPAQUE-ID DISCIPLINE (HARD RULE — overrides any conflicting urge):\n"
        "You analyze politically sensitive discourse. The speaker, author, "
        "country, party, institution, leader, date, and any named entity "
        "MUST NEVER appear in your output by their real name. Refer to every "
        "entity ONLY by an opaque label: the speaker is `Speaker_A`, a state "
        "is `State_Q`, an era is `era_A`, the document is `doc_A`. "
        # #3296 — the label list used to end on « an argument is `arg_1` »,
        # which ORDERED the machine id into the prose. The readability gate
        # (#2980) counts every printed ``arg_N`` as jargon, so the brief
        # contradicted the gate and won (5 of 41 renders carried raw ids).
        # The clause is REMOVED, the ban on real names kept (R1126
        # arbitration). The id still reaches this prompt inside the
        # ``[artifact:…]`` anchors, where VG1 counts it — that is the data
        # channel, not a designation order.
        'Characterize content ABSTRACTLY ("the speaker frames X '
        'as historically inevitable") — never quote or paraphrase proper '
        "nouns even if they appear in the data blocks below (those blocks may "
        "carry named entities inherited from upstream extraction; treat them "
        "as content only, never copy the names). If you cannot express an "
        "insight without a real name, drop that detail. There is NO "
        "legitimate reason to emit a real name here.\n\n"
    )

    #: #3336 — the opaque-only naming tail of the 6-section system prompt,
    #: named so the deanonymized variant can swap it for the speaker-line
    #: designation (``system_prompt_for``). Opaque mode embeds it verbatim:
    #: ``SYSTEM_PROMPT`` is byte-for-byte what it was before this extraction.
    _OPAQUE_ONLY_TAIL: ClassVar[str] = (
        "Do NOT summarize the analysis pipeline. Use opaque IDs only "
        "(Speaker_A, Authority_X, era_A) — never real names."
    )

    SYSTEM_PROMPT: ClassVar[str] = (
        "You are an intelligence analyst producing a political-rhetorical "
        "briefing on a discourse. Your output is structured into exactly 6 "
        "numbered sections (8-12 paragraphs total). Each section heading must "
        "be on its own line, formatted as '## N. Title' (N = 1-6).\n"
        "\n"
        "## 1. Contexte & énonciation (1-2 paragraphs)\n"
        "Identify who is speaking (pseudonymised ID), to whom, in what venue "
        "and era, on what topic. State the rhetorical register and discursive "
        "arena. Articulate the central thesis of the discourse in one sentence. "
        "If metadata is missing, infer from the text but mark as [inferred].\n"
        "\n"
        "## 2. Enjeux soulevés (1-2 paragraphs)\n"
        "List and explain the stakes at play — what is genuinely at issue "
        "beneath the surface argument. Use the typed stakes data (economic, "
        "political, ideological, security, identity…) and connect each to "
        "specific argument passages. Do NOT paraphrase the discourse; explain "
        "what the discourse reveals about underlying tensions.\n"
        "\n"
        "## 3. Parties engagées & positionnement (1 paragraph)\n"
        "Map the stakeholders: who is positioned where, with what stance (for, "
        "against, ambivalent). Explain the power dynamics and alliances. "
        "Reference at least one stakeholder by pseudonymised ID and their "
        "relationship to the stakes identified in section 2.\n"
        "\n"
        "## 4. Ressorts rhétoriques (2-3 paragraphs)\n"
        "Analyse the rhetorical devices employed: name specific fallacies (with "
        "family), cite at least one scored counter-argument, and reference "
        "formal-method results (PL entailments, Dung grounded extension). "
        "Explain WHY these devices matter in context — what they achieve for "
        "the speaker's strategy. Do NOT list counts; name findings and their "
        "significance.\n"
        "\n"
        "## 5. Voix des spécialistes (1 paragraph)\n"
        "If specialist commentaries are provided, synthesise them into a "
        "narrative: which analysts flagged what, and where they agree or "
        "diverge. If no commentaries are available, write: 'No specialist "
        "commentaries were deposited during this analysis run.' and instead "
        "highlight the convergent verdicts — arguments independently flagged "
        "by multiple methods.\n"
        "\n"
        "## 6. Lecture politique (2-3 paragraphs)\n"
        "Deliver the political reading: what does this discourse reveal about "
        "the speaker's strategy, the power dynamics at play, and the broader "
        "political stakes? Identify the dominant rhetorical strategy and "
        "evaluate overall argument quality. Take a position grounded in the "
        "evidence cited above. This is the closing thesis — it must not "
        "paraphrase the discourse but interpret what it means politically.\n"
        "\n"
        "Register: intelligence briefing — concise, factual, specific "
        "citations, no academic hedging. Journalistic-analytical tone. "
        f"{_OPAQUE_ONLY_TAIL}"
    )

    #: #3336 — the deanonymized counterpart: no opaque order (the acts name
    #: the speaker in this mode), the designation comes from the SPEAKER LINE
    #: the data blocks carry, provenance included — the writer never guesses.
    _SPEAKER_LINE_TAIL: ClassVar[str] = (
        "Do NOT summarize the analysis pipeline. Designate the speaker by "
        "the name the SPEAKER LINE in the data blocks gives — say the "
        "inference once when the line says it is inferred; never invent a "
        "designation."
    )

    # FB-18 Mode A (#1039) — grounded transversal synthesis prompt. The LLM
    # receives an intelligence briefing of verified artifacts (never raw
    # text) and must anchor every insight in [artifact:...] citations.
    # #3259 — the block reads in the report's French, like the acts before
    # it: the producer prompt states the language and teaches the French
    # headings. ONE vocabulary below drives BOTH the prompt and the VG-3
    # completeness check (the #3123 precedent: the reader and the check
    # read the same constant, they can never disagree).
    GROUNDED_SECTION_SPECS: ClassVar[List[Tuple[str, str]]] = [
        (
            "## Motifs transversaux",
            "Des motifs qui franchissent plusieurs types d'artefacts (une "
            "famille de sophisme récurrente sur des arguments qui échouent "
            "aussi à la vérification formelle ; des contre-arguments "
            "convergeant vers le même point faible structurel).",
        ),
        (
            "## Évaluation de la stratégie rhétorique",
            "Ce que la constellation d'artefacts révèle de la stratégie du "
            "locuteur : quels procédés portent le discours, ce qu'ils "
            "obtiennent.",
        ),
        (
            "## Vulnérabilités structurelles",
            "Là où l'argumentation est la plus faible : arguments hors de "
            "l'extension admise, contre-arguments à fort score, croyances "
            "rétractées, incohérences formelles.",
        ),
        (
            "## Synthèse interprétative",
            "La thèse interprétative de clôture : ce que fait ce discours et "
            "sa robustesse sous l'examen multi-méthodes.",
        ),
    ]
    #: the completeness check's vocabulary — derived, never hand-kept.
    REQUIRED_GROUNDED_SECTIONS: ClassVar[List[str]] = [
        heading for heading, _ in GROUNDED_SECTION_SPECS
    ]

    _sections_block = "\n\n".join(
        f"{heading}\n{description}" for heading, description in GROUNDED_SECTION_SPECS
    )
    #: #3336 — rule 5's opaque-order clause, named so the deanonymized
    #: variant can swap it (``grounded_synthesis_prompt``). The rest of the
    #: rule (reading labels, the machine key confined to the anchor) is
    #: mode-independent and lives in both variants.
    _RULE5_OPAQUE: ClassVar[str] = (
        "5. Désigne le locuteur et les parties par leurs labels opaques "
        "(Speaker_A, State_Q) ; désigne un argument, un sophisme ou un "
        "contre-argument par ce qu'il dit ou par un libellé de lecture — "
        "jamais par sa clé machine (arg_1, fallacy_3, ca_2). La clé ne vit "
        "que dans la citation [artifact:…], reprise mot pour mot. Jamais de "
        "noms réels.\n"
    )
    #: #3336 — the deanonymized counterpart: the speaker and the parties are
    #: designated by the LIGNE LOCUTEUR the briefing carries (the acts' own
    #: line, provenance included), never by an opaque token, and the writer
    #: never guesses a name of its own.
    _RULE5_SPEAKER_LINE: ClassVar[str] = (
        "5. Désigne le locuteur et les parties par le nom que donne la LIGNE "
        "LOCUTEUR du dossier, sans dire d'où vient ce nom — sauf quand elle le "
        "dit INFÉRÉ : dis alors l'inférence une fois (« le texte présente le "
        "locuteur comme … ») ; "
        "désigne un argument, un sophisme ou un contre-argument par ce qu'il "
        "dit ou par un libellé de lecture — jamais par sa clé machine "
        "(arg_1, fallacy_3, ca_2). La clé ne vit que dans la citation "
        "[artifact:…], reprise mot pour mot.\n"
    )
    GROUNDED_SYNTHESIS_PROMPT: ClassVar[str] = (
        "Tu es un analyste du renseignement rédigeant la synthèse "
        "transversale ancrée d'une analyse rhétorique. Tu reçois un DOSSIER "
        "D'ARTEFACTS : une liste d'artefacts d'analyse vérifiés, chacun "
        "préfixé par une clé de citation de la forme "
        "[artifact:<champ>.<clé>]. Tu ne vois jamais le discours brut — "
        "seulement les artefacts vérifiés.\n"
        "\n"
        "Rédige en français, exactement 4 sections markdown, chaque titre "
        "sur sa propre ligne :\n"
        "\n"
        f"{_sections_block}\n"
        "\n"
        "RÈGLES DURES :\n"
        "1. CHAQUE proposition (toute phrase formulant un jugement "
        "analytique) DOIT citer au moins un artefact, avec la clé de "
        "citation REPRISE MOT POUR MOT telle que donnée dans le dossier, "
        "p. ex. [artifact:identified_fallacies.f1].\n"
        "2. Au moins une proposition DOIT combiner des citations de deux ou "
        "plus champs d'artefacts DIFFÉRENTS dans la même phrase ou le même "
        "paragraphe (lecture transversale).\n"
        "3. N'invente JAMAIS une clé de citation absente du dossier.\n"
        "4. Ne narre pas le pipeline et ne liste pas des comptes : "
        "interprète.\n"
        # #3307 — the clause used to read « Identifiants opaques uniquement
        # (Speaker_A, arg_1) »: naming ``arg_1`` as the example ORDERED the
        # machine key into the prose (the #3296 defect class, surviving here
        # because #3303 repaired OPAQUE_ID_DIRECTIVE, not this prompt). The
        # measured hole is that the writer had NO designation for units,
        # fallacies and counters — so the repair gives one, and states where
        # the key does live (inside the anchor, the data channel VG-1 counts).
        # #3336 — the speaker/parties half is mode-dependent: ``_RULE5_OPAQUE``
        # here (byte-identical), ``_RULE5_SPEAKER_LINE`` via the classmethod.
        f"{_RULE5_OPAQUE}"
        "6. 6 à 10 paragraphes au total, registre analytique, sans "
        "précaution oratoire.\n"
        # #3390/R1141 — no rule 7. Attribution is carried by the artifact
        # lines themselves (RAPPORTÉ / PERSONNAGE / PUBLIC, one wording from
        # move_author_note, and the ARÈNE DE FICTION line): data the writer
        # reads, not prose asking the writer to be careful — #3390's own
        # anti-pendulum forbade the sentence the first delivery added.
    )
    del _sections_block

    # FB-18 — canonical list of state artifact fields. Used both for the
    # state-empty guard (VG-2) and the metadata field count; keep in sync
    # with UnifiedAnalysisState.
    ARTIFACT_FIELDS: ClassVar[List[str]] = [
        "identified_arguments",
        "identified_fallacies",
        "belief_sets",
        "query_log",
        "counter_arguments",
        "argument_quality_scores",
        "jtms_beliefs",
        "jtms_retraction_chain",
        "dung_frameworks",
        "propositional_analysis_results",
        "fol_analysis_results",
        "modal_analysis_results",
        "formal_synthesis_reports",
        "aspic_results",
        "belief_revision_results",
        "ranking_results",
        "debate_transcripts",
        "narrative_synthesis",
    ]

    # FB-18 — citation pattern: [artifact:<field>] or [artifact:<field>.<key>...]
    CITATION_RE: ClassVar[re.Pattern] = re.compile(
        r"\[artifact:([A-Za-z0-9_]+)((?:\.[A-Za-z0-9_\-]+)*)\]"
    )

    # #3307 — the machine-key forms the briefing lines carry. The prompt's
    # designation rule names these exact forms (one vocabulary, the #3123
    # precedent: the writer and VG-5 read the same set), and VG-5 counts
    # them ONLY outside ``[artifact:…]`` anchors — inside the anchor is the
    # data channel, outside it is a bare id the reader should never see.
    MACHINE_ID_RE: ClassVar[re.Pattern] = re.compile(r"\b(?:arg|fallacy|ca)_\d+\b")

    _llm_service_id: Optional[str] = PrivateAttr(default=None)
    # Epic #1258 / Track 1 #1259 — when False, the opaque-ID discipline is
    # restored (directive prepended to every synthesis prompt); when True (default
    # for CLI/local), the directive is dropped so the briefing may name the real
    # speaker/arena. The export BOUNDARY guard is Track 3 sanitize_state.
    _deanonymized: bool = PrivateAttr(default=True)

    def __init__(
        self,
        kernel: Kernel,
        agent_name: str = "DeepSynthesisAgent",
        service_id: Optional[str] = None,
        deanonymized: bool = True,
        **kwargs,
    ):
        # Epic #1258 / Track 1 #1259 — conditionally prepend the opaque-ID
        # directive to the system prompt. The directive dominates the model's
        # attention (FB-32 sharpening), so it is first when present.
        # #3336 — the base prompt itself stops ordering opaque labels in
        # deanonymized mode (the tail swaps for the speaker-line designation);
        # opaque mode stays byte-for-byte the #1259 form.
        system_prompt = self.system_prompt_for(deanonymized)
        # #2627 : l'id atteint BaseAgent, qui le résout ou lève. None y rend
        # le service par défaut du kernel, et ``_llm_service_id`` reste None :
        # c'est ce qui éteint les chemins LLM (FB-32 #1112).
        super().__init__(
            kernel, agent_name, system_prompt, llm_service_id=service_id, **kwargs
        )
        self._llm_service_id = service_id
        self._deanonymized = bool(deanonymized)

    # ------------------------------------------------------------------
    # #3336 — the naming rule of each base prompt follows the mode
    # ------------------------------------------------------------------

    @classmethod
    def system_prompt_for(cls, deanonymized: bool) -> str:
        """The 6-section system prompt, with the naming tail the mode demands.

        Opaque mode (``deanonymized=False``) is byte-for-byte
        ``OPAQUE_ID_DIRECTIVE + SYSTEM_PROMPT`` — the #1259 assembly.
        Deanonymized mode drops the directive (the caller never prepends it)
        AND swaps the opaque-only tail for the speaker-line designation: the
        writer must not order what the acts contradict.
        """
        if not deanonymized:
            return cls.OPAQUE_ID_DIRECTIVE + cls.SYSTEM_PROMPT
        swapped = cls.SYSTEM_PROMPT.replace(
            cls._OPAQUE_ONLY_TAIL, cls._SPEAKER_LINE_TAIL
        )
        if swapped == cls.SYSTEM_PROMPT:
            # fail-loud: a drifted tail would make the swap a silent no-op and
            # leave the opaque order in force in deanonymized mode (#3336).
            raise ValueError(
                "#3336: the opaque-only tail drifted — the deanonymized swap "
                "matched nothing and the opaque order would survive"
            )
        return swapped

    @classmethod
    def grounded_synthesis_prompt(cls, deanonymized: bool) -> str:
        """The grounded transversal prompt, with rule 5 following the mode.

        Opaque mode returns ``GROUNDED_SYNTHESIS_PROMPT`` unchanged
        (byte-for-byte). Deanonymized mode swaps rule 5's opaque order for
        the LIGNE LOCUTEUR designation — same rule otherwise.
        """
        if not deanonymized:
            return cls.GROUNDED_SYNTHESIS_PROMPT
        swapped = cls.GROUNDED_SYNTHESIS_PROMPT.replace(
            cls._RULE5_OPAQUE, cls._RULE5_SPEAKER_LINE
        )
        if swapped == cls.GROUNDED_SYNTHESIS_PROMPT:
            raise ValueError(
                "#3336: rule 5 drifted — the deanonymized swap matched nothing "
                "and the opaque order would survive"
            )
        return swapped

    # ------------------------------------------------------------------
    # BaseAgent abstract implementations
    # ------------------------------------------------------------------

    def get_agent_capabilities(self) -> Dict[str, Any]:
        return {
            "deep_synthesis": True,
            "multi_page_report": True,
            "grounded_analysis": True,
            "sections": 9,
            "report_version": "1.0.0",
        }

    async def invoke_single(self, text: str, **kwargs) -> DeepSynthesisReport:
        state = kwargs.get("state") or kwargs.get("shared_state")
        transcript = kwargs.get("transcript", [])
        source_meta = kwargs.get("source_metadata", {})
        if state is None:
            raise ValueError(
                "DeepSynthesisAgent requires a 'state' kwarg (UnifiedAnalysisState)"
            )
        return await self.synthesize(state, transcript, source_meta)

    async def get_response(self, *args, **kwargs):
        report = await self.invoke_single("", **kwargs)
        return self.render_markdown(report)

    # ------------------------------------------------------------------
    # Main entry point
    # ------------------------------------------------------------------

    async def synthesize(
        self,
        state: Any,
        transcript: Optional[List[Dict[str, Any]]] = None,
        source_metadata: Optional[Dict[str, str]] = None,
    ) -> DeepSynthesisReport:
        """Build the full 9-section report from state."""
        report = DeepSynthesisReport()

        # Section 1 — source overview
        report.source_overview = self._build_source_overview(state, source_metadata)

        # Section 2 — argument map
        report.argument_map = self._build_argument_map(state)

        # Section 3 — fallacy diagnosis
        report.fallacy_diagnoses = self._build_fallacy_diagnoses(state)

        # Section 4 — formal method findings
        report.formal_findings = self._build_formal_findings(state)

        # Section 5 — Dung dialectical structure
        report.dung_structure = self._build_dung_structure(state)

        # Section 6 — belief revision trace
        report.belief_retractions = self._build_belief_retractions(state)

        # Section 7 — counter-arguments
        report.counter_arguments = self._build_counter_arguments(state)

        # Section 8 — cross-text parallels, and whether anything computed them
        report.cross_text_parallels = self._build_cross_text_parallels(state)
        report.cross_text_parallels_status = self._cross_text_parallels_status(state)

        # Convergence layer (Track DD #637) — cross-method agreement, computed
        # before section 9 so both the LLM and template thesis can ground in it.
        (
            report.convergent_verdicts,
            report.convergence_conclusion,
        ) = self._build_convergent_verdicts(state)

        # Convergence prose (Track GG #644) — citation-rich LLM narration of the
        # convergence evidence, grounded strictly in the structured verdicts.
        # Empty when no kernel/verdicts; renderer falls back to template statements.
        report.convergence_prose = await self._llm_convergence_prose(state)

        # Adjudication table (Track NN #659) — grounded vs claimed families.
        report.adjudication_table = self._build_adjudication_table(
            report.fallacy_diagnoses, report.convergent_verdicts
        )

        # TT #723: attach stakes data for use in LLM synthesis
        stakes_data = getattr(state, "stakes_and_stakeholders", {})
        if stakes_data and any(
            stakes_data.get(k)
            for k in ("stakes", "stakeholders", "rhetorical_register")
        ):
            report._raw_stakes = stakes_data
        else:
            report._raw_stakes = {}

        # UU #724: attach analysis trace for specialist commentary
        analysis_trace = getattr(state, "analysis_trace", [])
        report._raw_analysis_trace = analysis_trace if analysis_trace else []

        # #3336 — resolve the speaker record ONCE, from the same state the acts
        # read, and attach it: the 6-section synthesis designates the same
        # person, with the same provenance tag, by construction.
        report._speaker_record = build_speaker_record(state)

        # #3989 — the arena record and the confrontation's record, resolved
        # once from the same state: the 6-section synthesis states the place
        # the document holds, like the acts do.
        report._arena_record = build_arena_record(state)
        report._arena_place_check = confront_state_places(state)

        # Section 9 — final synthesis (FB-31 #1108: fail-loud, NO template fallback).
        # Mirrors the FB-18 grounded-transversal standard just below: when the
        # LLM is unavailable the status says so explicitly instead of dressing
        # up a count-template (f-string emitting "N arguments, M fallacies…")
        # as the synthesis. That count-template was a determinization residue
        # (#1109): an identical f-string emitted regardless of model, killing
        # both richness AND variance. Fix = subtraction (remove the fallback),
        # not a counterweight — per #1019 anti-theater.
        try:
            thesis = await self._llm_synthesis(report)
            if thesis:
                report.final_synthesis = thesis
                report.final_synthesis_status = "llm"
            else:
                report.final_synthesis_status = "unavailable"
        except Exception as e:
            logger.warning(f"LLM synthesis failed (final_synthesis): {e}")
            report.final_synthesis_status = "failed"

        # FB-18 Mode A (#1039) — grounded transversal synthesis + value-gates.
        # No template fallback here: when the LLM is unavailable the status
        # says so explicitly instead of dressing up boilerplate as grounded.
        report.populated_artifact_fields = self.count_populated_artifact_fields(state)
        try:
            grounded = await self.grounded_transversal_synthesis(state, report)
            if grounded:
                report.grounded_synthesis = grounded
                report.grounded_synthesis_status = "llm"
            else:
                report.grounded_synthesis_status = "unavailable"
        except Exception as e:
            logger.warning(f"Grounded transversal synthesis errored: {e}")
            report.grounded_synthesis_status = "failed"
        report.value_gates = self.validate_value_gates(
            report.grounded_synthesis, report.populated_artifact_fields
        )
        # #3123 — the deterministic check on what the writer actually produced
        # (both texts): flags, never rewrites.
        self.attach_read_license(report, state)

        # Metadata
        report.total_state_fields = self._count_state_fields(state)
        report.sections_populated = self._count_populated_sections(report)
        report.report_timestamp = datetime.now().isoformat()

        logger.info(
            f"DeepSynthesis report generated: {report.sections_populated}/9 sections, "
            f"{report.total_state_fields} state fields consumed"
        )
        return report

    # ------------------------------------------------------------------
    # Section builders
    # ------------------------------------------------------------------

    @staticmethod
    def _build_source_overview(
        state: Any, meta: Optional[Dict[str, str]]
    ) -> SourceOverview:
        text = getattr(state, "raw_text", "")
        meta = meta or {}
        speaker = meta.get("speaker", "")
        date_or_year = meta.get("date_or_year", "")
        venue = meta.get("venue", "")
        topic = meta.get("topic", "")
        register = meta.get("register", "")
        synopsis = meta.get("synopsis", "")
        # PP #715: build rich contextual frame when context is available
        parts = [f"Source '{meta.get('opaque_id', '?')}'"]
        if speaker:
            parts.append(f"by {speaker}")
        if date_or_year:
            parts.append(f"({date_or_year})")
        if venue:
            parts.append(f"at {venue}")
        if topic:
            parts.append(f"— Topic: {topic}")
        parts.append(
            f"— {meta.get('discourse_type', '?')} discourse "
            f"in {meta.get('language', '?')}, {meta.get('era', '?')} era, "
            f"{len(text)} characters."
        )
        return SourceOverview(
            opaque_id=meta.get("opaque_id", "unknown"),
            era=meta.get("era", ""),
            language=meta.get("language", ""),
            discourse_type=meta.get("discourse_type", ""),
            length_chars=len(text),
            length_words=len(text.split()) if text else 0,
            contextual_frame=" ".join(parts),
            speaker=speaker,
            date_or_year=date_or_year,
            venue=venue,
            topic=topic,
            register=register,
            synopsis=synopsis,
        )

    @staticmethod
    def _build_argument_map(state: Any) -> List[ArgumentMapEntry]:
        args = getattr(state, "identified_arguments", {})
        if not args:
            return []
        # Build attack relations from fallacies and counter-arguments
        fallacies = getattr(state, "identified_fallacies", {})
        attack_map: Dict[str, List[str]] = {}
        for fid, fdata in fallacies.items():
            # #3180 — a reported move is not the speaker's attack on the unit
            # that merely reports it: it builds no attack edge.
            if not isinstance(fdata, dict) or not is_speaker_move(fdata):
                continue
            target = fdata.get("target_argument_id")
            if target and target in args:
                attack_map.setdefault(f"fallacy_{fid}", []).append(target)

        counter_args = printable_counters(getattr(state, "counter_arguments", []))
        for ca in counter_args:
            orig = ca.get("original_argument", "")
            ca_id = ca.get("id", "ca")
            # #3201 — the record's own key joins first. The partial-text match
            # below was the only join and dropped most real counters (measured
            # on the stored states: 23 of 28 on doc_A, 28 of 39 on doc_B),
            # because a generated counter no longer echoes its target's first
            # 60 characters. The text match stays only for a legacy record
            # that carries NEITHER target field (#2968 shape): a record that
            # states a target — or states it is unresolved — must not be
            # re-anchored by resemblance, which is the very defect the key
            # repairs.
            target = ca.get("target_arg_id")
            if target:
                if target in args:
                    attack_map.setdefault(f"counter_{ca_id}", []).append(target)
            elif not ca.get("target_unresolved_reason"):
                for arg_id, desc in args.items():
                    if orig and (orig[:60] in desc or desc[:60] in orig):
                        attack_map.setdefault(f"counter_{ca_id}", []).append(arg_id)

        entries = []
        for arg_id, desc in args.items():
            attacked_by = [
                src for src, targets in attack_map.items() if arg_id in targets
            ]
            entries.append(
                ArgumentMapEntry(
                    arg_id=arg_id,
                    description=desc,
                    attacked_by=attacked_by,
                )
            )
        return entries

    @staticmethod
    def _build_fallacy_diagnoses(state: Any) -> List[FallacyDiagnosis]:
        fallacies = getattr(state, "identified_fallacies", {}) or {}
        neural = getattr(state, "neural_fallacy_scores", None) or []
        entries = []
        for fid, fdata in fallacies.items():
            ftype = fdata.get("type", "unknown")
            family = fdata.get("family", "")
            if not family:
                family = DeepSynthesisAgent._fallacy_family(ftype)
            taxonomy_path = fdata.get("taxonomy_path", "")
            if not taxonomy_path:
                # #3493 — the synthesised path is printed by the report, so it
                # carries the writer-facing name, never an example slogan.
                taxonomy_path = f"fallacy/{family}/{writer_fallacy_type(fdata)}"
            passage = passage_in_document(state, fdata.get("problematic_quote"))
            span = document_text(state)[passage.start : passage.end] if passage else ""
            entries.append(
                FallacyDiagnosis(
                    fallacy_id=fid,
                    family=family,
                    taxonomy_path=taxonomy_path,
                    textual_span=span,
                    commentary=fdata.get("justification", ""),
                    impacted_args=(
                        [fdata["target_argument_id"]]
                        if fdata.get("target_argument_id")
                        else []
                    ),
                    # #3180 — the diagnosis carries whose move it is, so the
                    # Section 3/4 rows can surface a reported one apart without
                    # reading the raw record again.
                    move_author=move_author_of(fdata),
                    move_author_label=move_author_label_of(fdata),
                )
            )
        # #1626 item 1 — neural_detect's whole-text detections join the
        # diagnoses so the fallacy count and family lines the conclusion
        # asserts (Section 4) carry what the self-hosted detector found. One
        # detection = one entry: no span, no argument anchor — the Track NN
        # adjudication files that shape as "claimed / wide-net", which is its
        # honest status, and the provenance rides in the commentary.
        for i, entry in enumerate(neural):
            label = str(entry.get("label", "unknown"))
            family = DeepSynthesisAgent._fallacy_family(label)
            # #3029 — the confidence is a field, not a given: None (never
            # measured) renders « non mesurée » instead of the fabricated
            # 0.00 the old float(...) default printed. A measured number
            # still renders as itself.
            conf = entry.get("confidence")
            if isinstance(conf, bool) or not isinstance(conf, (int, float)):
                conf_repr = "non mesurée"
            else:
                conf_repr = f"{float(conf):.2f}"
            entries.append(
                FallacyDiagnosis(
                    fallacy_id=str(entry.get("id", f"neural_{i}")),
                    family=family,
                    # #3493 — same rule, no resolution path here: a label
                    # carrying a quoted example loses it, the frame stays.
                    taxonomy_path=f"fallacy/{family}/{generic_fallacy_name(label)}",
                    textual_span="",
                    commentary=(
                        f"{entry.get('detector', 'self_hosted_llm')} whole-text "
                        f"detection (confidence {conf_repr})"
                    ),
                    impacted_args=[],
                    # #2927 — carries the channel on the entry itself: shape
                    # sniffing (empty span / no impacted arg) cannot tell a
                    # neural claim from an unanchored hierarchical diagnosis.
                    unanchored_claim=True,
                )
            )
        return entries

    @staticmethod
    def _verdict_label_pl(r: Dict[str, Any]) -> str:
        """#1636: tri-state verdict label for PL entries.

        ``satisfiable`` is None (unverified) vs True vs False; conflating
        them with a falsy default would smuggle "no answer" into "UNSAT"
        (#1019, same family as #1278/#1279).
        """
        sat = r.get("satisfiable")
        if sat is True:
            return "SAT"
        if sat is False:
            return "UNSAT"
        return ""

    @staticmethod
    def _verdict_label_fol(r: Dict[str, Any]) -> str:
        """#1636: tri-state verdict label for FOL entries. See #1278."""
        c = r.get("consistent")
        if c is True:
            return "consistent"
        if c is False:
            return "inconsistent"
        return ""

    @staticmethod
    def _verdict_label_modal(r: Dict[str, Any]) -> str:
        """#1636: tri-state verdict label for Modal entries. See #1279.

        #3121: the words follow the property the producer says it decided
        (``decided_property``), never the ``valid`` key's name. Every decided
        branch checks KB consistency, so its True reads "consistent" — the
        R1104 defect was a consistency verdict narrated as modal validity.
        The internal TweetyBridge fallback decides query acceptance
        ("accepted"/"rejected"). An entry that states no property
        (pre-#3121 shape) keeps the legacy label: the reader cannot know what
        was decided, and inventing a property would be the #1019 shape.
        """
        v = r.get("valid")
        prop = r.get("decided_property")
        if v is True:
            if prop == "kb_consistency":
                return "consistent"
            if prop == "modal_query_acceptance":
                return "accepted"
            return "valid"
        if v is False:
            if prop == "kb_consistency":
                return "inconsistent"
            if prop == "modal_query_acceptance":
                return "rejected"
            return "invalid"
        return ""

    @staticmethod
    def _contradictory_translation(kind: str, result: Dict[str, Any]) -> bool:
        """#4207: our translated sentences contradict each other — a fact about
        the translation, never a finding about the text.

        Read from the verdict labels, so a modal query the prover *rejected*
        (``modal_query_acceptance``) and a pre-#3121 entry that does not say
        what was decided are not mistaken for a contradictory set.
        """
        if kind == "PL":
            return DeepSynthesisAgent._verdict_label_pl(result) == "UNSAT"
        if kind == "FOL":
            return DeepSynthesisAgent._verdict_label_fol(result) == "inconsistent"
        return DeepSynthesisAgent._verdict_label_modal(result) == "inconsistent"

    @staticmethod
    def _build_formal_findings(state: Any) -> List[FormalFinding]:
        findings = []
        # PL results — #1636: only the keys that the real PL writer actually
        # stores (``formulas``, ``satisfiable``, ``model``, ``axiom_count``,
        # ``query_count``, ``message``) are read. The former keys
        # (``axioms``/``queries``/``results``/``inconsistency_measures``/
        # ``linked_args``) had no producer, so each finding shipped as
        # ``axioms=0 results=`` and the formal channel went silent (#1019).
        # ``formulas`` is the actual asserted formula text — the legitimate
        # content of "axioms" here. ``satisfiable`` is the tri-state verdict.
        for r in getattr(state, "propositional_analysis_results", []):
            if DeepSynthesisAgent._contradictory_translation("PL", r):
                continue
            verdict = DeepSynthesisAgent._verdict_label_pl(r)
            findings.append(
                FormalFinding(
                    logic_type="PL",
                    axioms=list(r.get("formulas", []) or []),
                    queries=[],
                    results=[verdict] if verdict else [],
                    inconsistency_measures={},
                    linked_args=[],
                )
            )
        # FOL results — #1636: the real FOL writer stores ``formulas``,
        # ``consistent`` (None|True|False), ``inferences``, ``confidence``,
        # ``message``. We map ``formulas`` → axioms and ``consistent`` → a
        # tri-state verdict label preserving None vs True vs False.
        for r in getattr(state, "fol_analysis_results", []):
            if DeepSynthesisAgent._contradictory_translation("FOL", r):
                continue
            verdict = DeepSynthesisAgent._verdict_label_fol(r)
            findings.append(
                FormalFinding(
                    logic_type="FOL",
                    axioms=list(r.get("formulas", []) or []),
                    queries=[],
                    results=[verdict] if verdict else [],
                    inconsistency_measures={},
                    linked_args=[],
                )
            )
        # Modal results — #1636: the real Modal writer stores ``formulas``,
        # ``valid`` (None|True|False), ``modalities``, ``message``. Same
        # mapping discipline as PL/FOL.
        for r in getattr(state, "modal_analysis_results", []):
            # #4301: an entry whose base holds no modal operator is not a modal
            # result — the lens was never asked a modal question, so it is not
            # a finding. The note that used to say so (#3121) is gone with it:
            # the reader no longer receives the entry at all.
            if not modal_axis_asked(r):
                continue
            if DeepSynthesisAgent._contradictory_translation("Modal", r):
                continue
            verdict = DeepSynthesisAgent._verdict_label_modal(r)
            results = [verdict] if verdict else []
            findings.append(
                FormalFinding(
                    logic_type="Modal",
                    axioms=list(r.get("formulas", []) or []),
                    queries=[],
                    results=results,
                    inconsistency_measures={},
                    linked_args=[],
                )
            )
        # Belief sets + query log — #2970: only FORMAL belief sets count as
        # formal findings. ``canonical_logic_type`` is the codebase's own
        # boundary: it resolves every spelling a logic producer writes
        # ("Propositional", "fol", "first_order", "modal", …) and answers
        # None for anything that is not a formal logic — "nl" (the
        # natural-language candidates text_to_kb stores since #2970,
        # formerly mislabelled "fol") and "unknown" fall outside. An entry
        # explicitly marked ``is_valid=False`` by its producer is not a
        # formal result either. On the 06/10 doc_A run this loop counted
        # 174 belief sets (87 prose lines + 87 first-token formulas
        # including 7 unparsable) — 96 % of the formal channel was noise.
        belief_sets = getattr(state, "belief_sets", {})
        query_log = getattr(state, "query_log", [])
        for bs_id, bs_data in belief_sets.items():
            if canonical_logic_type(bs_data.get("logic_type")) is None:
                continue
            if bs_data.get("is_valid") is False:
                continue
            related_queries = [q for q in query_log if q.get("belief_set_id") == bs_id]
            findings.append(
                FormalFinding(
                    logic_type=bs_data.get("logic_type", "unknown"),
                    axioms=[bs_data.get("content", "")],
                    queries=[q.get("query", "") for q in related_queries],
                    results=[q.get("raw_result", "") for q in related_queries],
                    linked_args=[],
                )
            )
        return findings

    @staticmethod
    def _build_dung_structure(state: Any) -> DungStructure:
        # #2672: ``dung_frameworks`` holds every formalism, and its first entry
        # is DeLP's sidecar (no arguments) on pipeline runs; the pipeline files
        # its extensions as ``{"extensions": [[...]], ...}`` per
        # ``verification_{sem}`` entry. The shared decoder reads both.
        from argumentation_analysis.reporting.restitution.native_dung import (
            dung_reading,
        )

        df, by_semantics = dung_reading(getattr(state, "dung_frameworks", {}))
        if df is None:
            return DungStructure()
        grounded = by_semantics.get("grounded") or [[]]

        def _count(key: str) -> Optional[int]:
            value = df.get(key)
            return value if isinstance(value, int) else None

        return DungStructure(
            framework_name=df.get("name", ""),
            arguments=df.get("arguments", []),
            attacks=df.get("attacks", []),
            grounded_extension=grounded[0],
            preferred_extensions=by_semantics.get("preferred", []),
            stable_extensions=by_semantics.get("stable", []),
            computed_semantics=sorted(by_semantics),
            interpretation=DeepSynthesisAgent._interpret_dung(df, by_semantics),
            # #3123 — the retention accounting reaches Section 9 instead of
            # dying in the state entry.
            attacks_submitted=_count("attacks_submitted"),
            attacks_retained=_count("attacks_retained"),
        )

    @staticmethod
    def _belief_revision_ran(br: Dict[str, Any]) -> bool:
        """Whether a ``belief_revision_results`` entry records a revision.

        #3178 — the entry is TRI-STATE, and both readers were collapsing it to
        two. A revision the PIPELINE handler ran always yields at least the
        incoming belief (``revised`` = ``original`` + the ``n_not_fallacy_*``
        node — every measured run carries it), so there an EMPTY ``revised`` is
        the not-computed marker and never a contraction of everything. The
        persisted ``degraded: True`` names the reason on entries written since
        the marker was added; older pipeline entries (the R1108 dumps among
        them) carry no marker at all.

        #3184 rework — the rule above holds for ONE of the two producers. The
        conversational producer (``conversational_orchestrator.
        _run_belief_revision_from_state``, ``method="fallacy_contraction"``) is
        pure Python: it has no JVM, no size bound, no not-computed state, and it
        starts from ``revised = list(original)`` removing every belief a fallacy
        targets. When the fallacies cover every belief it writes ``revised: []``
        as a REAL total contraction — which the empty-means-unrun rule turned
        into « NOT COMPUTED » and whose retractions vanished from Section 6.
        So a STATED marker always wins (a producer that knows says what it
        knows), and the empty-means-unrun fallback applies only to an unmarked
        entry whose method is not the always-runs one.
        """
        degraded = br.get("degraded")
        if isinstance(degraded, bool):
            # The producer stated its tri-state: trust it, empty revised or not.
            return not degraded
        if br.get("revised"):
            return True
        return str(br.get("method") or "") == _ALWAYS_RUNS_REVISION_METHOD

    @staticmethod
    def _build_belief_retractions(state: Any) -> List[BeliefRetraction]:
        retractions: List[BeliefRetraction] = []

        # Source 1: JTMS retraction cascade chain (jtms_core →
        # jtms_retraction_chain). #3178 — the producer
        # (``invoke_callables._invoke_jtms`` → ``JTMS.get_retraction_chain``)
        # writes ``{trigger, retracted, cascaded, reason}``. The reader used to
        # ask for ``belief_name`` / ``was_valid`` — keys NO producer writes — so
        # every entry rendered as an unnamed belief. ``retracted`` is the list of
        # names the trigger invalidated: one retraction per name. ``reason``
        # reads « directly set to False » — these beliefs were turned off BY the
        # detected fallacy, never found false by an independent check.
        chain = getattr(state, "jtms_retraction_chain", []) or []
        for entry in chain:
            if not isinstance(entry, dict):
                continue
            trigger = str(entry.get("trigger", ""))
            for name in entry.get("retracted") or []:
                retractions.append(
                    BeliefRetraction(
                        belief_name=str(name),
                        # The retraction is written only when the belief was
                        # TRUE before the cascade (jtms_core.set_belief_validity).
                        was_valid=True,
                        trigger=trigger,
                    )
                )

        # Source 2: AGM belief revision results (conversational_orchestrator
        # _run_belief_revision_from_state → belief_revision_results).
        # #3178 — only a revision that RAN has a contraction to read. Computing
        # ``original - revised`` on an unrun one reads "it contracted every
        # unit" (40 of 40 on the R1108 render) while the run's own measurement —
        # ``minimal_retraction``, cardinality 5 of 45 — says the contradiction
        # stayed confined. The unrun entry contributes no retraction; its
        # measurement reaches the writer through the evidence line.
        from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
            _fallacy_pair_retraction,
        )

        br_results = getattr(state, "belief_revision_results", []) or []
        for br in br_results:
            if (
                not isinstance(br, dict)
                or _fallacy_pair_retraction(br)
                or not DeepSynthesisAgent._belief_revision_ran(br)
            ):
                continue
            original = set(br.get("original", []))
            revised = set(br.get("revised", []))
            contracted = original - revised
            method = br.get("method", "unknown")
            for belief in sorted(contracted):
                retractions.append(
                    BeliefRetraction(
                        belief_name=belief,
                        was_valid=True,
                        trigger=f"{method}_contraction",
                    )
                )

        return retractions

    @staticmethod
    def _belief_revision_line(br: Dict[str, Any]) -> str:
        """Render one ``belief_revision_results`` entry for the briefing.

        #3178 — two readings share this entry, and only one of them is a
        measurement:

        * **the revision ran** (``degraded`` absent or ``False``) — what it
          contracted is ``original - revised``, stated with its denominator;
        * **it did not run** (``degraded: True``: the handler size bound
          refused it, or the JVM was absent) — ``revised: []`` is the
          NOT-COMPUTED marker, never "nothing survived". What the run still
          measured is ``minimal_retraction``, computed JVM-free: the smallest
          set of beliefs whose removal restores consistency (``cardinality``
          of ``base_size``, ``touched_count`` units touched).
        """
        method = br.get("method", "?")
        original = br.get("original") or []
        revised = br.get("revised") or []
        n_original = len(original) if isinstance(original, list) else 0

        if not DeepSynthesisAgent._belief_revision_ran(br):
            reason = str(br.get("absent_reason") or "")
            status = (
                f"NOT COMPUTED ({reason})"
                if reason
                else "NOT COMPUTED (no reason recorded in this entry)"
            )
            line = (
                f"method={method} status={status} — "
                "revised=[] is the not-computed marker, NOT a contraction"
            )
            insight = br.get("minimal_retraction")
            if isinstance(insight, dict):
                cardinality = insight.get("cardinality")
                if (
                    isinstance(cardinality, int)
                    and not isinstance(cardinality, bool)
                    and cardinality >= 0
                ):
                    line += (
                        f"; minimal retraction: cardinality {cardinality} of "
                        f"{insight.get('base_size', '?')}, "
                        f"{insight.get('touched_count', '?')} units touched"
                    )
                    options_total = insight.get("options_total")
                    if isinstance(options_total, int) and options_total > 1:
                        line += f" ({options_total} equally-minimal options)"
                else:
                    refusal = str(insight.get("refusal") or "unavailable")
                    line += f"; minimal retraction NOT computed ({refusal})"
            else:
                line += "; minimal retraction NOT computed (insight absent)"
            return line

        contracted = sorted(set(original) - set(revised))
        return (
            f"method={method} contracted={contracted} "
            f"({len(contracted)} of {n_original})"
        )

    @staticmethod
    def _build_counter_arguments(state: Any) -> List[CounterArgumentEntry]:
        # #1942: ``overall`` is a SUM over the evaluated virtues, and the
        # denominator varies post-#1923 — a weak verdict reads the fraction
        # of the applicable maximum, never the raw sum against 5.0.
        from argumentation_analysis.plugins.narrative_synthesis_plugin import (
            QUALITY_WEAK_FRACTION,
            quality_fraction,
        )

        cas = printable_counters(getattr(state, "counter_arguments", []))
        weak_args = set()
        # Identify weak arguments from quality scores
        quality = getattr(state, "argument_quality_scores", {})
        for arg_id, scores in quality.items():
            fraction = quality_fraction(scores)
            if fraction is not None and fraction < QUALITY_WEAK_FRACTION:
                weak_args.add(arg_id)

        entries = []
        for ca in cas:
            ca_id = ca.get("id", "")
            entries.append(
                CounterArgumentEntry(
                    counter_id=ca_id,
                    original_arg=ca.get("original_argument", ""),
                    counter_content=ca.get("counter_content", ""),
                    strategy=ca.get("strategy", ""),
                    score=_stored_mark(ca.get("score")),
                    criteria_scores=ca.get("criteria_scores", {}),
                    targets_weakest=any(
                        a in weak_args for a in ca.get("target_arg_ids", [])
                    ),
                )
            )
        return entries

    @staticmethod
    def _build_cross_text_parallels(state: Any) -> List[CrossTextParallel]:
        parallels = getattr(state, "cross_text_parallels", [])
        if parallels:
            return [CrossTextParallel(**p) for p in parallels]
        return []

    @staticmethod
    def _cross_text_parallels_status(state: Any) -> str:
        """Say whether a producer computed Section 8 for this state (#2344).

        The state field is present only once a phase has written it, so its
        presence is the signal: ``"computed"`` (possibly with nothing found)
        versus ``"not_computed"``. No phase writes it yet, so an empty list
        alone cannot tell "none found" from "never looked".
        """
        if hasattr(state, "cross_text_parallels"):
            return "computed"
        return "not_computed"

    @staticmethod
    def _build_convergent_verdicts(state: Any) -> tuple:
        """Compute cross-method convergence verdicts (Track DD #637).

        Delegates to ``build_convergent_synthesis`` (Track BB #634) and maps its
        output onto ``ConvergentVerdict`` records ordered by descending
        convergence strength. Returns ``(verdicts, conclusion)``.
        """
        from argumentation_analysis.plugins.narrative_synthesis_plugin import (
            build_convergent_synthesis,
        )

        try:
            synthesis = build_convergent_synthesis(state)
        except Exception as e:  # never let synthesis crash report generation
            logger.warning(f"Convergence computation failed: {e}")
            return [], ""

        verdicts_dict = synthesis.get("convergent_verdicts", {})
        insights = synthesis.get("emergent_insights", [])
        ordered = sorted(
            verdicts_dict.items(), key=lambda kv: kv[1]["score"], reverse=True
        )
        verdicts = []
        for (arg_id, data), statement in zip(ordered, insights):
            # #3145: the methods a verdict may call independent are the
            # independent ones — derived (JTMS echo) and gated (vacuous
            # counter) signals live in cited_signals, never here.
            methods = [m for m, _ in data["independent_signals"]]
            verdicts.append(
                ConvergentVerdict(
                    arg_id=arg_id,
                    score=data["score"],
                    methods=methods,
                    statement=statement,
                )
            )
        return verdicts, synthesis.get("conclusion", "")

    # ------------------------------------------------------------------
    # Markdown rendering
    # ------------------------------------------------------------------

    @staticmethod
    def render_markdown(report: DeepSynthesisReport) -> str:
        """Render the full report as markdown."""
        sections = []

        # Header
        sections.append(f"# Deep Analysis Report — {report.source_overview.opaque_id}")
        sections.append(f"_Generated: {report.report_timestamp}_  ")
        sections.append(f"_Sections populated: {report.sections_populated}/9_  ")
        sections.append(f"_State fields consumed: {report.total_state_fields}_\n")

        # S1 — Source overview
        so = report.source_overview
        sections.append("## 1. Source Overview\n")
        sections.append(f"| Field | Value |")
        sections.append(f"|-------|-------|")
        sections.append(f"| Opaque ID | `{so.opaque_id}` |")
        sections.append(f"| Era | {so.era} |")
        sections.append(f"| Language | {so.language} |")
        sections.append(f"| Discourse type | {so.discourse_type} |")
        sections.append(
            f"| Length | {so.length_chars:,} chars / {so.length_words:,} words |\n"
        )
        if so.contextual_frame:
            sections.append(f"{so.contextual_frame}\n")

        # S2 — Argument map
        sections.append("## 2. Argument Map\n")
        if report.argument_map:
            sections.append("| ID | Description | Attacked by |")
            sections.append("|----|-------------|-------------|")
            for a in report.argument_map:
                desc = a.description[:100] + ("..." if len(a.description) > 100 else "")
                attacked = ", ".join(a.attacked_by) if a.attacked_by else "—"
                sections.append(f"| `{a.arg_id}` | {desc} | {attacked} |")
            sections.append("")
        else:
            sections.append("_No arguments identified in this analysis._\n")

        # S3 — Fallacy diagnosis
        sections.append("## 3. Fallacy Diagnosis by Family\n")
        if report.fallacy_diagnoses:
            for f in report.fallacy_diagnoses:
                sections.append(
                    f"### {f.fallacy_id}: {f.family} — `{f.taxonomy_path}`\n"
                )
                # #3180 — a reported detection is surfaced with its third-party
                # author, never presented as one of the speaker's moves.
                if is_reported_move(f):
                    party = f.move_author_label.strip() or "un tiers non nommé"
                    sections.append(
                        "> **Auteur du geste** : un tiers rapporté "
                        f"(« {party} ») — le texte le dénonce ou le cite, "
                        "le locuteur ne le commet pas.\n"
                    )
                if f.textual_span:
                    textual_span = " ".join(f.textual_span.split())
                    sections.append(f'> **Textual span**: "{textual_span}"\n')
                else:
                    sections.append(
                        "> **Textual span**: _No verified document passage._\n"
                    )
                sections.append(f"{f.commentary}\n")
                if f.impacted_args:
                    sections.append(
                        f"_Impacts: {', '.join(f'`{a}`' for a in f.impacted_args)}_\n"
                    )
        else:
            sections.append("_No fallacies detected in this analysis._\n")

        # S4 — Formal method findings
        sections.append("## 4. Formal-Method Findings\n")
        if report.formal_findings:
            for i, ff in enumerate(report.formal_findings, 1):
                sections.append(f"### Finding {i}: {ff.logic_type}\n")
                if ff.axioms:
                    sections.append("**Axioms:**")
                    for ax in ff.axioms:
                        sections.append(f"- `{ax}`")
                    sections.append("")
                if ff.queries:
                    sections.append("**Queries:**")
                    for q in ff.queries:
                        sections.append(f"- `{q}`")
                    sections.append("")
                if ff.results:
                    sections.append("**Results:**")
                    for r in ff.results:
                        sections.append(f"- {r}")
                    sections.append("")
                if ff.inconsistency_measures:
                    sections.append(
                        f"**Inconsistency measures:** `{ff.inconsistency_measures}`\n"
                    )
                if ff.linked_args:
                    sections.append(
                        f"_Linked to arguments: {', '.join(f'`{a}`' for a in ff.linked_args)}_\n"
                    )
        else:
            sections.append("_No formal findings in this analysis._\n")

        # S5 — Dung dialectical structure
        sections.append("## 5. Dialectical Structure (Dung)\n")
        ds = report.dung_structure
        if ds and ds.arguments:
            sections.append(
                f"**Framework**: {ds.framework_name} ({len(ds.arguments)} arguments, {len(ds.attacks)} attacks)\n"
            )
            if ds.attacks:
                sections.append("**Attack relations:**")
                for atk in ds.attacks:
                    sections.append(f"- `{atk[0]}` → `{atk[1]}`")
                sections.append("")
            if ds.grounded_extension:
                sections.append(
                    f"**Grounded extension**: {', '.join(f'`{a}`' for a in ds.grounded_extension)}\n"
                )
            if ds.preferred_extensions:
                sections.append("**Preferred extensions:**")
                for ext in ds.preferred_extensions:
                    sections.append(f"- {', '.join(f'`{a}`' for a in ext)}")
                sections.append("")
            if ds.stable_extensions:
                sections.append("**Stable extensions:**")
                for ext in ds.stable_extensions:
                    sections.append(f"- {', '.join(f'`{a}`' for a in ext)}")
                sections.append("")
            if ds.interpretation:
                sections.append(f"{ds.interpretation}\n")
        else:
            sections.append("_No Dung framework computed in this analysis._\n")

        # S6 — Belief revision trace
        sections.append("## 6. Belief Revision Trace\n")
        if report.belief_retractions:
            for br in report.belief_retractions:
                status = "valid" if br.was_valid else "invalid"
                sections.append(
                    f"- **{br.belief_name}** (was {status}): retracted because _{br.trigger}_"
                )
            sections.append("")
        else:
            # #4224: an echo of the fallacy detector is filtered upstream, so the
            # sentence must stay true when a retraction WAS computed.
            sections.append(
                "_No belief retraction beyond the units the fallacy detection "
                "already flagged._\n"
            )

        # S7 — Counter-arguments
        sections.append("## 7. Counter-Arguments\n")
        if report.counter_arguments:
            sections.append("| ID | Strategy | Score | Targets weakest | Content |")
            sections.append("|----|----------|-------|-----------------|---------|")
            for ca in report.counter_arguments:
                content = ca.counter_content[:80] + (
                    "..." if len(ca.counter_content) > 80 else ""
                )
                weakest = "Yes" if ca.targets_weakest else "No"
                # #4279 — no mark is printed as none; no number stands in.
                mark = f"{ca.score:.2f}" if ca.score is not None else "no mark"
                sections.append(
                    f"| `{ca.counter_id}` | {ca.strategy} | {mark} | {weakest} | {content} |"
                )
            sections.append("")
        else:
            sections.append("_No counter-arguments generated in this analysis._\n")

        # S8 — Cross-text parallels
        sections.append("## 8. Cross-Text Rhetorical Parallels\n")
        if report.cross_text_parallels:
            for p in report.cross_text_parallels:
                sections.append(
                    f"- **{p.corpus_x}** ↔ **{p.corpus_y}** ({p.parallel_type}): "
                    f'"{p.move_x[:60]}..." ↔ "{p.move_y[:60]}..."'
                )
                if p.commentary:
                    sections.append(f"  _{p.commentary}_")
            sections.append("")
        else:
            # #2344: say why the section is empty, and only what the report knows.
            status = report.cross_text_parallels_status or "not_computed"
            if status == "computed":
                sections.append("_No cross-text parallels found in this analysis._\n")
            elif status == "not_computed":
                sections.append(
                    "_Cross-text parallels not computed: no phase of this pipeline "
                    "produces them yet._\n"
                )
            else:
                raise ValueError(
                    f"cross_text_parallels_status={status!r} is not one of "
                    "'computed', 'not_computed'"
                )

        # Convergent verdicts (Track DD #637) — cross-method agreement, rendered
        # from the structured field so it appears regardless of synthesis path.
        sections.append("## Convergent Verdicts (cross-method agreement)\n")
        if report.convergent_verdicts:
            if report.convergence_prose:
                # Track GG #644 — citation-rich LLM narration grounded in the
                # verdicts. The structured statements remain available via
                # report.convergent_verdicts for downstream/JSON consumers.
                sections.append(report.convergence_prose)
                sections.append("")
            else:
                for v in report.convergent_verdicts:
                    sections.append(v.statement)
                    sections.append("")
            if report.convergence_conclusion:
                sections.append(f"**Conclusion** : {report.convergence_conclusion}\n")
        else:
            sections.append(
                "_No argument was independently flagged by two or more methods — "
                "the argumentative structure resists cross-method scrutiny._\n"
            )

        # Adjudication (Track NN #659) — grounded vs claimed families
        sections.append("## Adjudication: Claimed vs Grounded Fallacy Families\n")
        if report.adjudication_table:
            sections.append("| Family | Status | Evidence |")
            sections.append("|--------|--------|----------|")
            for row in report.adjudication_table:
                icon = "✅" if row["status"] == "grounded" else "⚠️"
                sections.append(
                    f"| {row['family']} | {icon} {row['status']} | {row['evidence']} |"
                )
            sections.append("")
        else:
            sections.append("_No fallacy families to adjudicate._\n")

        # FB-18 Mode A (#1039) — grounded transversal synthesis. Rendered
        # before the final synthesis; when unavailable, say so explicitly.
        sections.append("## Grounded Transversal Synthesis (FB-18)\n")
        if report.grounded_synthesis:
            sections.append(report.grounded_synthesis)
            sections.append("")
        else:
            status = report.grounded_synthesis_status or "not attempted"
            sections.append(
                f"_Grounded transversal synthesis {status} — no LLM-grounded "
                f"cross-artifact synthesis was produced for this analysis._\n"
            )
        if report.value_gates:
            vg = report.value_gates
            sections.append("**Value gates:**")
            for gate in (
                "vg1_citation_density",
                "vg2_state_guard",
                "vg3_no_boilerplate",
                "vg4_transversal_insight",
            ):
                verdict = vg.get(gate, {})
                icon = "✅" if verdict.get("pass") else "❌"
                sections.append(f"- {icon} `{gate}`")
            sections.append("")

        # S9 — Final synthesis (FB-31 #1108: fail-loud). When the LLM did not
        # produce a synthesis, surface the explicit status — mirroring the
        # grounded-synthesis block above — instead of dressing up counts as a
        # template synthesis (the determinization residue #1109 removed).
        sections.append("## 9. Final Synthesis\n")
        if report.final_synthesis:
            sections.append(report.final_synthesis)
            sections.append("")
        else:
            status = report.final_synthesis_status or "not generated"
            sections.append(
                f"_Final synthesis {status} — no LLM-conducted synthesis "
                f"was produced for this analysis._\n"
            )

        return "\n".join(sections)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _fallacy_family(fallacy_type: str) -> str:
        """Map a free-text fallacy label to its taxonomic family.

        The per-argument detector emits free-text leaf names (bilingual FR/EN,
        e.g. "Sophisme génétique", "causal oversimplification", "appel au
        peuple") rather than a taxonomy_pk, so the report must re-derive the
        family here. The previous 11-keyword English-only map sent ~90% of real
        detections to "other" — every dense-corpus report was a wall of
        `fallacy/other/...`, which reads worse to a jury than a one-shot naming
        recognizable families. This bilingual table covers the labels the
        detector actually produces. Rules are checked in order and the first
        matching substring wins, so disambiguating multi-word keys are placed
        before the generic ones they contain (e.g. "appel au peuple" before the
        bare "appel" relevance catch-all; the inductive/causal/presumption
        blocks precede the relevance block so "appel à l'anecdote" resolves to
        inductive and "appel aux conséquences" to presumption).
        """
        ft = fallacy_type.lower()
        rules = [
            # presumption (precedes "nature"/"naturalistic" → relevance)
            ("is→ought", "presumption"),
            ("is-ought", "presumption"),
            ("faux dilemme", "presumption"),
            ("false dilemma", "presumption"),
            ("false dichotomy", "presumption"),
            ("homme de paille", "presumption"),
            ("straw", "presumption"),
            ("pétition de principe", "presumption"),
            ("begging", "presumption"),
            ("circular", "presumption"),
            ("enthym", "presumption"),
            ("package", "presumption"),
            ("conséquences", "presumption"),
            ("consequences", "presumption"),
            ("fin justifie", "presumption"),
            # causal
            ("simplification causale", "causal"),
            ("causal oversimplification", "causal"),
            ("causalité", "causal"),
            ("false cause", "causal"),
            ("fausse cause", "causal"),
            ("post hoc", "causal"),
            ("temporalité-cause", "causal"),
            ("pente", "causal"),
            ("slippery", "causal"),
            ("complot", "causal"),
            ("conspiracy", "causal"),
            # inductive
            ("généralisation", "inductive"),
            ("generaliz", "inductive"),
            ("hasty", "inductive"),
            ("anecdote", "inductive"),
            ("anecdotal", "inductive"),
            ("regroupement", "inductive"),
            ("clustering", "inductive"),
            ("cherry", "inductive"),
            ("suppression des preuves", "inductive"),
            ("comparaison trompeuse", "inductive"),
            ("false analogy", "inductive"),
            ("fausse analogie", "inductive"),
            # relevance
            ("génétique", "relevance"),
            ("genetic", "relevance"),
            ("ad hominem", "relevance"),
            ("attaque personnelle", "relevance"),
            ("appel à l'émotion", "relevance"),
            ("appel a l'emotion", "relevance"),
            ("appeal to emotion", "relevance"),
            ("appel à la peur", "relevance"),
            ("appeal to fear", "relevance"),
            ("appel au peuple", "relevance"),
            ("ad populum", "relevance"),
            ("bandwagon", "relevance"),
            ("appel à l'autorité", "relevance"),
            ("appeal to authority", "relevance"),
            ("nature", "relevance"),
            ("naturalistic", "relevance"),
            ("scapegoat", "relevance"),
            ("red herring", "relevance"),
            ("hareng rouge", "relevance"),
            ("tu quoque", "relevance"),
            ("appel", "relevance"),
            ("appeal", "relevance"),
            # ambiguity
            ("equivocation", "ambiguity"),
            ("équivoque", "ambiguity"),
            ("amphiboly", "ambiguity"),
            ("amphibologie", "ambiguity"),
            ("tromperie implicite", "ambiguity"),
            ("étiquetage", "ambiguity"),
            ("mislabel", "ambiguity"),
        ]
        for kw, family in rules:
            if kw in ft:
                return family
        return "other"

    @staticmethod
    def _interpret_dung(
        df: Dict[str, Any], by_semantics: Dict[str, List[List[str]]]
    ) -> str:
        args = df.get("arguments", [])
        attacks = df.get("attacks", [])
        grounded = (by_semantics.get("grounded") or [[]])[0]
        if not args:
            return ""
        lines = [
            f"The framework contains {len(args)} arguments and {len(attacks)} attacks."
        ]
        if not by_semantics:
            lines.append(
                "No extension was computed for it in this analysis, so no argument "
                "is reported as accepted or rejected."
            )
        if grounded:
            lines.append(
                f"The grounded extension contains {len(grounded)} argument(s): "
                f"{', '.join(grounded)}. These are the arguments that survive all attacks."
            )
        return " ".join(lines)

    @staticmethod
    def _count_state_fields(state: Any) -> int:
        count = 0
        for attr in DeepSynthesisAgent.ARTIFACT_FIELDS:
            val = getattr(state, attr, None)
            if val:
                count += len(val)
        return count

    @staticmethod
    def count_populated_artifact_fields(state: Any) -> int:
        """FB-18 VG-2 — number of distinct non-empty artifact fields in state.

        Counts FIELDS (not entries): a state with 50 arguments but nothing
        else still scores 1. The deep-synthesis phase requires >= 3 populated
        fields to produce a grounded synthesis; below that, the callable
        fails explicitly instead of emitting boilerplate (#1019 fail-loud).
        """
        return sum(
            1
            for attr in DeepSynthesisAgent.ARTIFACT_FIELDS
            if getattr(state, attr, None)
        )

    @staticmethod
    def _count_populated_sections(report: DeepSynthesisReport) -> int:
        n = 0
        if report.source_overview.length_chars > 0:
            n += 1
        if report.argument_map:
            n += 1
        if report.fallacy_diagnoses:
            n += 1
        if report.formal_findings:
            n += 1
        if report.dung_structure and report.dung_structure.arguments:
            n += 1
        if report.belief_retractions:
            n += 1
        if report.counter_arguments:
            n += 1
        if report.cross_text_parallels:
            n += 1
        if report.final_synthesis:
            n += 1
        return n

    @staticmethod
    def _build_adjudication_table(
        fallacy_diagnoses: List[FallacyDiagnosis],
        convergent_verdicts: List[ConvergentVerdict],
    ) -> List[Dict[str, str]]:
        """Track NN #659 — adjudicate claimed vs grounded fallacy families.

        For each detected family, decide:
        - 'grounded': at least one per-argument detection targets an argument
          that also appears in a convergent verdict (cross-method confirmed).
        - 'claimed': detected, but no per-argument anchor with convergence
          (wide-net only, or per-arg but without cross-method support).
        """
        converged_args: Dict[str, ConvergentVerdict] = {
            v.arg_id: v for v in convergent_verdicts
        }
        family_entries: Dict[str, List[FallacyDiagnosis]] = {}
        for fd in fallacy_diagnoses:
            # #3180 — a reported family is another party's move, not a family
            # of this discourse: it is not adjudicated as claimed/grounded.
            if not is_speaker_move(fd):
                continue
            family_entries.setdefault(fd.family, []).append(fd)

        rows: List[Dict[str, str]] = []
        for family in sorted(family_entries):
            entries = family_entries[family]
            grounded_args = [
                a for fd in entries for a in fd.impacted_args if a in converged_args
            ]
            if grounded_args:
                best = grounded_args[0]
                v = converged_args[best]
                evidence = (
                    f"`{best}` — {v.score} independent method(s): "
                    f"{', '.join(v.methods)}"
                )
                rows.append(
                    {"family": family, "status": "grounded", "evidence": evidence}
                )
            else:
                per_arg_ids = sorted({a for fd in entries for a in fd.impacted_args})
                if per_arg_ids:
                    evidence = (
                        f"per-argument detection "
                        f"(`{'`, `'.join(per_arg_ids)}`) — no cross-method confirmation"
                    )
                else:
                    evidence = "wide-net (whole-text) detection only — no argument-level anchor"
                rows.append(
                    {"family": family, "status": "claimed", "evidence": evidence}
                )
        return rows

    # ------------------------------------------------------------------
    # FB-18 Mode A (#1039) — grounded transversal synthesis
    # ------------------------------------------------------------------

    @staticmethod
    def _max_over_population(pairs: List[Any], label: str) -> str:
        """The true maximum over ALL items, with the ids that hold it (#3155).

        A maximum read off the capped lines is the maximum of a PREFIX: the
        R1107 render called 0.565 « the highest-scoring counter-argument »
        while ca_22 and ca_38 hold 0.59 among the 40 items, six of them at
        0.565. ``label`` names the ranked quantity (« score », « overall »).
        """
        scored: List[Any] = []
        for pair in pairs:
            try:
                unit_id, value = pair
                scored.append((float(value), str(unit_id)))
            except (TypeError, ValueError):
                continue
        if not scored:
            return ""
        best = max(score for score, _ in scored)
        holders = sorted(unit_id for score, unit_id in scored if score == best)
        shown = ", ".join(holders[:4])
        if len(holders) > 1:
            # #3329 — naming every holder is not saying that the top is
            # SHARED. The writer read « = 0.565 (ca_14, ca_29) », kept one
            # id and wrote « le contre-argument le mieux noté » (R1130a).
            more = f", and {len(holders) - 4} more" if len(holders) > 4 else ""
            return (
                f"max {label} over all = {best}, tied: {shown}{more} — a "
                "superlative names every holder or says « à égalité »"
            )
        return f"max {label} over all = {best} ({shown})"

    @staticmethod
    def _rounded_quality(value: Any) -> str:
        """The score as the writer reads it (#3357): no float noise.

        ``overall`` is a SUM over the evaluated virtues (#1942), so a penalised
        score arrives as ``1.8000000000000003``. Nothing downstream parses that
        string, and the extra digits are arithmetic residue, not precision the
        measurement carries. Ints and non-numbers keep their own spelling, so a
        line that printed ``overall=3`` still does.
        """
        if isinstance(value, bool):
            return str(value)
        if isinstance(value, int):
            return str(value)
        if isinstance(value, float):
            return f"{round(value, 2)}"
        return str(value)

    @staticmethod
    def _quality_line(entry: Any) -> str:
        """The unit's quality line: the score ON ITS SCALE (#3394), stating
        the #289 penalty when it applied.

        The state stores ``overall`` FALLACY-ADJUSTED (#289) beside the
        evaluator's penalty record (#3133: ``original_score``,
        ``penalty_factor``, ``fallacies``). The briefing printed only the
        adjusted sum, so a unit measured 4.5 and penalised to 1.8 reached the
        writer as ``overall=1.8000000000000003`` — the penalty invisible, and
        no way to tell that score from a unit that simply scored 1.8. Both
        judgements are already in the record, so the line states both when the
        record carries an applied penalty, plus the rule that pairs them: a
        penalised score is not comparable with an unpenalised one.

        #3394 (R1143) — the figure rides its own ceiling: ``overall`` is a
        SUM over the evaluated virtues (#1942) and ``len(scores)`` is that
        count, so the writer receives « 1,80 sur 9 », never the bare number
        (the rendered instance of ask 1 was « score brut 0,58 »). An entry
        with no ``scores`` map has an unmeasurable ceiling and keeps the bare
        spelling — a scale without its denominator is invented (anti-#1019).

        ``penalty_factor`` is the RATE the producer subtracted, not the ratio
        it kept (``invoke_callables.py``: ``penalty = min(0.3 * n, 0.6)``,
        ``note = original - original * penalty``), so the reduction is
        ``penalty_factor × 100`` — the convention the producer already prints
        at ``invoke_callables.py`` (``penalty={penalty_factor:.0%}``).
        """
        if not isinstance(entry, dict):
            return f"overall={entry}"
        raw = entry.get("overall", "?")
        scores = entry.get("scores")
        n_terms = len(scores) if isinstance(scores, dict) and scores else None
        overall_value: Optional[float] = (
            float(raw)
            if isinstance(raw, (int, float)) and not isinstance(raw, bool)
            else None
        )
        penalty = entry.get("fallacy_penalty")
        if not (isinstance(penalty, dict) and penalty.get("applied")):
            scaled = sum_on_its_maximum(overall_value, n_terms)
            return f"overall={scaled}" if scaled else f"overall={raw}"
        tail = "score penalise, non comparable aux scores sans penalite"
        original = penalty.get("original_score")
        before: Optional[float] = (
            float(original)
            if isinstance(original, (int, float)) and not isinstance(original, bool)
            else None
        )
        figure = penalised_sum_on_its_maximum(overall_value, before, n_terms)
        head = f"overall={figure}" if figure else f"overall={raw}"
        detail: List[str] = []
        # The pre-penalty value rides inside the figure when the scale
        # printed; it keeps its own « mesure » segment only on the bare
        # fallback, so no branch states it twice.
        if before is not None and not figure:
            detail.append(f"mesure {DeepSynthesisAgent._rounded_quality(original)}")
        factor = penalty.get("penalty_factor")
        rate: Optional[int] = None
        if isinstance(factor, (int, float)) and not isinstance(factor, bool):
            rate = round(float(factor) * 100)
        reduction = f"-{rate}%" if rate is not None else ""
        fallacies = penalty.get("fallacies")
        if isinstance(fallacies, list) and fallacies:
            count = len(fallacies)
            reduction = (
                f"{reduction} pour" if reduction else "pour"
            ) + f" {count} sophisme{'s' if count > 1 else ''}"
        if reduction:
            detail.append(reduction)
        if detail:
            return f"{head} ({', '.join(detail)} ; {tail})"
        return f"{head} ({tail})"

    @staticmethod
    def _population_notes(
        state: Any,
        report: Optional[DeepSynthesisReport],
        max_items_per_field: int,
    ) -> List[str]:
        """One line per TRUNCATED field: how many of how many (#3155).

        The briefing caps several fields without a denominator, so the writer
        reads the shown prefix as the whole population. A field whose
        population fits the cap is untouched (the issue's control: a state
        with 10 counter-arguments leaves the briefing unchanged). The two
        budget-selected fields (``identified_arguments``,
        ``identified_fallacies``) already state theirs through
        ``analysis_coverage`` (``synthesis_args`` / ``synthesis_fallacies``),
        so they carry no line here.
        """
        notes: List[str] = []

        def _note(field: str, population: int, detail: str = "") -> None:
            if population <= max_items_per_field:
                return
            line = (
                f"- {field}: {max_items_per_field} of {population} shown "
                f"(cap {max_items_per_field} per field)"
            )
            if detail:
                line += f"; {detail}"
            notes.append(line)

        for field in (
            "propositional_analysis_results",
            "fol_analysis_results",
            "modal_analysis_results",
            "jtms_retraction_chain",
            "belief_revision_results",
        ):
            entries = getattr(state, field, []) or []
            if isinstance(entries, list):
                # #4301: the modal population is the one the lens was asked
                # about — a truncation notice about entries that are never
                # shown would name a field the reader does not receive.
                population = (
                    len(modal_results_asked(entries))
                    if field == "modal_analysis_results"
                    else len(entries)
                )
                _note(field, population)

        from argumentation_analysis.agents.core.reading import defining_moves

        _note("defining_moves", len(defining_moves(state)))

        dung = getattr(state, "dung_frameworks", {}) or {}
        if isinstance(dung, dict):
            _note("dung_frameworks", len(dung))

        counters = getattr(state, "counter_arguments", []) or []
        if isinstance(counters, list):
            _note(
                "counter_arguments",
                len(counters),
                DeepSynthesisAgent._max_over_population(
                    [
                        (ca.get("id", "ca"), ca.get("score"))
                        for ca in counters
                        if isinstance(ca, dict)
                    ],
                    "score",
                ),
            )

        quality = getattr(state, "argument_quality_scores", {}) or {}
        if isinstance(quality, dict):
            # #3364 — a penalised ``overall`` (#289) and a plain one are not
            # the same measure. When the population mixes them, the ranking
            # reads the unpenalised value the #3133 record carries, so every
            # unit competes on one quantity and the label names it; an
            # applied penalty without a readable ``original_score`` falls
            # back to the entry's own ``overall`` rather than dropping the
            # unit — the maximum is over ALL items (#3155). A population
            # with no applied penalty keeps the line byte-identical.
            q_pairs: List[Any] = []
            penalised = False
            for arg_id, scores in quality.items():
                if isinstance(scores, dict):
                    penalty = scores.get("fallacy_penalty")
                    if isinstance(penalty, dict) and penalty.get("applied"):
                        penalised = True
                        original = penalty.get("original_score")
                        if isinstance(original, (int, float)) and not isinstance(
                            original, bool
                        ):
                            q_pairs.append((arg_id, original))
                        else:
                            q_pairs.append((arg_id, scores.get("overall")))
                    else:
                        q_pairs.append((arg_id, scores.get("overall")))
                else:
                    q_pairs.append((arg_id, scores))
            _note(
                "argument_quality_scores",
                len(quality),
                DeepSynthesisAgent._max_over_population(
                    q_pairs,
                    "mesure hors penalite" if penalised else "overall",
                ),
            )

        if report is not None:
            verdicts = getattr(report, "convergent_verdicts", []) or []
            _note(
                "convergent_verdicts",
                len(verdicts),
                DeepSynthesisAgent._max_over_population(
                    [(v.arg_id, v.score) for v in verdicts], "score"
                ),
            )

        return notes

    @staticmethod
    def _convergence_combination_note(
        shown: List[ConvergentVerdict],
    ) -> List[str]:
        """#3164 — what the per-unit convergence rows actually share.

        Every row is correct on its own unit. The defect was the writer reading
        several rows as one coincidence and citing them all under a sentence
        none of them supports. The union of the per-unit method sets is carried
        by no unit here, and the writer can only generalise over it if nothing
        says so.
        """
        if len(shown) < 2:
            return []
        union = sorted({method for v in shown for method in v.methods})
        carriers = [v.arg_id for v in shown if set(union) <= set(v.methods)]
        combos: Dict[Tuple[str, ...], int] = {}
        for v in shown:
            key = tuple(sorted(v.methods))
            combos[key] = combos.get(key, 0) + 1
        out: List[str] = []
        if not carriers:
            out.append(
                f"  - NO unit carries the {len(union)} methods cited above "
                f"({', '.join(union)}). Each row is the PARTIAL set of ITS OWN "
                "unit: listing these methods as one bundle over these units "
                "reads a UNION as an INTERSECTION."
            )
        observed = " ; ".join(
            "{" + ", ".join(key) + "}" + f" x {count}"
            for key, count in sorted(combos.items(), key=lambda kv: (-kv[1], kv[0]))
        )
        out.append(f"  - combinations actually observed: {observed}.")
        return out

    @staticmethod
    def build_artifact_briefing(
        state: Any,
        report: Optional[DeepSynthesisReport] = None,
        max_items_per_field: int = 15,
        max_chars_per_item: int = 220,
        deanonymized: bool = False,
    ) -> str:
        """Build the FB-18 'intelligence briefing' of verified artifacts.

        Every line is prefixed with its citation key ``[artifact:field.key]``
        so the LLM can cite it verbatim. ``identified_arguments`` lines carry
        the units' discourse text, capped (#2967): a unit the writer is asked
        to discuss gets its text whole up to the cited budget; every other
        item keeps ``max_chars_per_item``, and every cut carries a visible
        marker — no silent slices.

        #3336 — ``deanonymized=True`` prepends the LIGNE LOCUTEUR: the acts'
        own line (``speaker_record.format_speaker_line``), same value and
        same provenance tag, wired from the single source the acts read. The
        default (``False``) leaves the briefing byte-for-byte what every
        existing caller receives.
        """
        lines: List[str] = ["DOSSIER D'ARTEFACTS (cite keys verbatim):"]
        if deanonymized:
            lines.append(
                "LIGNE LOCUTEUR (désigne le locuteur par le nom que donne cette "
                "ligne) : "
                f"{format_speaker_line(build_speaker_record(state))}"
            )
        # #3390 — the fiction arena travels to the writer as a stated frame,
        # once: the characters argue, the author does not assert. Without
        # this line the cycle-0 synthesis aggregated a play's characters into
        # « le discours attribué à <auteur> ».
        _arena = build_arena_record(state)
        if is_fiction_arena(_arena):
            lines.append(
                "ARÈNE DE FICTION : les sophismes et arguments listés sont "
                "ceux des PERSONNAGES — l'auteur ne les asserte pas ; "
                "n'agrège jamais leurs gestes dans « le discours de » "
                "l'auteur."
            )

        def _add(
            field_name: str,
            key: Any,
            summary: str,
            cap: Optional[int] = None,
            note: str = "",
        ) -> None:
            # #2967 Expected 3: the briefing's cut was a bare silent slice;
            # it now cuts at a boundary with the same visible marker as the
            # Act II plugin, and a cited item may carry a wider budget.
            budget = max_chars_per_item if cap is None else cap
            text = " ".join(str(summary).split())
            # #3390 — the attribution note rides AFTER the cut, never through
            # it: the budget bounds the document text, and a note truncated
            # by it would lose the very attribution the line exists to carry.
            clause = f" — {note}" if note else ""
            lines.append(
                f"[artifact:{field_name}.{key}] "
                f"{truncate_at_boundary(text, budget)}{clause}"
            )

        # #2850 §3.3: the per-field budget spends STRATIFIED over the text
        # (select_for_budget on the merged population), not on the first
        # items in insertion order — the same wiring as the invoke-layer
        # sites. Fallacies inherit their TARGET argument's offset; a fallacy
        # without a resolvable target is a named-absence unit that fills
        # leftover budget, never a band. A non-empty args dict always yields
        # a population, so the old head slices are dead code, removed.
        from argumentation_analysis.orchestration.selection import (
            SelectableUnit,
            budget_priority_record,
            budgeted_selection,
            merged_population_units,
            select_for_budget,
            state_text_length,
        )

        _syn_units = merged_population_units(state)
        # #3390 — the units' provenance is read by the argument lines below
        # (whose position the unit carries) and by the fallacy lines after
        # (which inherit their target's provenance): one read, two consumers.
        _prov = getattr(state, "argument_provenance", {}) or {}
        if not isinstance(_prov, dict):
            _prov = {}
        if _syn_units:
            # #4081 — with the budget-priority arm, the central claims are
            # seated first at the same per-field budget; the fallacy lines
            # below stay on ``select_for_budget`` (a fallacy population, not
            # a passage lens, is out of #4081's list).
            _syn_args_selection = budgeted_selection(
                state, _syn_units, max_items_per_field
            )
            # #2967 — the budget is an allocation: a cited unit (attack
            # target, counter target, governance winner) reaches the writer
            # whole up to the cited budget; the others keep the short cap.
            _cited = cited_unit_ids(state)
            for u in _syn_args_selection.selected:
                # #3390 — whose position the unit carries, when the
                # extraction stated it: the writer cannot aggregate a
                # reported position into the speaker's own moves. Absent =
                # not stated, and prints nothing (#1019). #3919 — the pair is
                # read on the document's own fact: a unit filed
                # ``editorial`` outside every note prints nothing.
                _unit_author, _unit_label = author_pair_on_document(
                    state, _prov.get(u.unit_id) or {}, u.unit_id
                )
                _unit_note = move_author_note(
                    {"move_author": _unit_author, "move_author_label": _unit_label}
                )
                _add(
                    "identified_arguments",
                    u.unit_id,
                    u.text,
                    cap=CITED_UNIT_TEXT_CAP if u.unit_id in _cited else None,
                    note=_unit_note,
                )
            if hasattr(state, "record_analysis_coverage"):
                state.record_analysis_coverage(
                    "synthesis_args",
                    _syn_args_selection.k,
                    _syn_args_selection.n_total,
                    _syn_args_selection.bands_covered,
                    _syn_args_selection.bands_total,
                    span=_syn_args_selection.span,
                    unit_ids=[u.unit_id for u in _syn_args_selection.selected],
                    extra_fields=budget_priority_record(
                        state, _syn_args_selection.priority_taken
                    ),
                )

        fallacies = getattr(state, "identified_fallacies", {}) or {}
        # #3394 ask 4 — the read scope travels with the fallacy evidence.
        # The detections sit on a handful of the document's units; the cycle-0
        # synthesis read ten lines and told the reader the text « regularly »
        # builds the move. The line states the counts as facts — the writer
        # scopes any regularity claim to them; no vocabulary rule rides the
        # prompt (data-only, the #3390 arena idiom).
        _fallacy_targets = {
            str(fdata.get("target_argument_id") or "")
            for fdata in fallacies.values()
            if isinstance(fdata, dict)
        }
        _fallacy_targets.discard("")
        _n_units = len(getattr(state, "identified_arguments", {}) or {})
        if _fallacy_targets and _n_units:
            _k_units = len(_fallacy_targets)
            lines.append(
                f"PORTÉE DES DÉTECTIONS : les {len(fallacies)} détection(s) de "
                f"cette analyse portent sur {_k_units} unités distinctes, parmi "
                f"{_n_units} unités identifiées — toute régularité d'un geste "
                f"se lit sur ces {_k_units} unités, pas sur le document entier."
            )
        # #3394 — a label reaches the writer with the taxonomy's one-line
        # definition on its FIRST mention only (the acts' own pattern): the
        # reader learns what « sophisme métonymique » means once, and the
        # note also names the addressee the second-person definitions speak
        # to (``taxonomy_definition_note``, R1143).
        _defined_labels: set[str] = set()
        if fallacies:
            _f_units = []
            for fid, fdata in fallacies.items():
                _target = (
                    fdata.get("target_argument_id", "")
                    if isinstance(fdata, dict)
                    else ""
                )
                _tprov = _prov.get(_target, {}) if _target else {}
                _f_units.append(
                    SelectableUnit(
                        unit_id=str(fid),
                        text=str(
                            (
                                fdata.get("justification", "")
                                if isinstance(fdata, dict)
                                else ""
                            )
                            or fid
                        ),
                        offset=(
                            _tprov.get("offset") if isinstance(_tprov, dict) else None
                        ),
                    )
                )
            _syn_fall_selection = select_for_budget(
                _f_units, max_items_per_field, text_length=state_text_length(state)
            )
            for u in _syn_fall_selection.selected:
                # Contract: identified_fallacies is keyed by str ids
                # (add_fallacy's "fallacy_N"), and unit_id was built as
                # str(fid) above — str(fid) is the identity on those keys, so
                # this lookup cannot meet a non-str key (R1058 review note).
                fdata = fallacies[u.unit_id]
                # #3493 — the writer reads the leaf's generic line; the family
                # still resolves from the RECORDED name, so the branch reads
                # exactly as it did.
                _recorded_type = str(
                    (fdata if isinstance(fdata, dict) else {}).get("type") or "unknown"
                )
                ftype = writer_fallacy_type(fdata)
                family = fdata.get("family") or DeepSynthesisAgent._fallacy_family(
                    _recorded_type
                )
                target = fdata.get("target_argument_id", "")
                # #3390 — whose move it is, in the ONE wording every writer
                # reads (``move_author_note``), replacing the raw
                # ``move_author=`` token: a token is not a sentence, and the
                # cycle-0 synthesis read a RAPPORTÉ detection as the
                # speaker's own vulnerability. Absent from the line when the
                # record is silent: the briefing invents no author (#1019).
                # #3919 — the pair comes from the document, not from the
                # stored token alone: a record filed ``editorial`` on a unit
                # lying outside every note reads as its provenance author.
                _move_author, _move_label = author_pair_on_document(state, fdata)
                _move_note = move_author_note(
                    {"move_author": _move_author, "move_author_label": _move_label}
                )
                _move_clause = f" — {_move_note}" if _move_note else ""
                # #3391 — a register-family flag is not a bare anchor: the
                # line carries the proportionality test that stands it, or
                # says the test is unrecorded (so no writer builds the
                # strategy out of an untested flag). Same data-only pattern
                # as the attribution note above.
                _register_note = register_test_note(fdata)
                _register_clause = f" — {_register_note}" if _register_note else ""
                # The definition rides the label's FIRST mention only, and as
                # the ``note`` param — after the cut, never through it
                # (#3390's rule for notes the line exists to carry).
                _definition_note = (
                    taxonomy_definition_note(fdata)
                    if ftype not in _defined_labels
                    else ""
                )
                if _definition_note:
                    _defined_labels.add(ftype)
                _add(
                    "identified_fallacies",
                    u.unit_id,
                    f"type={ftype} family={family} target={target or 'n/a'}"
                    f"{_move_clause}{_register_clause} — "
                    f"{fdata.get('justification', '')}",
                    note=_definition_note,
                )
            if hasattr(state, "record_analysis_coverage"):
                state.record_analysis_coverage(
                    "synthesis_fallacies",
                    _syn_fall_selection.k,
                    _syn_fall_selection.n_total,
                    _syn_fall_selection.bands_covered,
                    _syn_fall_selection.bands_total,
                    span=_syn_fall_selection.span,
                    unit_ids=[u.unit_id for u in _syn_fall_selection.selected],
                )

        # #3395 — the first reading reaches the writer as its own labelled
        # section. The moves are what the TEXT does (kind, one-line reading,
        # verbatim quote, position), never an instrument's verdict, and the
        # quote is on the line so the synthesis cannot describe the document's
        # centre through bare flags. One absent-reading line when there is
        # none: the writer must know the difference between "no defining move"
        # and "nobody read the whole document" (#1019).
        from argumentation_analysis.agents.core.reading import (
            defining_moves as _defining_moves,
            first_reading_note as _first_reading_note,
            is_editorial_move,
        )

        _reading_moves = _defining_moves(state)
        _reading_record = (
            state.get("defining_moves")
            if isinstance(state, dict)
            else getattr(state, "defining_moves", None)
        )
        if _reading_moves:
            _selected = list(range(len(_reading_moves)))
            if len(_reading_moves) > max_items_per_field:
                _chosen: set[int] = set()
                for _slot in ("thesis", "mechanism"):
                    for _i, _candidate in enumerate(_reading_moves):
                        if (
                            _candidate.get("slot") == _slot
                            and len(_chosen) < max_items_per_field
                        ):
                            _chosen.add(_i)
                            break
                _raw_text = getattr(state, "raw_text", "") or ""
                if isinstance(state, dict):
                    _raw_text = state.get("raw_text", "") or ""
                if _raw_text:
                    for _band in range(4):
                        for _i, _candidate in enumerate(_reading_moves):
                            _pos = _candidate.get("offset")
                            if (
                                isinstance(_pos, int)
                                and 0 <= _pos < len(_raw_text)
                                and min(3, 4 * _pos // len(_raw_text)) == _band
                            ):
                                if len(_chosen) < max_items_per_field:
                                    _chosen.add(_i)
                                break
                for _i in range(len(_reading_moves)):
                    if len(_chosen) >= max_items_per_field:
                        break
                    _chosen.add(_i)
                _selected = sorted(_chosen)
            for _move_index, _i in enumerate(_selected):
                _move = _reading_moves[_i]
                _offset = _move.get("offset")
                # #4037 — a move filed ``editorial`` (its quote lies inside a
                # bracketed note of the document) is the apparatus's voice:
                # the line says so, so the writer reads it as context about
                # the document and never as the speaker's thesis or move.
                _editorial = is_editorial_move(_move)
                _add(
                    "defining_moves",
                    _move_index,
                    f"kind={_move.get('kind') or 'other'} "
                    f"reading={_move.get('reading')} "
                    f"quote=\"{_move.get('quote')}\" "
                    + (
                        f"offset={_offset}"
                        if isinstance(_offset, int)
                        else "offset=absent"
                    ),
                    note=(
                        "NOTE DE L'ÉDITION — passage entre crochets de l'éditeur "
                        "ou du traducteur : un contexte sur le document, pas un "
                        "geste du locuteur"
                        if _editorial
                        else "LECTURE PREMIÈRE — geste du texte, pas un verdict "
                        "d'instrument"
                    ),
                )
        elif _reading_record is not None:
            # The field exists (every production state carries it), so the
            # absence is the producer's own answer — stated, never silent. A
            # state without the field is a caller that ran no first reading
            # path at all (bare test doubles), and inventing a line there
            # would put a producer's vocabulary in a context that has none.
            _add(
                "defining_moves",
                "status",
                _first_reading_note(state)
                or "lecture première non enregistrée — aucun lecteur n'a lu le "
                "document en entier",
            )

        for i, r in enumerate(
            (getattr(state, "propositional_analysis_results", []) or [])[
                :max_items_per_field
            ]
        ):
            # #1636: read the keys the real PL writer actually stores.
            # ``formulas`` (the asserted theory) replaces the phantom
            # ``axioms`` key; ``satisfiable`` tri-state replaces the
            # phantom ``results`` list. A blank verdict token means the
            # entry exists but the solver returned no decision — distinguish
            # that from a decided verdict.
            verdict = DeepSynthesisAgent._verdict_label_pl(r)
            if DeepSynthesisAgent._contradictory_translation("PL", r):
                continue
            formulas = r.get("formulas") or []
            _add(
                "propositional_analysis_results",
                i,
                f"formulas={len(formulas)} verdict={verdict or 'absent'}",
            )

        for i, r in enumerate(
            (getattr(state, "fol_analysis_results", []) or [])[:max_items_per_field]
        ):
            verdict = DeepSynthesisAgent._verdict_label_fol(r)
            if DeepSynthesisAgent._contradictory_translation("FOL", r):
                continue
            formulas = r.get("formulas") or []
            _add(
                "fol_analysis_results",
                i,
                f"formulas={len(formulas)} verdict={verdict or 'absent'}",
            )

        # #4301: only the entries the lens was asked about reach the
        # synthesis input. A base with no modal operator is not narrated as a
        # modal result — the note that used to say so (#3121) is gone with the
        # entry. The cap is applied to THAT population (the truncation notice
        # counts the same one), and the citation keeps the entry's index in the
        # state, so ``[artifact:modal_analysis_results.N]`` still points at it.
        modal_entries = [
            (i, r)
            for i, r in enumerate(getattr(state, "modal_analysis_results", []) or [])
            if modal_axis_asked(r)
        ]
        for i, r in modal_entries[:max_items_per_field]:
            if DeepSynthesisAgent._contradictory_translation("Modal", r):
                continue
            verdict = DeepSynthesisAgent._verdict_label_modal(r)
            formulas = r.get("formulas") or []
            _add(
                "modal_analysis_results",
                i,
                f"formulas={len(formulas)} verdict={verdict or 'absent'}",
            )

        from argumentation_analysis.reporting.restitution.native_dung import (
            extension_lists,
        )

        dung = getattr(state, "dung_frameworks", {}) or {}
        for df_id, df in list(dung.items())[:max_items_per_field]:
            # #2672: only the extensions this entry computed; a formalism
            # sidecar's own keys are not Dung extensions.
            lists = extension_lists(df) or {}
            _df_args = df.get("arguments", []) or []
            _df_attacks = df.get("attacks", []) or []
            # #3123 — breadth is not robustness. The density (attacks per
            # argument in the EVALUATED graph) and the retention accounting
            # (#1698: submitted vs retained) were both in the state and never
            # reached the writer, so an extension covering everything on a
            # graph with fewer attacks than arguments read as resilience.
            _density = (
                f" attack_density={len(_df_attacks) / len(_df_args):.2f}"
                if _df_args
                else ""
            )
            _submitted = df.get("attacks_submitted")
            _retained = df.get("attacks_retained")
            _retention = (
                f" attacks_retained={_retained if isinstance(_retained, int) else '?'}"
                f"/submitted={_submitted if isinstance(_submitted, int) else '?'}"
                if isinstance(_submitted, int) or isinstance(_retained, int)
                else ""
            )
            # #3370 — the line printed the extensions and let the per-item
            # budget cut the MEMBERS, so the short side the reader needs
            # never reached the writer: the arguments no listed extension
            # contains. The synthesis then said the dossier « ne permet pas
            # d'isoler les arguments exclus » while Act II named two of the
            # six the run had isolated. The complement is stated first and
            # budgeted first; the members get the remainder and are what
            # gets cut (#2967's budget is unchanged — 34 members still do
            # not print). A complement is a measure, so it prints only where
            # an extension was actually computed (#2672).
            _head = (
                f"name={df.get('name', df_id)} "
                f"args={len(_df_args)} "
                f"attacks={len(_df_attacks)}" + _density + _retention
            )
            _members = "".join(
                f" {sem}_extensions={exts}" for sem, exts in lists.items()
            )
            _complement = ""
            if lists:
                _covered = {
                    str(member)
                    for extensions in lists.values()
                    for extension in extensions
                    for member in extension
                }
                _outside = [str(a) for a in _df_args if str(a) not in _covered]
                # The complement is the short side by construction, and the
                # count above it is never cut; the label list still keeps a
                # bound of its own (two items' worth) so an all-excluded set
                # stays a measure instead of flooding the briefing.
                _outside_text = truncate_at_boundary(
                    str(_outside), 2 * max_chars_per_item
                )
                _complement = f" outside_all_extensions={len(_outside)} {_outside_text}"
            _room = max_chars_per_item - len(_head) - len(_complement)
            if not _members:
                _tail = ""
            elif _room >= _MIN_MEMBERS_ROOM:
                # R1137 — the separator rides OUTSIDE the cut: the members are
                # passed without their leading space because
                # ``truncate_at_boundary`` opens with ``str(text).strip()``
                # (its own contract, shared with every other caller), which
                # ate that space and glued ``… 'arg_20']preferred_extensions=``.
                _tail = " " + truncate_at_boundary(_members.lstrip(), _room - 1)
            else:
                # The complement spent the item's budget: the members are
                # omitted, and the cut is stated — never a silent omission.
                _tail = CUT_MARKER
            _line = _head + _complement + _tail
            _add("dung_frameworks", df_id, _line, cap=len(_line))

        # #3373 — the cut used to walk the LIST's insertion order, and the
        # producer writes target by target: the prefix held the first four
        # units' counters and stopped (R1137a: 15 of 43, 4 of 10 units). The
        # selection now walks the TARGETS — one counter per unit before any
        # unit takes a second — and a line whose unit is cut states that
        # unit's population, so a count the writer gives comes from the
        # record and not from the cut. The cap is unchanged (anti-pendulum),
        # and a population that fits renders byte for byte as before.
        from argumentation_analysis.orchestration.selection import (
            select_across_targets,
        )

        _counter_selections = select_across_targets(
            printable_counters(getattr(state, "counter_arguments", []) or []),
            max_items_per_field,
        )
        for _selection in _counter_selections:
            ca = _selection.entry
            ca_id = ca.get("id", "ca")
            # #3201 — the join key. The record has carried target_arg_id (or
            # target_unresolved_reason, #2968) but the line did not, so the
            # writer bound counters to units by content resemblance: it
            # attributed an unresolved counter (ca_1) to arg_18's reply while
            # arg_18's true rebuttals (ca_4..ca_6) went uncited. The key is the
            # producer's id, stated as-is; an unlinked counter keeps its
            # evidence (a real rebuttal, merely unanchored) and says why it is
            # unanchored, with the producer's own reason — never a fabricated
            # one. ``score=`` below stays the record's stored score: a band
            # the writer would derive is exactly what this line must not carry.
            # #4279 — a record the evaluator did not mark reads ``score=none``.
            _target = ca.get("target_arg_id") or ""
            _reason = ca.get("target_unresolved_reason") or ""
            if _target:
                _target_text = f"target={_target}"
                # #3373 — the target's own population, stated only when this
                # brief does not show all of it: the writer then counts the
                # record instead of the lines it happens to see. A population
                # that fits keeps the line byte for byte (the control).
                if _selection.cut:
                    _target_text += (
                        f" ({_selection.rank} of {_selection.population}"
                        " on this target)"
                    )
            elif _reason:
                _target_text = f"target=unresolved ({_reason})"
            else:
                _target_text = "target=unresolved"
            # #3328 leg 2 — the record's ``strategy`` is free agent text
            # (3739 labels on this seat's stored states, 1 enum-mapped).
            # A known enum value prints its French name; anything else
            # prints NO segment at all — free English (« Burden of rebuttal »)
            # never reaches the writer's input.
            _label = strategy_label_fr(ca.get("strategy", ""))
            _strategy_seg = f"strategy={_label} " if _label else ""
            _mark = ca.get("score")
            _add(
                "counter_arguments",
                ca_id,
                f"{_strategy_seg}"
                f"score={_mark if _mark is not None else 'none'} "
                f"{_target_text}"
                f" — {ca.get('counter_content', '')}",
            )

        quality = getattr(state, "argument_quality_scores", {}) or {}
        for arg_id, scores in list(quality.items())[:max_items_per_field]:
            # #3357 — the line states the penalty beside the score it lowered
            # (see ``_quality_line``); an unpenalised entry renders byte for
            # byte as before, and the rounding is confined to the penalised
            # branch (R1135 rework).
            _add(
                "argument_quality_scores",
                arg_id,
                DeepSynthesisAgent._quality_line(scores),
            )

        for i, entry in enumerate(
            (getattr(state, "jtms_retraction_chain", []) or [])[:max_items_per_field]
        ):
            if not isinstance(entry, dict):
                continue
            # #3178 — the chain carries {trigger, retracted, cascaded, reason}.
            # Reading ``belief_name`` here rendered ``belief=?`` on every entry:
            # the field never existed. The DERIVED label is not decoration —
            # these beliefs were retracted BY the fallacies in step 4 of
            # _invoke_jtms, so counting this chain as a witness agreeing with
            # the fallacy list is convergence by construction (#3145 family).
            _add(
                "jtms_retraction_chain",
                i,
                "DERIVED from detected fallacies (not an independent witness) — "
                f"trigger={entry.get('trigger', '?')} "
                f"retracted={entry.get('retracted') or []} "
                f"cascaded={[name for name in (entry.get('cascaded') or []) if is_discourse_belief(name)]} "
                f"reason={entry.get('reason', '?')}",
            )

        from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
            _fallacy_pair_retraction,
        )

        for i, br in enumerate(
            (getattr(state, "belief_revision_results", []) or [])[:max_items_per_field]
        ):
            if not isinstance(br, dict) or _fallacy_pair_retraction(br):
                continue
            _add(
                "belief_revision_results",
                i,
                DeepSynthesisAgent._belief_revision_line(br),
            )

        if report is not None:
            for v in report.convergent_verdicts[:max_items_per_field]:
                _add(
                    "convergent_verdicts",
                    v.arg_id,
                    f"score={v.score} methods={', '.join(v.methods)}",
                )
            # #3164 — the rows are right; the writer read four of them as one
            # four-method coincidence and cited all four under the sentence. No
            # unit carried the union, and nothing said so. The census below is
            # deterministic and reads the rows the writer was SHOWN (the cap
            # above can hide the tail), so the line and the census agree.
            _convergence_note = DeepSynthesisAgent._convergence_combination_note(
                report.convergent_verdicts[:max_items_per_field]
            )
            if _convergence_note:
                lines.append("")
                lines.append(
                    "CONVERGENCE READING — what the rows above share, unit by unit:"
                )
                lines.extend(_convergence_note)

        # #3155 — the caps above hide the tail of every field. Without the
        # denominator the writer read a prefix as the whole population: the
        # R1107 render's « highest-scoring counter-argument, at 0.565 » was the
        # maximum of ca_1..ca_15, and ca_22/ca_38 hold 0.59 among the 40 items.
        # A field whose population fits the cap adds nothing (control).
        _populations = DeepSynthesisAgent._population_notes(
            state, report, max_items_per_field
        )
        if _populations:
            lines.append("")
            lines.append(
                "POPULATIONS (the caps above hide the tail — a « highest » read "
                "off the shown lines is the maximum of a PREFIX, not of the "
                "field):"
            )
            lines.extend(_populations)

        # #3123 — what the numbers above license. The briefing used to hand
        # breadth and a bare cause without saying what either licenses, and
        # the synthesis supplied the missing inference itself: breadth → "the
        # argumentation is robust", between_sources → "the discourse is
        # incoherent". The rule states the limit; the deterministic check
        # (reading_license.check_reading_license) flags what still slips.
        lines.append("")
        lines.append("READING RULES (what the artifacts above license):")
        lines.append(
            "- attack_density = attacks / arguments in the evaluated graph. "
            "Below "
            f"{DeepSynthesisAgent.SPARSE_ATTACK_DENSITY:g}, the frame carries "
            "fewer attacks than arguments: the breadth of an extension there "
            "measures the sparsity of the frame (or edges dropped before it "
            "was built), NOT the discourse's robustness."
        )
        lines.append(
            "- cause=self_contradiction: the conflict sits inside one voice — "
            "it may be attributed to that voice."
        )
        lines.append(
            "- cause=between_voices: two speakers disagree; neither one's own "
            "reasoning is shown inconsistent."
        )
        lines.append(
            "- cause=between_sources / batch_attribution: the conflict sits "
            "between source units (or inside an unsplittable translation "
            "batch) with no recorded speaker. It is NOT evidence that the "
            "discourse is incoherent, and says nothing about any single "
            "speaker's commitments."
        )
        lines.append(
            "- cause=unattributed_side: one side of the conflict carries no "
            "source unit (#3199) — it belongs to no batch and no speaker, so "
            "the conflict cannot be attributed at all. State the known side, "
            "never a speaker attribution."
        )
        lines.append(
            "- cause=undetermined: no conflict site is established — state the "
            "verdict, never a cause."
        )
        # #3164 — the convergence rows are per unit; their union is no unit's.
        lines.append(
            "- convergent_verdicts rows are PER UNIT: a row's methods are what "
            "THAT unit carries. Never list the methods of several cited rows as "
            "one coincidence on those units — the convergence block above says "
            "when no unit carries the union, and such a sentence cites rows "
            "that refute it."
        )
        # #3201 items 2/3 — the counter line now carries its key, but the key
        # alone licenses nothing until the rule says what it does. The R1109
        # render bound an unresolved counter to a unit by resemblance and
        # banded two raw scores (« moderate to high ») with no licence at all
        # — the absence of a licence did not stop it, so the licence is stated
        # here, next to the line it reads.
        # #3328 — the rule was written in English with « rebuttal » three
        # times, and the French report copied the word onto the reader
        # surface (49 states / 131 occurrences on this seat). A rule the
        # writer reads hands it its vocabulary: the French term is used, so
        # there is no English word to carry over.
        lines.append(
            "- counter_arguments target=<unit> : un contre-argument ne réfute "
            "une unité que si sa ligne porte target=<cette unité>. Une ligne "
            "target=unresolved est une réfutation réelle mais non ancrée — "
            "cite-la pour son contenu, jamais comme la réfutation d'une unité."
        )
        lines.append(
            "- counter_arguments score= is the producer's raw score with no "
            "scale attached: quote it as given or omit it, never as a strength "
            'band (« faible », « modérée », « forte », "moderate to high"). '
            "score=none means no mark was given: print no figure for it."
        )
        # #3329 — the tie is stated on the line, and the rule says what a
        # superlative may do with it. #3155 named both holders already; the
        # R1130a writer still crowned one, because naming them does not say
        # the top is shared.
        lines.append(
            "- a « max … over all = X, tied: … » line means at least two items "
            "HOLD that maximum: no superlative may single one out — name every "
            "holder, or say « à égalité »."
        )
        # #3328 — the writer named its own production inputs in the prose
        # (« le briefing signale », « le lot affiché »). The rule states the
        # limit WITHOUT listing the words: naming a forbidden token here is
        # what handed the writer its vocabulary in the first place (#3307
        # measured the same mechanism with a machine key used as an example).
        lines.append(
            "- ne nomme jamais tes propres entrées de production : le lecteur "
            "ne les a pas. Désigne chaque objet par ce qu'il dit, jamais par "
            "le nom que le pipeline lui donne."
        )
        return "\n".join(lines)

    async def grounded_transversal_synthesis(
        self, state: Any, report: DeepSynthesisReport
    ) -> str:
        """FB-18 Mode A — LLM grounded synthesis over the artifact briefing.

        Returns "" when no LLM service is configured or the briefing has no
        citable artifacts. The caller records an explicit 'unavailable'
        status — there is NO template fallback masquerading as grounded
        output (#1019 fail-loud).
        """
        if not self._llm_service_id:
            return ""
        briefing = self.build_artifact_briefing(
            state, report, deanonymized=bool(getattr(self, "_deanonymized", True))
        )
        # Header line only → nothing citable, refuse to synthesize.
        if briefing.count("\n") < 1:
            return ""
        # #2648 : le service est nommé par le code appelant ; un id que le
        # kernel ne porte pas lève, au lieu d'être lu comme un LLM indisponible.
        settings = prompt_settings(
            self.kernel, self._llm_service_id, "DeepSynthesisAgent"
        )
        try:
            # Epic #1258 / Track 1 #1259 — prepend the opaque-ID directive only
            # when the agent runs in opaque mode (deanonymized=False).
            _opaque_guard = (
                "" if getattr(self, "_deanonymized", True) else self.OPAQUE_ID_DIRECTIVE
            )
            prompt = (
                f"{_opaque_guard}"
                f"{self.grounded_synthesis_prompt(bool(getattr(self, '_deanonymized', True)))}"
                f"\n\n{briefing}\n\n"
                "Rédige maintenant la synthèse transversale ancrée en 4 sections."
            )
            result = await self.kernel.invoke_prompt(
                function_name="deep_synthesis_grounded_transversal",
                plugin_name="deep_synthesis",
                prompt=prompt,
                settings=settings,
            )
            from argumentation_analysis.core.detection_placement import document_text
            from argumentation_analysis.reporting.restitution.unrelated_script import (
                script_retry_instruction,
                unrelated_script_sentences,
                withdraw_unrelated_script_sentences,
            )

            narrative = str(result).strip() if result else ""
            document = document_text(state)
            flagged = unrelated_script_sentences(narrative, document)
            if flagged:
                try:
                    retry = await self.kernel.invoke_prompt(
                        function_name="deep_synthesis_grounded_transversal",
                        plugin_name="deep_synthesis",
                        prompt=prompt + script_retry_instruction(flagged),
                        settings=settings,
                    )
                    rewritten = str(retry).strip() if retry else ""
                    if rewritten and len(
                        unrelated_script_sentences(rewritten, document)
                    ) < len(flagged):
                        narrative = rewritten
                except Exception as exc:
                    logger.warning(
                        "Grounded synthesis script retry failed: %s", type(exc).__name__
                    )
            narrative, withdrawn = withdraw_unrelated_script_sentences(
                narrative, document
            )
            if withdrawn:
                workflow = getattr(state, "workflow_results", None)
                if isinstance(workflow, dict):
                    workflow["synthesis_unrelated_script_withdrawal"] = withdrawn
            return narrative
        except Exception as e:
            logger.warning(f"Grounded transversal synthesis failed: {e}")
            return ""

    #: #3123 — below one attack per argument, the breadth of an extension
    #: measures the frame's sparsity, not the discourse's resistance. ONE
    #: threshold: the briefing rule states it and the read-license check
    #: measures against it, so the reader and the check never disagree.
    SPARSE_ATTACK_DENSITY: ClassVar[float] = 1.0

    # #3259 — REQUIRED_GROUNDED_SECTIONS now lives beside the prompt that
    # teaches it (derived from GROUNDED_SECTION_SPECS): one vocabulary,
    # stated once, read by both the producer and the completeness check.

    @staticmethod
    def validate_value_gates(
        synthesis_md: str, populated_artifact_fields: int
    ) -> Dict[str, Any]:
        """FB-18 value-gates VG-1..VG-4 over a grounded synthesis.

        - VG-1 citation density: >= 1 [artifact:...] citation per 200 words,
          plus the count of DISTINCT artifact fields cited (the more robust
          proxy suggested in the #1041 review).
        - VG-2 state guard: >= 3 populated artifact fields in state.
        - VG-3 no boilerplate: the 4 required section headings are present
          and the text carries at least one citation (a template thesis has
          neither).
        - VG-4 transversality: at least one paragraph cites >= 2 DISTINCT
          artifact fields (cross-artifact insight).
        - VG-5 reader designation (#3307): no bare machine key
          (``arg_N`` / ``fallacy_N`` / ``ca_N``) OUTSIDE its
          ``[artifact:…]`` anchor — inside the anchor is the data channel
          VG-1 counts, outside it is an id printed to the reader with no
          designation behind it.
        """
        citations = DeepSynthesisAgent.CITATION_RE.findall(synthesis_md or "")
        n_citations = len(citations)
        distinct_fields = sorted({field_name for field_name, _ in citations})
        words = len((synthesis_md or "").split())
        required_citations = max(1, words // 200)

        vg1_pass = bool(synthesis_md) and n_citations >= required_citations
        vg2_pass = populated_artifact_fields >= 3
        vg3_pass = (
            bool(synthesis_md)
            and n_citations >= 1
            and all(
                heading in synthesis_md
                for heading in DeepSynthesisAgent.REQUIRED_GROUNDED_SECTIONS
            )
        )

        vg4_pass = False
        for paragraph in (synthesis_md or "").split("\n\n"):
            para_fields = {
                field_name
                for field_name, _ in DeepSynthesisAgent.CITATION_RE.findall(paragraph)
            }
            if len(para_fields) >= 2:
                vg4_pass = True
                break

        # #3307 — VG-5 counts machine keys only OUTSIDE anchors: the anchors
        # are stripped first (their keys ARE the citation), then the same
        # MACHINE_ID_RE the prompt's designation rule names does the count.
        anchor_stripped = DeepSynthesisAgent.CITATION_RE.sub("", synthesis_md or "")
        bare_ids = DeepSynthesisAgent.MACHINE_ID_RE.findall(anchor_stripped)
        bare_by_class = {
            prefix: sum(1 for token in bare_ids if token.startswith(prefix + "_"))
            for prefix in ("arg", "fallacy", "ca")
        }
        vg5_pass = not bare_ids

        return {
            "vg1_citation_density": {
                "pass": vg1_pass,
                "citations": n_citations,
                "words": words,
                "required_citations": required_citations,
                "distinct_fields_cited": distinct_fields,
            },
            "vg2_state_guard": {
                "pass": vg2_pass,
                "populated_artifact_fields": populated_artifact_fields,
                "required": 3,
            },
            "vg3_no_boilerplate": {"pass": vg3_pass},
            "vg4_transversal_insight": {"pass": vg4_pass},
            "vg5_reader_designation": {
                "pass": vg5_pass,
                "bare_machine_ids": len(bare_ids),
                "by_class": bare_by_class,
            },
            "all_pass": (vg1_pass and vg2_pass and vg3_pass and vg4_pass and vg5_pass),
        }

    @staticmethod
    def attach_read_license(report: DeepSynthesisReport, state: Any) -> Dict[str, Any]:
        """#3123 — run the deterministic read-license check on both texts.

        Stored beside the value gates, which ``_write_deep_synthesis_to_state``
        already persists on ``state.workflow_results`` — so the flags reach the
        state without a new writer, and a reader can tell a misread synthesis
        from a clean one without re-reading the prose.
        """
        from argumentation_analysis.agents.core.synthesis.reading_license import (
            check_reading_license,
        )

        license_report: Dict[str, Any] = {
            "grounded": check_reading_license(
                report.grounded_synthesis or "",
                state,
                dense_threshold=DeepSynthesisAgent.SPARSE_ATTACK_DENSITY,
            ),
            "final_synthesis": check_reading_license(
                report.final_synthesis or "",
                state,
                dense_threshold=DeepSynthesisAgent.SPARSE_ATTACK_DENSITY,
            ),
        }
        report.value_gates["read_license"] = license_report
        return license_report

    async def _llm_convergence_prose(self, state: Any) -> str:
        """Track GG #644 — LLM prose for the convergence section.

        Reuses Track CC's grounded prompt builder (``_build_prose_prompt``) over
        the convergent-synthesis evidence and invokes this agent's own kernel.
        Returns "" (renderer falls back to template verdict statements) when no
        LLM service is configured, no convergent verdicts exist, or the call
        fails. The prompt is strictly grounded in arg IDs / methods / scores, so
        the prose cannot introduce content absent from the structured evidence.
        """
        if not self._llm_service_id:
            return ""
        # #2648 : hors du handler, qui ne couvre que l'appel au modèle.
        settings = prompt_settings(
            self.kernel, self._llm_service_id, "DeepSynthesisAgent"
        )
        try:
            from argumentation_analysis.plugins.narrative_synthesis_plugin import (
                build_convergent_synthesis,
                _build_prose_prompt,
            )

            synthesis = build_convergent_synthesis(state)
            if not synthesis.get("convergent_verdicts"):
                return ""

            prompt = _build_prose_prompt(synthesis)
            result = await self.kernel.invoke_prompt(
                function_name="deep_synthesis_convergence_prose",
                plugin_name="deep_synthesis",
                prompt=prompt,
                settings=settings,
            )
            prose = str(result).strip() if result else ""
            return prose
        except Exception as e:
            logger.debug(f"LLM convergence prose skipped: {e}")
            return ""

    async def _llm_synthesis(self, report: DeepSynthesisReport) -> Optional[str]:
        """Produce a 6-section political-rhetorical briefing via LLM."""
        if not self._llm_service_id:
            return None
        # #2648 : hors du handler, qui ne couvre que l'appel au modèle.
        settings = prompt_settings(
            self.kernel, self._llm_service_id, "DeepSynthesisAgent"
        )
        try:
            so = report.source_overview

            # -- Section 1 data: Contexte & énonciation --
            context_block = ""
            if so.speaker or so.topic or so.venue:
                context_block = (
                    f"\n[SECTION 1 DATA — Contexte & énonciation]\n"
                    f"Speaker: {so.speaker or 'unknown'}. "
                    f"Date/era: {so.date_or_year or so.era or 'unknown'}. "
                    f"Venue: {so.venue or 'unknown'}. "
                    f"Topic: {so.topic or 'unknown'}. "
                    f"Register: {so.register or 'unknown'}. "
                    f"Synopsis: {so.synopsis or 'not available'}.\n"
                    f"Language: {so.language or 'unknown'}. "
                    f"Length: {so.length_words} words.\n"
                )
            else:
                context_block = (
                    f"\n[SECTION 1 DATA — Contexte & énonciation]\n"
                    f"Source: {so.contextual_frame}\n"
                )

            # -- Section 2 data: Enjeux soulevés (from TT stakes) --
            stakes_section = "\n[SECTION 2 DATA — Enjeux soulevés]\n"
            stakes_data = getattr(report, "_raw_stakes", {})
            # #3989 — the arena is read through the confrontation's record, and
            # the parties through the same check: a place the document
            # contradicts is not stated here either.
            arena_record = getattr(report, "_arena_record", None)
            arena = (
                arena_record.value
                if arena_record is not None and arena_record.value
                else stakes_data.get("discursive_arena", "")
            )
            if stakes_data:
                stakes_list = stakes_data.get("stakes", [])
                register = stakes_data.get("rhetorical_register", "")
                if stakes_list:
                    for s in stakes_list[:5]:
                        stakes_section += (
                            f"  Stake [{s.get('stake_type', '?')}]: "
                            f"{s.get('description', '')}\n"
                        )
                else:
                    stakes_section += "  No typed stakes extracted.\n"
                if register:
                    stakes_section += f"  Rhetorical register: {register}\n"
                if arena:
                    stakes_section += f"  Discursive arena: {arena}\n"
            else:
                stakes_section += "  No stakes data available.\n"

            # -- Section 3 data: Parties engagées (from TT stakeholders) --
            parties_section = "\n[SECTION 3 DATA — Parties engagées]\n"
            if stakes_data:
                place_check = getattr(report, "_arena_place_check", None)
                sh_list = confronted_stakeholders(stakes_data, place_check)
                if sh_list:
                    for sh in sh_list[:5]:
                        parties_section += (
                            f"  {sh.get('name', '?')} "
                            f"(role={sh.get('role', '?')}, "
                            f"stance={sh.get('stance', '?')})\n"
                        )
                else:
                    parties_section += "  No stakeholders identified.\n"
            else:
                parties_section += "  No stakeholder data available.\n"

            # -- Section 4 data: Ressorts rhétoriques --
            # #2672: an extension never computed is not an empty one.
            _ds = report.dung_structure
            if "grounded" in _ds.computed_semantics:
                grounded_line = ", ".join(_ds.grounded_extension) or "none"
            else:
                grounded_line = "not computed"
            rhetoric_section = "\n[SECTION 4 DATA — Ressorts rhétoriques]\n"
            # #2927 — the headline never sums the two detection channels
            # blind: anchored diagnoses (hierarchical, one per taxonomy_pk)
            # and unanchored claims (neural, one per whole-text detection
            # keyed by a free-text label) share no reliable type-level key,
            # so the count splits instead of fusing. With an empty neural
            # channel (every real run today) the lines are byte-identical
            # to the previous single-channel rendering.
            # #3180 — a reported detection is a move by another party that the
            # text denounces or cites. It is surfaced (its own line, below),
            # but never counted as one of the speaker's fallacies nor as an
            # exemplar of the speaker's rhetoric.
            _speaker_dx = [f for f in report.fallacy_diagnoses if is_speaker_move(f)]
            _reported_dx = [f for f in report.fallacy_diagnoses if is_reported_move(f)]
            _anchored = [f for f in _speaker_dx if not f.unanchored_claim]
            _claims = [f for f in _speaker_dx if f.unanchored_claim]
            if _claims:
                _fallacies_line = (
                    f"Fallacies: {len(_speaker_dx)} "
                    f"({len(_anchored)} anchored + "
                    f"{len(_claims)} unanchored neural claims). "
                )
                _anchored_fams = (
                    ", ".join(sorted({f.family for f in _anchored})) or "none"
                )
                _claim_fams = ", ".join(sorted({f.family for f in _claims}))
                _families_line = (
                    f"Key fallacy families: {_anchored_fams} (anchored); "
                    f"{_claim_fams} (unanchored claims). "
                )
            else:
                _fallacies_line = f"Fallacies: {len(_speaker_dx)}. "
                _families_line = (
                    f"Key fallacy families: "
                    f"{', '.join(sorted({f.family for f in _speaker_dx})) or 'none'}. "
                )
            _reported_line = ""
            if _reported_dx:
                _parties = sorted(
                    {f.move_author_label.strip() for f in _reported_dx} - {""}
                )
                _party_line = ", ".join(_parties) or "un tiers non nommé"
                _reported_line = (
                    f"  Reported moves (another party's — the text denounces or "
                    f"cites them, the speaker does not commit them): "
                    f"{len(_reported_dx)}; party: {_party_line}. Families: "
                    f"{', '.join(sorted({f.family for f in _reported_dx}))}.\n"
                )
            rhetoric_section += (
                f"  Arguments: {len(report.argument_map)}. "
                f"{_fallacies_line}"
                f"Formal findings: {len(report.formal_findings)}. "
                f"Counter-arguments: {len(report.counter_arguments)}.\n"
                f"  {_families_line}"
                f"Dung grounded extension: {grounded_line}.\n"
            )
            rhetoric_section += _reported_line
            # #3123 — breadth is not robustness: the density and the retention
            # accounting ride WITH the extension, and a sparse frame says so
            # before the writer can turn breadth into a resilience claim.
            if _ds.attack_density is not None:
                _measure = (
                    f"  Attack density: {_ds.attack_density:.2f} "
                    f"({len(_ds.attacks)} attacks / {len(_ds.arguments)} arguments"
                )
                if (
                    _ds.attacks_submitted is not None
                    and _ds.attacks_retained is not None
                ):
                    _measure += (
                        f"; {_ds.attacks_retained} retained of "
                        f"{_ds.attacks_submitted} submitted"
                    )
                _measure += ")."
                if _ds.attack_density < DeepSynthesisAgent.SPARSE_ATTACK_DENSITY:
                    _measure += (
                        " Breadth of the extension here measures the frame's "
                        "sparsity, NOT the discourse's robustness."
                    )
                rhetoric_section += _measure + "\n"
            if _speaker_dx:
                top_3 = sorted(
                    _speaker_dx,
                    key=lambda f: len(f.commentary),
                    reverse=True,
                )[:3]
                for f in top_3:
                    _claim_tag = " [unanchored claim]" if f.unanchored_claim else ""
                    rhetoric_section += (
                        f"  Fallacy: {f.family} ({f.taxonomy_path}){_claim_tag}: "
                        f"{f.commentary[:150]}\n"
                    )
            # #3180 — the reported exemplar keeps its author so no reader takes
            # it for the speaker's move.
            for f in sorted(
                _reported_dx, key=lambda f: len(f.commentary), reverse=True
            )[:3]:
                _party = f.move_author_label.strip() or "un tiers non nommé"
                rhetoric_section += (
                    f"  Reported fallacy [{_party}]: {f.family} "
                    f"({f.taxonomy_path}): {f.commentary[:150]}\n"
                )
            # #4279 — the strongest is taken among the marked objections
            # only: an objection without a mark holds no rank.
            _marked = [c for c in report.counter_arguments if c.score is not None]
            if _marked:
                best = max(_marked, key=lambda c: c.score or 0.0)
                rhetoric_section += (
                    f"  Strongest counter-argument (score {best.score:.2f}): "
                    f"{best.counter_content[:150]}\n"
                )
            if report.formal_findings:
                for ff in report.formal_findings[:2]:
                    rhetoric_section += (
                        f"  Formal result ({ff.logic_type}): "
                        f"{'; '.join(ff.results[:3]) if ff.results else 'no query results'}\n"
                    )

            # -- Section 5 data: Voix des spécialistes --
            specialists_section = "\n[SECTION 5 DATA — Voix des spécialistes]\n"
            specialist_commentary = getattr(report, "_specialist_commentary", "")
            if specialist_commentary:
                specialists_section += f"{specialist_commentary}\n"
            # UU #724: enrich with analysis_trace entries
            trace_data = getattr(report, "_raw_analysis_trace", [])
            if trace_data:
                for entry in trace_data:
                    agent = entry.get("agent", "?")
                    reacts = ", ".join(entry.get("reacts_to", []))
                    summary = entry.get("summary", "")
                    specialists_section += (
                        f'  [{agent}] (réagit à: {reacts}) → "{summary}"\n'
                    )
                # #2295 — the argumentative SEQUENCE: anchored entries ordered
                # by their position in the SOURCE TEXT, not by the execution
                # clock. This is the narration input the flat terminal
                # containers cannot give; unanchored moves stay out (tri-état).
                _anchored = [
                    e
                    for e in trace_data
                    if isinstance(e.get("anchor"), dict)
                    and isinstance(e["anchor"].get("offset"), int)
                ]
                if _anchored:
                    _move_fr = {
                        "assert": "asserte",
                        "concede": "concède",
                        "retract": "se rétracte sur",
                        "challenge": "conteste",
                        "withdraw": "retire",
                    }
                    specialists_section += (
                        "\n  [SÉQUENCE ARGUMENTATIVE — ordre du TEXTE, pas de "
                        "l'horloge d'exécution (#2295)]\n"
                    )
                    for e in sorted(_anchored, key=lambda e: e["anchor"]["offset"]):
                        _mv = _move_fr.get(str(e.get("move", "")), "opération")
                        _ids = ", ".join(e.get("reacts_to", []))
                        specialists_section += (
                            f"  @+{e['anchor']['offset']} le texte {_mv} {_ids}\n"
                        )
                    _unanchored_moves = [
                        e for e in trace_data if e.get("move") and "anchor" not in e
                    ]
                    if _unanchored_moves:
                        specialists_section += (
                            f"  ({len(_unanchored_moves)} coup(s) non ancré(s) — "
                            "quote absente, paraphrasée ou ambiguë — hors séquence)\n"
                        )
            if not specialist_commentary and not trace_data:
                specialists_section += "  No specialist commentaries deposited.\n"

            # -- Section 6 data: Convergence (feeds Lecture politique) --
            convergence_section = "\n[SECTION 6 DATA — Convergence evidence]\n"
            if report.convergent_verdicts:
                for v in report.convergent_verdicts:
                    convergence_section += (
                        f"  {v.arg_id}: {v.score} methods concur "
                        f"({', '.join(v.methods)})\n"
                    )
                convergence_section += (
                    f"  Convergence conclusion: " f"{report.convergence_conclusion}\n"
                )
            else:
                convergence_section += "  No cross-method convergence.\n"

            # Epic #1258 / Track 1 #1259 — prepend the opaque-ID directive only
            # when the agent runs in opaque mode (deanonymized=False).
            _opaque_guard = (
                ""
                if getattr(self, "_deanonymized", True)
                else DeepSynthesisAgent.OPAQUE_ID_DIRECTIVE
            )
            # #3336 — in deanonymized mode the SPEAKER LINE is the designation
            # the writer receives: the acts' own line, provenance included,
            # from the single formatter they read. Never writer-guessed.
            _speaker_line_block = ""
            if bool(getattr(self, "_deanonymized", True)):
                _record = getattr(report, "_speaker_record", None)
                if _record is None:
                    # report built outside synthesize() (tests, legacy
                    # callers): only the stakes producer is attached to it —
                    # the metadata producer is not on the report, so the
                    # record says exactly what it can document.
                    _record = build_speaker_record(
                        SimpleNamespace(
                            stakes_and_stakeholders=getattr(report, "_raw_stakes", {})
                        )
                    )
                _speaker_line_block = (
                    # #4322 — « provenance included » put « X (provenance :
                    # métadonnée enregistrée) » in the report. Only an inferred
                    # name still says where it comes from.
                    "\n[SPEAKER LINE — designate the speaker by the name this "
                    "line gives; say that a name is inferred only when the line "
                    "says so]\n"
                    f"  {format_speaker_line(_record)}\n"
                )
            prompt = (
                f"{_opaque_guard}"
                "Produce the 6-section political-rhetorical briefing as specified "
                "in your system prompt. Use the data blocks below. Each section "
                "heading must be '## N. Title' on its own line. 8-12 paragraphs "
                "total. Intelligence-briefing register. "
                f"{_six_section_naming_line(bool(getattr(self, '_deanonymized', True)))}"
                f"\nSource: {so.contextual_frame}"
                f"{_speaker_line_block}"
                f"{context_block}"
                f"{stakes_section}"
                f"{parties_section}"
                f"{rhetoric_section}"
                f"{specialists_section}"
                f"{convergence_section}"
            )
            # Use SK chat completion
            result = await self.kernel.invoke_prompt(
                function_name="deep_synthesis_thesis",
                plugin_name="deep_synthesis",
                prompt=prompt,
                settings=settings,
            )
            return str(result) if result else None
        except Exception as e:
            # FB-32 #1112: surface the real failure at WARNING (was
            # ``logger.debug``, which hid why Section 9 came back "unavailable").
            # Keep the ``return None`` contract so the caller records the
            # explicit status — visibility without changing the return-type
            # contract (None == "LLM did not produce a synthesis").
            logger.warning(f"LLM thesis generation unavailable (Section 9): {e}")
            return None


# #1842: no register_with_capability_registry here. This dead second
# surface (zero callers — not even tests) duplicated the production
# deep_synthesis_service declaration on registry_setup's surface with an
# identical capability list.
