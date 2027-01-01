"""Registry setup for the unified pipeline.

setup_registry() creates and populates a CapabilityRegistry with all
available components (agents, services, adapters).

Split from unified_pipeline.py (#310).
"""

import logging
from typing import Dict, Any, List, Tuple

from argumentation_analysis.core.capability_registry import (
    CapabilityRegistry,
    ServiceDiscovery,
    ComponentType,
)
from argumentation_analysis.orchestration.invoke_callables import (
    _invoke_quality_evaluator,
    _invoke_counter_argument,
    _invoke_debate_analysis,
    _invoke_governance,
    _invoke_jtms,
    _invoke_atms,
    _invoke_camembert_fallacy,
    _invoke_local_llm,
    _invoke_semantic_index,
    _invoke_speech_transcription,
    _invoke_hierarchical_fallacy,
    _invoke_fallacy_winner_reading,
    _invoke_fact_extraction,
    _invoke_propositional_logic,
    _invoke_fol_reasoning,
    _invoke_modal_logic,
    _invoke_dung_extensions,
    _invoke_dung_arbitration,
    _invoke_formal_synthesis,
    _invoke_nl_to_logic,
    _invoke_sat,
    _invoke_ranking,
    _invoke_bipolar,
    _invoke_aba,
    _invoke_adf,
    _invoke_aspic,
    _invoke_belief_revision,
    _invoke_probabilistic,
    _invoke_dialogue,
    _invoke_dl,
    _invoke_cl,
    _invoke_setaf,
    _invoke_weighted,
    _invoke_social,
    _invoke_eaf,
    _invoke_delp,
    _invoke_qbf,
    _invoke_asp_reasoning,
    _invoke_text_to_kb,
    _invoke_kb_to_tweety,
    _invoke_tweety_interpretation,
    _invoke_narrative_synthesis,
    _invoke_act2_narrative,
    _invoke_act1_framing,
    _invoke_historical_context,
    _invoke_strategic_read,
    _invoke_first_reading,
    _invoke_cross_passage_consistency,
    _invoke_coverage_review,
    _invoke_read_first,
    _invoke_act3_conclusion,
    _invoke_external_fol_solver,
    _invoke_external_modal_solver,
    _invoke_deep_synthesis,
    _invoke_ai_shield,
)

logger = logging.getLogger("UnifiedPipeline")


