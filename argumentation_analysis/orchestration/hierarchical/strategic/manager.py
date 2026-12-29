"""
Définit le Gestionnaire Stratégique, le "cerveau" de l'orchestration.

Ce module contient la classe `StrategicManager`, qui est le point d'entrée
et le coordinateur principal de la couche stratégique. Il est responsable
de la prise de décision de haut niveau.

RA-4 #1049: Extended with LLM-driven objective generation and
UnifiedAnalysisState bridge for strategic NL journaling.
"""

from typing import Dict, List, Any, Optional
import asyncio
import copy
import json
import logging
from datetime import datetime
import uuid

from argumentation_analysis.orchestration.hierarchical.strategic.state import (
    StrategicState,
)
from argumentation_analysis.core.reading_window import selected_text

# The privacy-guarded text preview the objectives LLM reads (#2915).
_OBJECTIVES_PREVIEW_WINDOW = 2000
from argumentation_analysis.core.communication import (
    MessageMiddleware,
    create_default_middleware,
    StrategicAdapter,
    MessagePriority,
    ChannelType,
    Message,
    MessageType,
    AgentLevel,
)


class StrategicManager:
    """
    Orchestre la couche stratégique de l'analyse hiérarchique.

    Le `StrategicManager` agit comme le décideur principal. Sa logique est
    centrée autour du cycle de vie d'une analyse :
    1.  **Initialisation**: Interprète la requête initiale et la transforme
        en objectifs et en un plan d'action de haut niveau.
    2.  **Délégation**: Communique ce plan à la couche tactique via des
        directives.
    3.  **Supervision**: Traite les rapports de progression et les alertes
        remontées par la couche tactique.
    4.  **Ajustement**: Si nécessaire, modifie la stratégie, réalloue les
        ressources ou change les priorités en fonction des feedbacks.
    5.  **Conclusion**: Lorsque l'analyse est terminée, il synthétise
        les résultats finaux en une conclusion globale.

    Attributes:
        state (StrategicState): L'état interne qui contient le plan,
            les objectifs, les métriques et l'historique des décisions.
        logger (logging.Logger): Le logger pour les événements.
        middleware (MessageMiddleware): Le système de communication pour
            interagir avec les autres couches.
        adapter (StrategicAdapter): Un adaptateur simplifiant l'envoi et la
            réception de messages via le middleware.
    """

    def __init__(
        self,
        strategic_state: Optional[StrategicState] = None,
        middleware: Optional[MessageMiddleware] = None,
        kernel: Any = None,
        llm_service_id: str = "chat_completion",
        unified_state: Any = None,
    ):
        """
        Initialise le `StrategicManager`.

        Args:
            strategic_state: L'état stratégique à utiliser. Si None,
                un nouvel état est créé.
            middleware: Le middleware de communication. Si None, un
                nouveau middleware est créé.
            kernel: Optional Semantic Kernel instance. If provided,
                _define_initial_objectives() will use LLM-driven generation.
                If None (backward compat), falls back to hardcoded objectives.
            llm_service_id: The SK service ID for LLM calls.
            unified_state: Optional UnifiedAnalysisState instance. If provided,
                objectives and decisions are bridged to it after each operation.
        """
        self.state = strategic_state or StrategicState()
        self.logger = logging.getLogger(__name__)
        self.middleware = middleware or create_default_middleware()
        self.adapter = StrategicAdapter(
            agent_id="strategic_manager", middleware=self.middleware
        )
        # RA-4 #1049: LLM-driven objectives + state bridge
        self._kernel = kernel
        self._llm_service_id = llm_service_id
        self._unified_state = unified_state

    def initialize_analysis(self, text: str) -> Dict[str, Any]:
        """
        Démarre et configure une nouvelle analyse à partir d'un texte.

        C'est le point d'entrée principal. Cette méthode réinitialise l'état,
        effectue une analyse préliminaire pour définir des objectifs et un
        plan, et alloue les ressources initiales.

        Args:
            text: Le texte source à analyser.

        Returns:
            Un dictionnaire contenant le plan stratégique initial et les
            objectifs globaux.
        """
        self.logger.info("Initialisation d'une nouvelle analyse rhétorique")
        self.state.set_raw_text(text)

        self._define_initial_objectives()
        self._create_initial_strategic_plan()
        self._allocate_initial_resources()

        self._log_decision(
            "Initialisation de l'analyse",
            "Analyse préliminaire et définition des objectifs initiaux",
        )

        # RA-4 #1049: Bridge objectives + decisions to UnifiedAnalysisState
        self._sync_to_unified_state()

        # Délègue le plan initial à la couche tactique
        self.adapter.issue_directive(
            directive_type="new_strategic_plan",
            parameters={
                "plan": self.state.strategic_plan,
                "objectives": self.state.global_objectives,
            },
            recipient_id="tactical_coordinator",
            priority=MessagePriority.HIGH,
        )

        return {
            "objectives": self.state.global_objectives,
            "strategic_plan": self.state.strategic_plan,
        }

    def process_tactical_feedback(self, feedback: Dict[str, Any]) -> Dict[str, Any]:
        """
        Traite un rapport de la couche tactique et ajuste la stratégie.

        Cette méthode est appelée périodiquement ou en réponse à une alerte.
        Elle met à jour les métriques de progression et, si des problèmes
        sont signalés, détermine et applique les ajustements nécessaires.

        Args:
            feedback: Un rapport de la couche tactique, contenant
                les métriques de progression et les problèmes rencontrés.

        Returns:
            Un dictionnaire résumant les ajustements décidés et l'état
            actuel des métriques.
        """
        self.logger.info("Traitement du feedback du niveau tactique")

        # Mise à jour de l'état avec le nouveau feedback
        if "progress_metrics" in feedback:
            self.state.update_global_metrics(feedback["progress_metrics"])

        issues = feedback.get("issues", [])
        adjustments = {}

        if issues:
            adjustments = self._determine_strategic_adjustments(issues)
            self._apply_strategic_adjustments(adjustments)
            self._log_decision(
                "Ajustement stratégique",
                f"Réponse à {len(issues)} problème(s) signalé(s).",
            )
            # Communique les ajustements à la couche tactique
            self._send_strategic_adjustments(adjustments)

        # RA-4 #1049: Bridge updated state to UnifiedAnalysisState
        self._sync_to_unified_state()

        return {
            "strategic_adjustments": adjustments,
            "updated_metrics": self.state.global_metrics,
        }

    def evaluate_final_results(self, results: Dict[str, Any]) -> Dict[str, Any]:
        """
        Évalue les résultats finaux et formule une conclusion.

        C'est la dernière étape du processus. Elle compare les résultats
        consolidés aux objectifs initiaux, calcule un score de succès et
        génère une conclusion narrative.

        Args:
            results: Un dictionnaire contenant les résultats finaux de
                toutes les analyses.

        Returns:
            Un rapport final contenant la conclusion, l'évaluation
            détaillée et un snapshot de l'état final.
        """
        self.logger.info("Évaluation des résultats finaux de l'analyse")

        evaluation = self._evaluate_results_against_objectives(results)
        conclusion = self._formulate_conclusion(results, evaluation)
        self.state.set_final_conclusion(conclusion)

        self._log_decision("Évaluation finale", "Conclusion formulée.")

        # GE-FIX M3 BO-1 #1471: replace non-existent publish_strategic_decision()
        # with the closest equivalent in StrategicAdapter: broadcast_objective()
        # (which accepts an objective_type + content payload).
        # The previous call crashed Phase 4 with AttributeError, hiding the
        # honest decision from downstream consumers (anti-théâtre #1019).
        self.adapter.broadcast_objective(
            objective_type="strategic_decision",
            content={
                "decision_type": "final_conclusion",
                "conclusion": conclusion,
                "evaluation": evaluation,
            },
            priority=MessagePriority.HIGH,
        )

        return {
            "conclusion": conclusion,
            "evaluation": evaluation,
            "final_state": self.state.get_snapshot(),
        }

    def request_tactical_status(self) -> Optional[Dict[str, Any]]:
        """
        Demande un rapport de statut à la demande à la couche tactique.

        Permet de "sonder" l'état de la couche inférieure en dehors des
        rapports de feedback réguliers.

        Returns:
            Le statut actuel de la couche tactique, ou None en cas d'échec.
        """
        self.logger.info("Demande de statut au niveau tactique.")
        try:
            response = self.adapter.request_tactical_info(
                request_type="status_report",
                recipient_id="tactical_coordinator",
                timeout=5.0,
            )
            if response:
                self.logger.info("Statut tactique reçu.")
                return response
            self.logger.warning("Timeout pour la demande de statut tactique.")
            return None
        except Exception as e:
            self.logger.error(f"Erreur lors de la demande de statut tactique: {e}")
            return None

    # ... Les méthodes privées restent inchangées comme détails d'implémentation ...
    def _define_initial_objectives(self) -> None:
        """Define strategic objectives — LLM-driven if kernel available, else fallback.

        When fallback is used, objectives are tagged source="degraded" so downstream
        consumers can detect non-LLM output (anti-théâtre R369).
        """
        if self._kernel is not None:
            try:
                loop = asyncio.get_event_loop()
                if loop.is_running():
                    # Already in async context — can't run_until_complete.
                    # Sync callers in async context must use initialize_analysis_async().
                    self.logger.warning(
                        "Cannot run LLM objectives in sync path within async loop — "
                        "use initialize_analysis_async(). Falling back to degraded."
                    )
                    objectives = self._fallback_objectives()
                else:
                    objectives = loop.run_until_complete(
                        self._generate_llm_objectives()
                    )
            except (json.JSONDecodeError, ValueError, TypeError, RuntimeError) as e:
                # Narrowed catch: only LLM/parse/async errors, not blanket Exception.
                self.logger.warning(
                    "LLM objective generation failed (%s: %s), using degraded fallback",
                    type(e).__name__,
                    e,
                )
                objectives = self._fallback_objectives()
            except Exception as e:
                # Unexpected errors: log at ERROR level for visibility (fail-loud).
                self.logger.error(
                    "UNEXPECTED error in LLM objective generation (%s: %s), "
                    "using degraded fallback — investigate if persistent",
                    type(e).__name__,
                    e,
                )
                objectives = self._fallback_objectives()
        else:
            objectives = self._fallback_objectives()

        for objective in objectives:
            self.state.add_global_objective(objective)

    def _fallback_objectives(self) -> List[Dict[str, Any]]:
        """Return the original 4 hardcoded objectives (backward-compat fallback).

        Each objective is tagged with source="degraded" so downstream consumers
        can distinguish LLM-generated objectives from degraded fallback ones.
        This prevents the anti-théâtre violation R369 where deterministic output
        masquerades as LLM-driven.
        """
        return [
            {
                "id": "obj-1",
                "description": "Identifier les arguments principaux",
                "priority": "high",
                "source": "degraded",
            },
            {
                "id": "obj-2",
                "description": "Détecter les sophismes",
                "priority": "high",
                "source": "degraded",
            },
            {
                "id": "obj-3",
                "description": "Analyser la structure logique",
                "priority": "medium",
                "source": "degraded",
            },
            {
                "id": "obj-4",
                "description": "Évaluer la cohérence globale",
                "priority": "medium",
                "source": "degraded",
            },
        ]

    async def _generate_llm_objectives(self) -> List[Dict[str, Any]]:
        """Use LLM to generate context-aware strategic objectives.

        Reads the raw text (first 2000 chars) and produces 3-6 NL objectives
        describing argument STRUCTURE, not nominative content (privacy guard).

        On any failure, returns fallback objectives.
        """
        text = getattr(self.state, "raw_text", None)
        if not text:
            self.logger.info("No raw_text available for LLM objectives, using fallback")
            return self._fallback_objectives()

        text_preview = selected_text(
            text,
            _OBJECTIVES_PREVIEW_WINDOW,
            "strategic_objectives",
            state=self._unified_state,
        )

        # Epic #1258 / Track 1 #1259 — the opaque-ID discipline (lines below) is
        # dropped when the working state is deanonymized, so strategic objectives
        # may reference the real speaker/arena (the export boundary guard is
        # Track 3 sanitize_state, not this prompt).
        _deanonymized = bool(getattr(self.state, "deanonymized", True))
        _opaque_rules = (
            ""
            if _deanonymized
            else (
                "- Décris la STRUCTURE argumentative, jamais le nom de l'auteur ou des citations directes\n"
                "- Utilise des identifiants opaques (ex: 'Source_A', 'Argument_principal_1')\n"
            )
        )

        prompt = (
            "Tu es un analyste rhétorique stratégique. À partir du texte ci-dessous, "
            "génère 3 à 6 objectifs d'analyse stratégique.\n\n"
            "RÈGLES IMPÉRATIVES :\n"
            f"{_opaque_rules}"
            "- Chaque objectif doit être un JSON object avec clés: id, description, priority\n"
            "- id au format 'obj-N', priority parmi 'high', 'medium', 'low'\n"
            "- Retourne UNIQUEMENT un tableau JSON valide, sans markdown\n\n"
            f"TEXTE (extrait) :\n{text_preview}\n\n"
            "OBJECTIFS JSON :"
        )

        try:
            from semantic_kernel.functions import KernelArguments
            from semantic_kernel.prompt_template import (
                PromptTemplateConfig,
                InputVariable,
            )

            # Use a simple invoke on the kernel with a direct prompt
            result = await self._kernel.invoke_prompt(
                function_name="generate_objectives",
                plugin_name="StrategicObjectiveGenerator",
                prompt=prompt,
                settings=(
                    self._kernel.get_service(
                        self._llm_service_id
                    ).get_prompt_execution_settings()
                    if hasattr(self._kernel, "get_service")
                    else None
                ),
            )

            response_text = str(result).strip()

            # Parse JSON array from response
            # Handle potential markdown code blocks
            if response_text.startswith("```"):
                lines = response_text.split("\n")
                lines = [l for l in lines if not l.strip().startswith("```")]
                response_text = "\n".join(lines).strip()

            objectives = json.loads(response_text)
            if not isinstance(objectives, list) or len(objectives) == 0:
                raise ValueError("LLM did not return a non-empty list")

            # Validate each objective has required keys
            for obj in objectives:
                if not all(k in obj for k in ("id", "description", "priority")):
                    raise ValueError(f"Objective missing required keys: {obj}")

            self.logger.info("LLM generated %d strategic objectives", len(objectives))
            # Tag LLM-generated objectives with source="llm"
            for obj in objectives:
                obj["source"] = "llm"
            return objectives

        except (json.JSONDecodeError, ValueError, TypeError) as e:
            # Parse/validation errors — expected failure modes
            self.logger.warning(
                "LLM objective generation failed (%s: %s), using degraded fallback",
                type(e).__name__,
                e,
            )
            return self._fallback_objectives()
        except (ConnectionError, TimeoutError, asyncio.TimeoutError) as e:
            # Network/timeout errors — expected failure modes
            self.logger.warning(
                "LLM objective generation network error (%s: %s), using degraded fallback",
                type(e).__name__,
                e,
            )
            return self._fallback_objectives()
        except Exception as e:
            # Unexpected errors: fail-loud at ERROR level
            self.logger.error(
                "UNEXPECTED error in _generate_llm_objectives (%s: %s) — investigate",
                type(e).__name__,
                e,
            )
            return self._fallback_objectives()

    async def initialize_analysis_async(self, text: str) -> Dict[str, Any]:
        """Async variant of initialize_analysis for callers already in async context.

        Uses LLM objective generation if kernel is available.
        """
        self.logger.info("Initialisation async d'une nouvelle analyse rhétorique")
        self.state.set_raw_text(text)

        # LLM-driven objectives (async-native)
        if self._kernel is not None:
            try:
                objectives = await self._generate_llm_objectives()
                for obj in objectives:
                    self.state.add_global_objective(obj)
            except (
                json.JSONDecodeError,
                ValueError,
                TypeError,
                ConnectionError,
                TimeoutError,
                asyncio.TimeoutError,
            ) as e:
                self.logger.warning(
                    "LLM objectives failed in async path (%s: %s), using degraded fallback",
                    type(e).__name__,
                    e,
                )
                for obj in self._fallback_objectives():
                    self.state.add_global_objective(obj)
            except Exception as e:
                self.logger.error(
                    "UNEXPECTED error in async LLM objectives (%s: %s) — investigate",
                    type(e).__name__,
                    e,
                )
                for obj in self._fallback_objectives():
                    self.state.add_global_objective(obj)
        else:
            self._define_initial_objectives()

        self._create_initial_strategic_plan()
        self._allocate_initial_resources()

        self._log_decision(
            "Initialisation de l'analyse (async)",
            "Analyse préliminaire et définition des objectifs initiaux",
        )

        # RA-4 #1049: Bridge objectives + decisions to UnifiedAnalysisState
        self._sync_to_unified_state()

        # Délègue le plan initial à la couche tactique
        self.adapter.issue_directive(
            directive_type="new_strategic_plan",
            parameters={
                "plan": self.state.strategic_plan,
                "objectives": self.state.global_objectives,
            },
            recipient_id="tactical_coordinator",
            priority=MessagePriority.HIGH,
        )

        return {
            "objectives": self.state.global_objectives,
            "strategic_plan": self.state.strategic_plan,
        }

    def _sync_to_unified_state(self) -> None:
        """Bridge StrategicState objectives and decisions to UnifiedAnalysisState.

        No-op if _unified_state is None (backward compat).
        """
        if self._unified_state is None:
            return
        try:
            from argumentation_analysis.core.strategic_bridge import (
                sync_strategic_to_unified,
            )

            count = sync_strategic_to_unified(self.state, self._unified_state)
            self.logger.info("Bridged %d objectives to UnifiedAnalysisState", count)
        except Exception as e:
            self.logger.warning("Failed to bridge to UnifiedAnalysisState: %s", e)

    def _create_initial_strategic_plan(self) -> None:
        plan_update = {
            "phases": [
                {
                    "id": "phase-1",
                    "name": "Analyse préliminaire",
                    "objectives": ["obj-1"],
                },
                {
                    "id": "phase-2",
                    "name": "Analyse approfondie",
                    "objectives": ["obj-2", "obj-3"],
                },
                {"id": "phase-3", "name": "Synthèse", "objectives": ["obj-4"]},
            ],
            "dependencies": {"phase-2": ["phase-1"], "phase-3": ["phase-2"]},
            "priorities": {"phase-1": "high", "phase-2": "high", "phase-3": "medium"},
        }
        self.state.update_strategic_plan(plan_update)

    def _allocate_initial_resources(self) -> None:
        allocation_update = {
            "agent_assignments": {
                "informal_analyzer": ["phase-1", "phase-2"],
                "logic_analyzer": ["phase-2", "phase-3"],
            },
            "computational_budget": {"informal_analyzer": 0.5, "logic_analyzer": 0.5},
        }
        self.state.update_resource_allocation(allocation_update)

    def _determine_strategic_adjustments(
        self, issues: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        adjustments = {
            "plan_updates": {},
            "resource_reallocation": {},
            "objective_modifications": [],
        }
        for issue in issues:
            issue_type = issue.get("type")
            if issue_type == "resource_shortage":
                resource = issue.get("resource")
                if resource:
                    adjustments["resource_reallocation"][resource] = {
                        "budget_increase": 0.2
                    }
            elif issue_type == "objective_unrealistic":
                objective_id = issue.get("objective_id")
                if objective_id:
                    adjustments["objective_modifications"].append(
                        {
                            "id": objective_id,
                            "action": "modify",
                            "updates": {"priority": "low"},
                        }
                    )
        return adjustments

    def _apply_strategic_adjustments(self, adjustments: Dict[str, Any]) -> None:
        if "plan_updates" in adjustments:
            self.state.update_strategic_plan(adjustments["plan_updates"])
        if "resource_reallocation" in adjustments:
            self.state.update_resource_allocation(adjustments["resource_reallocation"])
        if "objective_modifications" in adjustments:
            for mod in adjustments["objective_modifications"]:
                for i, obj in enumerate(self.state.global_objectives):
                    if obj["id"] == mod["id"]:
                        self.state.global_objectives[i].update(mod.get("updates", {}))
                        break

    def _send_strategic_adjustments(self, adjustments: Dict[str, Any]) -> None:
        self.adapter.issue_directive(
            directive_type="strategic_adjustment",
            parameters=adjustments,
            recipient_id="tactical_coordinator",
            priority=MessagePriority.HIGH,
        )
        self.logger.info("Ajustements stratégiques envoyés.")

    def _evaluate_results_against_objectives(
        self, results: Dict[str, Any]
    ) -> Dict[str, Any]:
        evaluation = {
            "objectives_evaluation": {},
            "overall_success_rate": 0.0,
            "strengths": [],
            "weaknesses": [],
        }
        total_score = 0.0
        for objective in self.state.global_objectives:
            obj_id = objective["id"]
            success_rate = results.get(obj_id, {}).get("success_rate", 0.0)
            total_score += success_rate
            evaluation["objectives_evaluation"][obj_id] = {"success_rate": success_rate}
            if success_rate >= 0.8:
                evaluation["strengths"].append(objective["description"])
            elif success_rate <= 0.4:
                evaluation["weaknesses"].append(objective["description"])
        if self.state.global_objectives:
            evaluation["overall_success_rate"] = total_score / len(
                self.state.global_objectives
            )
        return evaluation

    def _formulate_conclusion(
        self, results: Dict[str, Any], evaluation: Dict[str, Any]
    ) -> str:
        # CC #1531 item 3: cite real elements, not a rate-keyed boilerplate.
        # The three fixed phrases carried no finding, so a starved run
        # (``success_rate=1.0`` on tasks that produced nothing) earned
        # « Analyse réussie avec une performance globale élevée » (#1019).
        # ``evaluation`` already carries the real measurements — per-objective
        # production rates and the objective descriptions that crossed the
        # strong (>=0.8) / weak (<=0.4) thresholds (see
        # ``_evaluate_results_against_objectives``) — so cite them instead of a
        # free-floating adjective. Anti-pendule: the conclusion REFLECTS what
        # was measured; it does not invent counts, and a corpus that yields
        # zero findings is a result reported as such, not a gap to mask.
        overall_rate = evaluation.get("overall_success_rate", 0.0)
        objectives_eval = evaluation.get("objectives_evaluation", {})
        strengths = evaluation.get("strengths", [])
        weaknesses = evaluation.get("weaknesses", [])

        # Nothing measured → honest (zero objectives, not zero findings).
        if not objectives_eval:
            honest = (
                "Analyse terminée : aucun objectif n'a été mesuré ; "
                "aucune conclusion sur l'argumentation n'est émise."
            )
            # #346 — this one is reader-usable (it says the analysis measured
            # nothing, it does not rate the run), so it is not only in the
            # record.
            evaluation["reader_conclusion"] = honest
            return honest

        produced = sum(
            1 for v in objectives_eval.values() if v.get("success_rate", 0.0) > 0.0
        )
        total = len(objectives_eval)

        parts: List[str] = [
            f"{produced}/{total} objectif(s) opérationnel(s) productif(s)"
        ]
        # Cite the real objective descriptions that crossed a threshold.
        reader_parts: List[str] = []
        if weaknesses:
            clause = "faiblesses : " + " ; ".join(weaknesses[:3])
            parts.append(clause)
            reader_parts.append(clause)
        if strengths:
            clause = "points forts : " + " ; ".join(strengths[:3])
            parts.append(clause)
            reader_parts.append(clause)

        # Qualify the overall rate, anchored in the production count above
        # (not a detached adjective a starved-on-success run could earn).
        if overall_rate >= 0.7:
            parts.append("performance globale élevée")
        elif overall_rate >= 0.5:
            parts.append("performance globale satisfaisante avec marges")
        else:
            parts.append("difficultés significatives")

        # #346 — the conclusion above rates the RUN: « 2/2 objectif(s)
        # opérationnel(s) productif(s) », « performance globale élevée ». A
        # reader of the analysis cannot use a self-rating, and a judge credited
        # one. The measured strengths/weaknesses — which objective failed,
        # which succeeded — are content and stay in the reader's text; the
        # self-rating leaves it and stays in the run's record (this
        # ``conclusion``, the ``evaluation`` it is written next to, and the
        # state the run keeps). The empty string is a real answer, not a gap:
        # a run whose objectives all sit between the thresholds has nothing
        # about the document to tell the reader.
        evaluation["reader_conclusion"] = (
            "Analyse : " + ". ".join(reader_parts) + "." if reader_parts else ""
        )

        return "Analyse : " + ". ".join(parts) + "."

    def _log_decision(self, decision_type: str, description: str) -> None:
        decision = {
            "timestamp": datetime.now().isoformat(),
            "type": decision_type,
            "description": description,
        }
        self.state.log_strategic_decision(decision)
        self.logger.info(f"Décision Stratégique: {decision_type} - {description}")