def setup_registry(
    include_optional: bool = True,
) -> CapabilityRegistry:
    """
    Create and populate a CapabilityRegistry with all available components.

    Registers agents, services, and adapters from the integrated student projects.
    Each registration is wrapped in try/except so missing optional dependencies
    don't prevent the registry from being created.

    Args:
        include_optional: If True, attempt to register components with optional
                         dependencies (CamemBERT, Dung/JVM, speech-to-text).

    Returns:
        Populated CapabilityRegistry instance.
    """
    registry = CapabilityRegistry()
    registered = []
    slots_declared = []
    skipped = []

    # --- Core agents (always available) ---

    # Counter-argument generation (2.3.3)
    try:
        from argumentation_analysis.agents.core.counter_argument import (
            register_with_capability_registry as register_counter_arg,
        )

        register_counter_arg(registry)  # type: ignore[no-untyped-call]
        # Wire invoke callable (registration was created by register_counter_arg)
        if "counter_argument_agent" in registry._registrations:
            registry._registrations["counter_argument_agent"].invoke = (
                _invoke_counter_argument
            )
        registered.append("counter_argument_agent")
    except ImportError as e:
        skipped.append(("counter_argument_agent", str(e)))

    # Argument quality evaluation (2.3.5)
    try:
        from argumentation_analysis.agents.core.quality.quality_evaluator import (
            ArgumentQualityEvaluator,
        )

        registry.register_agent(
            name="quality_evaluator",
            agent_class=ArgumentQualityEvaluator,
            # #1842: one table, demander-gated — virtue_detection and
            # quality_scoring had zero production consumers (the 9 virtues
            # run inside the evaluator; the registry routes the phase ask).
            capabilities=["argument_quality"],
            metadata={"description": "9-virtue argument quality evaluator"},
            invoke=_invoke_quality_evaluator,
        )
        registered.append("quality_evaluator")
    except ImportError as e:
        skipped.append(("quality_evaluator", str(e)))

    # Debate agent (1.2.7)
    try:
        from argumentation_analysis.agents.core.debate.debate_agent import (
            DebateAgent,
        )

        registry.register_agent(
            name="debate_agent",
            agent_class=DebateAgent,
            # #1842: stress-testing and scoring run inside the debate phase;
            # neither had a production consumer for the registry to route.
            capabilities=["adversarial_debate"],
            metadata={"description": "Multi-personality adversarial debate agent"},
            invoke=_invoke_debate_analysis,
        )
        registered.append("debate_agent")
    except ImportError as e:
        skipped.append(("debate_agent", str(e)))

    # Governance agent (2.1.6)
    try:
        from argumentation_analysis.agents.core.governance.governance_agent import (
            Agent as GovernanceAgent,
        )

        registry.register_agent(
            name="governance_agent",
            agent_class=GovernanceAgent,
            # #1842: _invoke_governance already runs the multi-method vote
            # and preference aggregation inside the governance_simulation
            # phase (GE-4 #1462) — separate registry strings had no router
            # value: any phase asking them resolved to this same invoke.
            capabilities=["governance_simulation"],
            metadata={
                "description": "5-voting-rule + 2-consensus-protocol governance agent (see governance_methods.py; the 8 social-choice functions live in social_choice.py)"
            },
            invoke=_invoke_governance,
        )
        registered.append("governance_agent")
    except ImportError as e:
        skipped.append(("governance_agent", str(e)))

    # --- Core services ---

    # JTMS belief maintenance (1.4.1)
    try:
        from argumentation_analysis.services.jtms.jtms_core import JTMS

        registry.register_service(
            name="jtms_service",
            service_class=JTMS,
            capabilities=["belief_maintenance"],
            metadata={"description": "Justification-based Truth Maintenance System"},
            invoke=_invoke_jtms,
        )
        registered.append("jtms_service")
    except ImportError as e:
        skipped.append(("jtms_service", str(e)))

    # ATMS assumption-based reasoning (1.4.1) (#292)
    try:
        from argumentation_analysis.services.jtms.atms_core import ATMS as ATMSCore

        registry.register_service(
            name="atms_service",
            service_class=ATMSCore,
            capabilities=["atms_reasoning"],
            metadata={
                "description": "Assumption-based Truth Maintenance System (ATMS)"
            },
            invoke=_invoke_atms,
        )
        registered.append("atms_service")
    except ImportError as e:
        skipped.append(("atms_service", str(e)))

    # Local LLM service (2.3.6)
    try:
        from argumentation_analysis.services.local_llm_service import (
            LocalLLMService,
        )

        registry.register_service(
            name="local_llm_service",
            service_class=LocalLLMService,
            # #2623 triage: "chat_completion" had zero production demanders —
            # the phase asks "local_llm" (and "chat_completion" is also an SK
            # service_id elsewhere, a different vocabulary). The service stays.
            capabilities=["local_llm"],
            metadata={"description": "OpenAI-compatible local LLM adapter"},
            invoke=_invoke_local_llm,
        )
        registered.append("local_llm_service")
    except ImportError as e:
        skipped.append(("local_llm_service", str(e)))

    # --- Optional adapters (may need heavy dependencies) ---

    if include_optional:
        # Self-hosted LLM fallacy detector (replaces CamemBERT, #297)
        try:
            registry.register_service(
                name="self_hosted_fallacy_detector",
                # The generic "fallacy_detection" left both fallacy services:
                # they answer with two output shapes, so no state writer could
                # be keyed on it, and its last two demanders now name their
                # producer (#4237, #4241).
                capabilities=["neural_fallacy_detection"],
                metadata={
                    "description": (
                        "Self-hosted LLM fallacy detector via function calling "
                        "(replaces CamemBERT Tier 2.5, #297)"
                    )
                },
                invoke=_invoke_camembert_fallacy,
            )
            registered.append("self_hosted_fallacy_detector")
        except Exception as e:
            skipped.append(("self_hosted_fallacy_detector", str(e)))

        # Hierarchical taxonomy-guided fallacy detection (#84)
        try:
            from argumentation_analysis.plugins.fallacy_workflow_plugin import (
                FallacyWorkflowPlugin,
            )

            registry.register_service(
                name="hierarchical_fallacy_detector",
                service_class=FallacyWorkflowPlugin,
                capabilities=["hierarchical_fallacy_detection"],
                metadata={
                    "description": (
                        "Hierarchical taxonomy-guided fallacy detection "
                        "with iterative deepening and one-shot fallback (#84)"
                    )
                },
                invoke=_invoke_hierarchical_fallacy,
            )
            registered.append("hierarchical_fallacy_detector")
        except ImportError as e:
            skipped.append(("hierarchical_fallacy_detector", str(e)))

        # Per-argument enrichment sub-step (#578 tier 3, #1553): NOT registered
        # here — its only capability ("per_argument_fallacy_detection") never
        # had a production demander (#2623 triage; #2137 closed without it).
        # The callable lives on, called directly by the complete path
        # (invoke_callables._invoke_hierarchical_fallacy) and the
        # conversational orchestrator; witness in
        # test_shared_capability_provider_selection_1553.py.

        # #3326 — post-vote targeted fallacy reading. The vote's options
        # (quality, k=8) and the fallacy sample (k=10) share a constant 3
        # units; the winner fell outside the sample on every measured pass.
        # This service walks the cited winners AFTER the vote — a distinct
        # phase (`fallacy_winner_reading`, depends_on governance in the
        # standard/full/spectacular builders), hence a distinct capability
        # with real demanders.
        try:
            registry.register_service(
                name="fallacy_winner_reader",
                capabilities=["fallacy_winner_reading"],
                metadata={
                    "description": (
                        "Targeted per-argument fallacy walk of the vote "
                        "winners the fallacy sample never examined (#3326)"
                    )
                },
                invoke=_invoke_fallacy_winner_reading,
            )
            registered.append("fallacy_winner_reader")
        except Exception as e:
            skipped.append(("fallacy_winner_reader", str(e)))

        # Semantic index service (Arg_Semantic_Index)
        try:
            from argumentation_analysis.services.semantic_index_service import (
                SemanticIndexService,
            )

            registry.register_service(
                name="semantic_index_service",
                service_class=SemanticIndexService,
                # #2623 triage: "argument_search" had zero production demanders
                # — the semantic_indexing phase (#2618) asks "semantic_indexing"
                # and calls search_arguments inside that one capability.
                capabilities=["semantic_indexing"],
                metadata={"description": "Semantic argument indexing service"},
                invoke=_invoke_semantic_index,
            )
            registered.append("semantic_index_service")
        except ImportError as e:
            skipped.append(("semantic_index_service", str(e)))

        # Speech transcription service (speech-to-text)
        try:
            from argumentation_analysis.services.speech_transcription_service import (
                SpeechTranscriptionService,
            )

            registry.register_service(
                name="speech_transcription_service",
                service_class=SpeechTranscriptionService,
                # #2623 triage: "speech_to_text" had zero production demanders
                # — the speech_transcription phase asks "speech_transcription".
                capabilities=["speech_transcription"],
                metadata={"description": "Whisper-based speech transcription service"},
                invoke=_invoke_speech_transcription,
            )
            registered.append("speech_transcription_service")
        except ImportError as e:
            skipped.append(("speech_transcription_service", str(e)))

    # --- Declare unfilled slots for future Tweety extensions ---
    tweety_registered, tweety_slots, tweety_skipped = _declare_tweety_slots(registry)
    registered.extend(tweety_registered)
    slots_declared.extend(tweety_slots)
    skipped.extend(tweety_skipped)

    # --- TweetyLogicPlugin: retired as a registry declaration #1604 (arbitration) ---
    # The plugin registration carried no invoke callable, so the MCP
    # invoke_capability(name) route never reached it and no phase ever
    # resolved "tweety_logic" — only the list readers (list_capabilities,
    # get_registry_summary, api/proposal_endpoints) carried the name. The
    # plugin itself stays alive: AgentFactory mounts it by name
    # ("tweety_logic") through a direct module import. Declaration exits,
    # not the component.

    # --- LogicAgentPlugin: retired as a registry declaration #1604 ---
    # The trio (propositional_reasoning, first_order_reasoning,
    # modal_reasoning) had zero demanders on every surface: no phase, no
    # resolver table, no PM-map line (no keyword hit), and every claim they
    # could carry is already carried by a phase-resolved capability
    # (propositional_logic, the FOL family, modal_logic). The plugin itself
    # stays alive: AgentFactory mounts it by speciality ("logic_agents",
    # factory.py) through a direct module import, and the real-verdict test
    # exercises it. The declaration exits, not the component.

    # --- TweetyResultInterpretationPlugin: formal results to NL (#476) ---
    try:
        from argumentation_analysis.plugins.tweety_result_interpretation_plugin import (
            TweetyResultInterpretationPlugin,
        )

        registry.register_plugin(
            name="tweety_result_interpretation_plugin",
            plugin_class=TweetyResultInterpretationPlugin,
            capabilities=["formal_result_interpretation"],
            metadata={
                "description": (
                    "SK plugin for interpreting formal Tweety results into "
                    "natural language (#476)"
                )
            },
        )
        registered.append("tweety_result_interpretation_plugin")
    except ImportError as e:
        skipped.append(("tweety_result_interpretation_plugin", str(e)))

    # --- TextToKBPlugin: NL → KB extraction (#474) ---
    try:
        from argumentation_analysis.plugins.text_to_kb_plugin import TextToKBPlugin

        registry.register_plugin(
            name="text_to_kb_plugin",
            plugin_class=TextToKBPlugin,
            capabilities=["nl_extraction", "argument_extraction"],
            metadata={
                "description": (
                    "SK plugin for NL→KB extraction with iterative descent (#474)"
                )
            },
        )
        registered.append("text_to_kb_plugin")
    except ImportError as e:
        skipped.append(("text_to_kb_plugin", str(e)))

    # --- KBToTweetyPlugin: KB → Tweety formula translation (#475) ---
    try:
        from argumentation_analysis.plugins.kb_to_tweety_plugin import KBToTweetyPlugin

        registry.register_plugin(
            name="kb_to_tweety_plugin",
            plugin_class=KBToTweetyPlugin,
            capabilities=["kb_to_tweety"],
            metadata={
                "description": (
                    "SK plugin for KB→Tweety formula translation with "
                    "translate-validate-retry loop (#475)"
                )
            },
        )
        registered.append("kb_to_tweety_plugin")
    except ImportError as e:
        skipped.append(("kb_to_tweety_plugin", str(e)))

    # --- Logic agent capabilities (#71 Formal Verification) ---
    logic_capabilities = [
        (
            "fact_extraction_service",
            ["fact_extraction"],
            "Heuristic claim extraction from text",
            _invoke_fact_extraction,
        ),
        (
            "propositional_logic_service",
            ["propositional_logic"],
            "Propositional logic analysis via Tweety",
            _invoke_propositional_logic,
        ),
        (
            "fol_reasoning_service",
            ["fol_reasoning"],
            "First-order logic analysis via Tweety",
            _invoke_fol_reasoning,
        ),
        (
            "modal_logic_service",
            ["modal_logic"],
            "Modal logic analysis via Tweety",
            _invoke_modal_logic,
        ),
        (
            "dung_extensions_service",
            ["dung_extensions"],
            "Dung AF extension computation via AFHandler",
            _invoke_dung_extensions,
        ),
        (
            "dung_arbitration_service",
            ["dung_arbitration"],
            "Selectable Dung grounded arbitration over sophism candidates (same-span rivalry)",
            _invoke_dung_arbitration,
        ),
        # multi_axis_compare_service — RETIRED #1604 (Cleanup Gate): zero
        # production demanders and no reader of the comparison differential
        # (see the census comment in test_one_capability_surface_1842.py);
        # function + registration + handler tests removed together.
        (
            "formal_synthesis_service",
            ["formal_synthesis"],
            "Aggregate formal analysis into unified report",
            _invoke_formal_synthesis,
        ),
        # SAT handler — no JVM dependency, uses PySAT+Z3 (#86)
        (
            "sat_handler",
            ["sat_solving"],
            "SAT/MaxSAT/MUS solver (PySAT + Z3)",
            _invoke_sat,
        ),
        # NL-to-formal-logic translation (#173)
        (
            "nl_to_logic_service",
            ["nl_to_logic_translation"],
            "NL→formal logic with LLM + Tweety validation",
            _invoke_nl_to_logic,
        ),
    ]
    for name, caps, desc, invoke_fn in logic_capabilities:
        try:
            registry.register_service(
                name=name,
                service_class=type(name, (), {}),
                capabilities=caps,
                metadata={"description": desc},
                invoke=invoke_fn,
            )
            registered.append(name)
        except Exception as e:
            skipped.append((name, str(e)))

    # --- TextToKB / KBToTweety / TweetyInterpretation services (#506) ---
    kb_invoke_services = [
        (
            "text_to_kb_service",
            ["nl_extraction", "argument_extraction"],
            "NL→KB extraction with iterative descent (#474)",
            _invoke_text_to_kb,
        ),
        (
            "kb_to_tweety_service",
            ["kb_to_tweety"],
            "KB→Tweety formula translation with retry (#475)",
            _invoke_kb_to_tweety,
        ),
        (
            "tweety_interpretation_service",
            ["formal_result_interpretation"],
            "Tweety formal results → NL interpretation (#476)",
            _invoke_tweety_interpretation,
        ),
    ]
    for name, caps, desc, invoke_fn in kb_invoke_services:
        try:
            registry.register_service(
                name=name,
                service_class=type(name, (), {}),
                capabilities=caps,
                metadata={"description": desc},
                invoke=invoke_fn,
            )
            registered.append(name)
        except Exception as e:
            skipped.append((name, str(e)))
    # --- Narrative synthesis service (#503) ---
    try:
        registry.register_service(
            name="narrative_synthesis_service",
            service_class=type("narrative_synthesis_service", (), {}),
            capabilities=["narrative_synthesis"],
            metadata={
                "description": (
                    "Produce readable prose narrative weaving together all "
                    "analysis phase outputs (quality, fallacies, JTMS, ATMS, "
                    "Dung, formal logic)"
                )
            },
            invoke=_invoke_narrative_synthesis,
        )
        registered.append("narrative_synthesis_service")
    except Exception as e:
        skipped.append(("narrative_synthesis_service", str(e)))

    # --- Acte II dialectical narrative service (#1137, Epic #1134) ---
    try:
        registry.register_service(
            name="act2_narrative_service",
            service_class=type("act2_narrative_service", (), {}),
            capabilities=["act2_narrative"],
            metadata={
                "description": (
                    "Generate the Acte II dialectical narrative — cut by "
                    "argumentative movement, woven per spec §4 (LLM-conducted, "
                    "fail-loud). Consumed by the R6 renderer."
                )
            },
            invoke=_invoke_act2_narrative,
        )
        registered.append("act2_narrative_service")
    except Exception as e:
        skipped.append(("act2_narrative_service", str(e)))

    # --- First reading (#3395, Epic #3374) ---
    try:
        registry.register_service(
            name="first_reading_service",
            service_class=type("first_reading_service", (), {}),
            capabilities=["first_reading"],
            metadata={
                "description": (
                    "Première lecture : UN appel sur le document entier, avant "
                    "toute prose, qui écrit les gestes que le texte fait "
                    "(nature, lecture d'une ligne, citation verbatim vérifiée, "
                    "position) dans state.defining_moves. Étiqueté "
                    "first_reading, jamais un verdict d'instrument. Consommé "
                    "par la sélection des unités par argument et par les "
                    "rédacteurs."
                )
            },
            invoke=_invoke_first_reading,
        )
        registered.append("first_reading_service")
    except Exception as e:
        skipped.append(("first_reading_service", str(e)))

    # --- Cross-passage consistency (#3432 ask 6b, Epic #3374) ---
    try:
        registry.register_service(
            name="cross_passage_consistency_service",
            service_class=type("cross_passage_consistency_service", (), {}),
            capabilities=["cross_passage_consistency"],
            metadata={
                "description": (
                    "Contrôle de cohérence entre passages éloignés : la KB "
                    "vient des slots de la première lecture (thèse, mécanisme, "
                    "piliers), jamais des unités de l'ouverture ; le raisonneur "
                    "propositionnel tranche (UNSAT), pas un prompt. L'Acte II "
                    "rend les deux citations et leurs positions, ou l'absence "
                    "honnête (#1941)."
                )
            },
            invoke=_invoke_cross_passage_consistency,
        )
        registered.append("cross_passage_consistency_service")
    except Exception as e:
        skipped.append(("cross_passage_consistency_service", str(e)))

    # --- Coverage reviewer (#3492, Epic #3374) ---
    try:
        registry.register_service(
            name="coverage_review_service",
            service_class=type("coverage_review_service", (), {}),
            capabilities=["coverage_review"],
            metadata={
                "description": (
                    "Revue de couverture après les phases profondes : relit ce "
                    "que l'analyse a EXAMINÉ (analysis_coverage[*].unit_ids) et "
                    "nomme au plus trois appuis ou réserves de la thèse qu'aucune "
                    "lentille n'a lus, chacun avec une citation vérifiée ; chaque "
                    "passage est routé vers la lentille de sa classe (modale, "
                    "descente des sophismes, FOL). Une lentille non câblée est "
                    "dite, jamais simulée (#1019)."
                )
            },
            invoke=_invoke_coverage_review,
        )
        registered.append("coverage_review_service")
    except Exception as e:
        skipped.append(("coverage_review_service", str(e)))

    # --- What a reader must be warned about first (#4138, Epic #3374) ---
    try:
        registry.register_service(
            name="read_first_service",
            service_class=type("read_first_service", (), {}),
            capabilities=["read_first"],
            metadata={
                "description": (
                    "Section « À lire d'abord » : une analyse libre du document "
                    "entier, puis au plus six passages qui agissent sur "
                    "l'auditoire au lieu de lui donner une raison, chacun avec "
                    "les mots du document. Imprimée avant l'Acte I ; éteinte par "
                    "défaut (ARGUMENTATION_READ_FIRST=on)."
                )
            },
            invoke=_invoke_read_first,
        )
        registered.append("read_first_service")
    except Exception as e:
        skipped.append(("read_first_service", str(e)))

    # --- Historian persona (#3377, Epic #3374) ---
    try:
        registry.register_service(
            name="historical_context_service",
            service_class=type("historical_context_service", (), {}),
            capabilities=["historical_context"],
            metadata={
                "description": (
                    "Historien : situe le document (date, lieu, acteurs, enjeux "
                    "d'alors) AVANT l'analyse. Savoir du modèle, étiqueté comme "
                    "tel dans l'état et dans le rendu. Lu par les traducteurs "
                    "NL→KB (nl_to_logic)."
                )
            },
            invoke=_invoke_historical_context,
        )
        registered.append("historical_context_service")
    except Exception as e:
        skipped.append(("historical_context_service", str(e)))

    # --- Strategist persona (#3377, Epic #3374) ---
    try:
        registry.register_service(
            name="strategic_read_service",
            service_class=type("strategic_read_service", (), {}),
            capabilities=["strategic_read"],
            metadata={
                "description": (
                    "Stratège : joueurs, options, profil de préférences, et la "
                    "manipulabilité que le moteur de gouvernance CALCULE "
                    "(gagnant de Condorcet, pivot d'un joueur, coalition à deux). "
                    "#3524 : un pivot ou une coalition n'est retenu que si ses "
                    "porteurs classent le nouveau gagnant devant l'actuel ; les "
                    "déplacements écartés sont comptés "
                    "(`dropped_against_interest`), jamais silencieux. "
                    "Consommé par act1_framing, qui ne produit plus sa propre "
                    "lecture."
                )
            },
            invoke=_invoke_strategic_read,
        )
        registered.append("strategic_read_service")
    except Exception as e:
        skipped.append(("strategic_read_service", str(e)))

    # --- Acte I framing narrative service (#1136, Epic #1134) ---
    try:
        registry.register_service(
            name="act1_framing_service",
            service_class=type("act1_framing_service", (), {}),
            capabilities=["act1_framing"],
            metadata={
                "description": (
                    "Generate the Acte I framing — mise en situation: genre, "
                    "enjeux, derived expected fallacy spectrum, game-theoretic "
                    "read. LLM-conducted, fail-loud. Consumed by the R6 renderer."
                )
            },
            invoke=_invoke_act1_framing,
        )
        registered.append("act1_framing_service")
    except Exception as e:
        skipped.append(("act1_framing_service", str(e)))

    # --- Acte III actionable conclusion service (#1138, Epic #1134) ---
    try:
        registry.register_service(
            name="act3_conclusion_service",
            service_class=type("act3_conclusion_service", (), {}),
            capabilities=["act3_conclusion"],
            metadata={
                "description": (
                    "Generate the Acte III actionable conclusion — gated verdict "
                    "(G1-G4, band-adapted from #1008 §2), balanced appréciations, "
                    "and que-faire (contrer / weak points / game-theoretic "
                    "what-next). LLM-conducted, fail-loud. Consumed by R6."
                )
            },
            invoke=_invoke_act3_conclusion,
        )
        registered.append("act3_conclusion_service")
    except Exception as e:
        skipped.append(("act3_conclusion_service", str(e)))

    # --- External solver routing services (#504) ---
    for name, caps, desc, invoke_fn in [
        (
            "external_fol_solver_service",
            ["external_fol_solving"],
            "Route FOL formulas to EProver/Prover9 with TweetyBridge fallback",
            _invoke_external_fol_solver,
        ),
        (
            "external_modal_solver_service",
            # #4301 — the capability DECLARATION exits: the modal phase that
            # was this pair's only demander left the spectacular workflow, so
            # the pair has zero production demanders and the census (#1842)
            # asks the declaration to leave. The triage map must not grow to
            # absorb that silence. The component stays registered — by name,
            # with its invoke callable — and can be mounted again; the
            # declaration is what the census counts.
            [],
            "Route modal formulas to SPASS with TweetyBridge fallback",
            _invoke_external_modal_solver,
        ),
    ]:
        try:
            registry.register_service(
                name=name,
                service_class=type(name, (), {}),
                capabilities=caps,
                metadata={"description": desc},
                invoke=invoke_fn,
            )
            registered.append(name)
        except Exception as e:
            skipped.append((name, str(e)))

    # --- Collaborative multi-agent debate (#175) ---
    try:
        from argumentation_analysis.orchestration.collaborative_debate import (
            _invoke_collaborative_analysis,
        )

        registry.register_service(
            name="collaborative_debate_service",
            service_class=type("collaborative_debate_service", (), {}),
            capabilities=["collaborative_analysis"],
            metadata={
                "description": (
                    "Multi-agent collaborative debate with 4 distinct roles "
                    "(critic, validator, devil's advocate, synthesizer)"
                )
            },
            invoke=_invoke_collaborative_analysis,
        )
        registered.append("collaborative_debate_service")
    except ImportError as e:
        skipped.append(("collaborative_debate_service", str(e)))

    # Deep synthesis service (#532)
    try:
        registry.register_service(
            name="deep_synthesis_service",
            service_class=type("DeepSynthesisService", (), {}),
            # #1842: the report shape (multi-page, grounded, 9 sections) is
            # what the deep_synthesis phase produces, not separate routing
            # asks — neither string had a production consumer.
            capabilities=["deep_synthesis"],
            metadata={
                "description": "Aggregates spectacular-run state into multi-page grounded markdown report (9 sections)",
                "sections": 9,
            },
            invoke=_invoke_deep_synthesis,
        )
        registered.append("deep_synthesis_service")
    except Exception as e:
        skipped.append(("deep_synthesis_service", str(e)))

    # Stakes & stakeholders extraction (Track TT #723)
    try:
        from argumentation_analysis.orchestration.invoke_callables import (
            _invoke_stakes_extractor,
        )

        registry.register_service(
            name="stakes_extractor_service",
            service_class=type("StakesExtractorService", (), {}),
            capabilities=["stakes_extraction"],
            metadata={
                "description": "Extracts discourse stakes, stakeholders, rhetorical register, and discursive arena",
            },
            invoke=_invoke_stakes_extractor,
        )
        registered.append("stakes_extractor_service")
    except Exception as e:
        skipped.append(("stakes_extractor_service", str(e)))

    # AI Shield service — adversarial input/output validation (#841)
    try:
        from argumentation_analysis.orchestration.invoke_callables import (
            _invoke_ai_shield,
        )

        registry.register_service(
            name="ai_shield_service",
            service_class=type("AIShieldService", (), {}),
            # #2623 triage: "output_filtering" and "adversarial_protection"
            # had zero production demanders — one shield, one askable name
            # ("input_validation"); the REST endpoint imports the service
            # directly and never resolved either alias.
            capabilities=["input_validation"],
            metadata={
                "description": "AI Shield — adversarial protection for LLM pipeline (injection, jailbreak, bias, leak detection)",
                "presets": ["basic", "advanced", "output_only", "strict"],
            },
            invoke=_invoke_ai_shield,
        )
        registered.append("ai_shield_service")
    except Exception as e:
        skipped.append(("ai_shield_service", str(e)))

    # Bilan en fin de fonction : il doit suivre la DERNIÈRE inscription, sinon
    # les blocs ci-dessus s'ajoutent à un compte déjà journalisé (#1748). Trois
    # populations, pas deux : un handler Tweety dont l'inscription échoue est
    # déclaré absent (slot), pas silencieux — 37/0 était invariant à travers
    # cette distinction (#1019).
    logger.info(
        f"Registry setup complete: {len(registered)} registered, "
        f"{len(slots_declared)} declared-absent slots, {len(skipped)} skipped"
    )
    if slots_declared:
        logger.debug(f"Declared-absent capability slots: {slots_declared}")
    if skipped:
        logger.debug(f"Skipped components: {[s[0] for s in skipped]}")

    return registry


def _declare_tweety_slots(
    registry: CapabilityRegistry,
) -> tuple[List[str], List[str], List[Tuple[str, str]]]:
    """Register Tweety handler capabilities (Track A #55-#62, #85-#86).

    Returns its own tally to merge into the setup summary (#1748):
    (registered handler names, declared-absent capability slots,
    (name, reason) for handlers where even slot declaration failed).
    """
    tweety_handlers = [
        (
            "ranking_semantics_handler",
            ["ranking_semantics"],
            "Qualitative argument ranking (12 reasoners: categorizer, burden, discussion, counting, tuples, strategy, propagation, saf, counter_transitivity, probabilistic_ranking, iterated_graded_defense, serialisable)",
            _invoke_ranking,
        ),
        (
            "bipolar_handler",
            ["bipolar_argumentation"],
            "Bipolar argumentation (support + attack)",
            _invoke_bipolar,
        ),
        (
            "aba_handler",
            ["aba_reasoning"],
            "Assumption-Based Argumentation",
            _invoke_aba,
        ),
        (
            "adf_handler",
            ["adf_reasoning"],
            "Abstract Dialectical Frameworks",
            _invoke_adf,
        ),
        (
            "aspic_handler",
            ["aspic_plus_reasoning"],
            "ASPIC+ structured argumentation",
            _invoke_aspic,
        ),
        (
            "belief_revision_handler",
            ["belief_revision"],
            "Belief dynamics and revision operators",
            _invoke_belief_revision,
        ),
        (
            "probabilistic_handler",
            ["probabilistic_argumentation"],
            "Probabilistic argument acceptance",
            _invoke_probabilistic,
        ),
        (
            "dialogue_handler",
            ["dialogue_protocols"],
            "Agent dialogue and negotiation protocols",
            _invoke_dialogue,
        ),
        # New handlers (#86)
        (
            "dl_handler",
            ["description_logic"],
            "ALC Description Logic (TBox/ABox reasoning)",
            _invoke_dl,
        ),
        (
            "cl_handler",
            ["conditional_logic"],
            "Conditional Logic (System Z, non-monotonic)",
            _invoke_cl,
        ),
        # AF variants (#87)
        (
            "setaf_handler",
            ["setaf_reasoning"],
            "Set Argumentation Frameworks (collective attacks)",
            _invoke_setaf,
        ),
        (
            "weighted_handler",
            ["weighted_argumentation"],
            "Weighted Argumentation Frameworks (attack weights)",
            _invoke_weighted,
        ),
        (
            "social_handler",
            ["social_argumentation"],
            "Social Abstract Argumentation (voting + attacks)",
            _invoke_social,
        ),
        # New handlers (#88, #89, #90)
        (
            "eaf_handler",
            ["epistemic_argumentation"],
            "Epistemic AF (belief-aware multi-agent argumentation)",
            _invoke_eaf,
        ),
        (
            "delp_handler",
            ["defeasible_logic"],
            "Defeasible Logic Programming (dialectical trees)",
            _invoke_delp,
        ),
        (
            "qbf_handler",
            ["qbf_reasoning"],
            "Quantified Boolean Formulas (∀/∃ over PL)",
            _invoke_qbf,
        ),
        # Clingo/ASP solver (#479). #1604: the "answer_set_programming"
        # alias is retired — zero demanders ever resolved it (census
        # measured 0 phase literals; retired like the #2733 aliases), and
        # "asp_reasoning" now carries the stable-extension cross-check
        # phase in formal_extended.
        (
            "asp_reasoning_handler",
            ["asp_reasoning"],
            "Answer Set Programming via Clingo (JVM or Python)",
            _invoke_asp_reasoning,
        ),
    ]
    registered: List[str] = []
    slots_declared: List[str] = []
    skipped: List[Tuple[str, str]] = []
    for name, caps, desc, invoke_fn in tweety_handlers:
        # #3544: the bipolar phase needs no JVM — the solver's call left it,
        # and the support relation, the cycles and the articulation points are
        # computed JVM-free. The ASP route has a Python backend for the same
        # reason (its slot is declared without a JVM requirement too).
        requirements = (
            [] if name in ("asp_reasoning_handler", "bipolar_handler") else ["jvm"]
        )
        try:
            registry.register_service(
                name=name,
                service_class=type(name, (), {}),  # placeholder class
                capabilities=caps,
                metadata={"description": desc},
                requires=requirements,
                invoke=invoke_fn,
            )
            registered.append(name)
        except Exception as e:
            logger.debug(f"Tweety handler {name} registration deferred: {e}")
            # Fall back to slot declaration if registration failed: the
            # capability is known but declared absent, not silently missing.
            slot_error = None
            for cap in caps:
                try:
                    registry.declare_slot(cap, requires=requirements, description=desc)
                    slots_declared.append(cap)
                except Exception as declare_err:
                    slot_error = declare_err
            if slot_error is not None:
                skipped.append((name, str(slot_error)))
    return registered, slots_declared, skipped
