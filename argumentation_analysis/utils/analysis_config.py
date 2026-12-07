#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Pipeline d'Analyse Unifié
========================

Module réutilisable pour orchestrer les analyses rhétoriques avec :
- Support des deux modes : textes directs et textes chiffrés
- Pipeline parallélisé configurable
- Gestion des fallbacks automatiques
- Retry intelligent pour TweetyProject
- Validation d'authenticité intégrée

Utilisé par les scripts consolidés pour éviter la duplication.
"""

import asyncio
import logging
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Any, Optional, Union
from dataclasses import dataclass, field
from enum import Enum

from argumentation_analysis.config.settings import DEFAULT_CHAT_MODEL_ID
from argumentation_analysis.core.reading_window import selected_text

# The pipeline informal agent's text excerpt ("Limite pour
# performance", #2915).
_INFORMAL_ANALYSIS_WINDOW = 1000


class AuthenticAnalysisUnavailable(RuntimeError):
    """The authentic analysis cannot run: no API key, or a module failed to import.

    Retrying cannot supply either, so the retry loop does not retry it.
    """


class AnalysisMode(Enum):
    """Modes d'analyse disponibles."""

    FALLACIES = "fallacies"
    RHETORIC = "rhetoric"
    LOGIC = "logic"
    COHERENCE = "coherence"
    SEMANTIC = "semantic"
    UNIFIED = "unified"
    ADVANCED = "advanced"


class SourceType(Enum):
    """Types de sources d'entrée."""

    TEXT = "text"
    FILE = "file"
    ENCRYPTED = "encrypted"
    BATCH = "batch"
    CORPUS = "corpus"


@dataclass
class AnalysisConfig:
    """Configuration pour le pipeline d'analyse."""

    # Modes d'analyse
    analysis_modes: List[AnalysisMode] = field(
        default_factory=lambda: [AnalysisMode.UNIFIED]
    )

    # Configuration parallélisme
    enable_parallel: bool = True
    max_workers: int = 4
    batch_size: int = 10

    # Configuration retry
    retry_count: int = 3
    retry_delay: float = 1.0
    enable_fallback: bool = True

    # Configuration authenticité
    require_real_llm: bool = True
    require_real_tweety: bool = True
    mock_level: str = "none"

    # Configuration LLM
    llm_service: str = "openai"
    # The one pipeline default, by reference (#2377): the field used to carry a
    # retired id as its own copy.
    llm_model: str = DEFAULT_CHAT_MODEL_ID
    llm_temperature: float = 0.3
    llm_timeout: int = 60

    # Configuration sortie
    save_intermediate: bool = False
    detailed_logging: bool = True


@dataclass
class AnalysisResult:
    """Résultat d'une analyse."""

    id: str
    timestamp: datetime
    source_type: SourceType
    content_preview: str
    analysis_modes: List[str]
    results: Dict[str, Any]
    execution_time: float
    status: str
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


class UnifiedAnalysisPipeline:
    """Pipeline d'analyse unifié réutilisable."""

    def __init__(self, config: AnalysisConfig):
        self.config = config
        self.logger = logging.getLogger(f"{__name__}.UnifiedAnalysisPipeline")
        self.session_id = f"pipeline_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        self.results_cache = []

    async def analyze_text(
        self, text: str, source_type: SourceType = SourceType.TEXT
    ) -> AnalysisResult:
        """
        Analyse un texte unique.

        Args:
            text: Texte à analyser
            source_type: Type de source

        Returns:
            Résultat de l'analyse
        """
        start_time = time.time()
        analysis_id = f"analysis_{len(self.results_cache) + 1}"

        self.logger.info(f"[ANALYSE] Analyse {analysis_id}: {len(text)} caractères")

        result = AnalysisResult(
            id=analysis_id,
            timestamp=datetime.now(),
            source_type=source_type,
            content_preview=text[:200] + "..." if len(text) > 200 else text,
            analysis_modes=[mode.value for mode in self.config.analysis_modes],
            results={},
            execution_time=0.0,
            status="processing",
        )

        try:
            # Exécution des analyses selon les modes configurés
            for mode in self.config.analysis_modes:
                mode_result = await self._execute_analysis_mode(text, mode)
                result.results[mode.value] = mode_result

            # #2344: a keyword fallback is not an authentic analysis. The run
            # says so in its status and names each fallback and its cause.
            fallbacks = {
                name: mode_result.get("fallback_cause", "")
                for name, mode_result in result.results.items()
                if isinstance(mode_result, dict) and mode_result.get("fallback")
            }
            for name, cause in fallbacks.items():
                result.warnings.append(
                    f"{name} : analyse de repli, non authentique ({cause})"
                )
            result.status = "degraded" if fallbacks else "completed"
            result.execution_time = time.time() - start_time

            self.logger.info(
                f"[OK] Analyse {analysis_id} terminée en {result.execution_time:.2f}s"
            )

        except Exception as e:
            result.status = "error"
            result.errors.append(str(e))
            result.execution_time = time.time() - start_time

            self.logger.error(f"[ERREUR] Erreur analyse {analysis_id}: {e}")

        self.results_cache.append(result)
        return result

    async def analyze_batch(
        self, texts: List[str], source_type: SourceType = SourceType.BATCH
    ) -> List[AnalysisResult]:
        """
        Analyse un lot de textes.

        Args:
            texts: Liste des textes à analyser
            source_type: Type de source

        Returns:
            Liste des résultats d'analyse
        """
        self.logger.info(f"[BATCH] Analyse batch: {len(texts)} textes")

        if self.config.enable_parallel:
            return await self._analyze_batch_parallel(texts, source_type)
        else:
            return await self._analyze_batch_sequential(texts, source_type)

    async def analyze_corpus_data(
        self, corpus_data: Dict[str, Any]
    ) -> List[AnalysisResult]:
        """
        Analyse des données de corpus déchiffrées.

        Args:
            corpus_data: Données de corpus (résultat du déchiffrement)

        Returns:
            Liste des résultats d'analyse
        """
        self.logger.info("[CORPUS] Analyse de données de corpus")

        texts_to_analyze = []

        # Extraction des textes depuis les données de corpus
        for file_data in corpus_data.get("loaded_files", []):
            for definition in file_data.get("definitions", []):
                if "content" in definition and definition["content"]:
                    texts_to_analyze.append(definition["content"])

        if not texts_to_analyze:
            self.logger.warning("Aucun texte trouvé dans le corpus")
            return []

        return await self.analyze_batch(texts_to_analyze, SourceType.CORPUS)

    async def _execute_analysis_mode(
        self, text: str, mode: AnalysisMode
    ) -> Dict[str, Any]:
        """Exécute un mode d'analyse spécifique avec retry."""

        for attempt in range(self.config.retry_count):
            try:
                if self.config.require_real_llm:
                    return await self._real_llm_analysis(text, mode)
                else:
                    return await self._mock_analysis(text, mode)

            except Exception as e:
                retryable = not isinstance(e, AuthenticAnalysisUnavailable)
                if retryable and attempt < self.config.retry_count - 1:
                    delay = self.config.retry_delay * (2**attempt)
                    self.logger.warning(
                        f"[WARNING] Tentative {attempt + 1} échouée: {e}, retry dans {delay}s"
                    )
                    await asyncio.sleep(delay)
                    continue
                # #2344: the fallback is the one ``enable_fallback`` allows,
                # whatever the cause, and it carries that cause.
                if not self.config.enable_fallback:
                    raise
                cause = f"{type(e).__name__}: {e}"
                self.logger.warning(
                    f"[FALLBACK] Activation du fallback pour {mode.value} : {cause}"
                )
                return await self._fallback_analysis(text, mode, cause=cause)

    async def _real_llm_analysis(self, text: str, mode: AnalysisMode) -> Dict[str, Any]:
        """Analyse authentique via LLM."""
        try:
            # Import dynamique pour éviter les erreurs
            from config.unified_config import (
                UnifiedConfig,
                LogicType,
                MockLevel,
                AgentType,
            )
            from argumentation_analysis.agents.core.informal.informal_agent import (
                InformalAnalysisAgent,
            )
            import semantic_kernel as sk
            import os

            # Configuration selon le mode d'authenticité
            mock_level = (
                MockLevel.NONE
                if self.config.mock_level == "none"
                else MockLevel.MINIMAL
            )

            analysis_config = UnifiedConfig(
                logic_type=LogicType.PL,  # ← CHANGÉ: Propositional Logic sans Java
                agents=[
                    AgentType.INFORMAL,
                    AgentType.SYNTHESIS,
                ],  # ← CHANGÉ: Exclure FOL_LOGIC
                mock_level=mock_level,
                enable_jvm=False,  # ← CHANGÉ: Désactiver Java pour éviter les complications
                orchestration_type="unified",
            )

            from argumentation_analysis.core.llm_service import create_llm_service

            kernel = sk.Kernel()

            # #2711: the route (OpenAI, or OpenRouter when its toggle is set,
            # with the #1930 model substitution) is the factory's decision,
            # not a read of settings.openai here.
            try:
                llm_service = create_llm_service(
                    service_id="openai",
                    model_id=self.config.llm_model,
                    force_authentic=True,
                )
            except ValueError as e:
                raise AuthenticAnalysisUnavailable(
                    "aucune clé LLM configurée (OPENAI_API_KEY, ou "
                    "OPENROUTER_API_KEY + OPENROUTER_BASE_URL) : l'analyse "
                    f"authentique ne peut pas s'exécuter — {e}"
                ) from e
            kernel.add_service(llm_service)

            self.logger.info(
                f"[LLM] Service configuré avec modèle: {llm_service.ai_model_id}"
            )

            # Création et exécution de l'agent avec les bons paramètres
            agent = InformalAnalysisAgent(
                kernel=kernel, agent_name="PipelineInformalAgent"
            )

            # Setup avec un service LLM par défaut (méthode synchrone)
            agent.setup_agent_components(llm_service_id="openai")

            # Analyse selon le mode - utiliser la méthode appropriée
            # #1737: reading window instead of a fixed head slice
            analysis_result = await agent.analyze_text(
                selected_text(text, _INFORMAL_ANALYSIS_WINDOW, "analysis_informal")
            )  # Limite pour performance
            # #2485 : une analyse échouée n'est pas un résultat authentique. Elle
            # passe par le chemin d'échec du pipeline : retry, puis fallback
            # étiqueté, ou statut "error" avec sa cause.
            if analysis_result.get("error"):
                raise RuntimeError(
                    f"Analyse informelle en échec: {analysis_result['error']}"
                )

            return {
                "mode": mode.value,
                "result": analysis_result,
                "authentic": True,
                "model_used": llm_service.ai_model_id,
                "timestamp": datetime.now().isoformat(),
            }

        except ImportError as e:
            raise AuthenticAnalysisUnavailable(
                f"module de l'analyse authentique introuvable : {e}"
            ) from e

    async def _mock_analysis(self, text: str, mode: AnalysisMode) -> Dict[str, Any]:
        """Analyse simulée pour tests."""
        await asyncio.sleep(0.1)  # Simulation latence

        return {
            "mode": mode.value,
            "result": f"[MOCK] Analyse {mode.value} de {len(text)} caractères",
            "authentic": False,
            "model_used": "mock",
            "timestamp": datetime.now().isoformat(),
            "fallacies_detected": (
                ["mock_fallacy"] if mode == AnalysisMode.FALLACIES else []
            ),
            "confidence": 0.85,
        }

    async def _fallback_analysis(
        self, text: str, mode: AnalysisMode, *, cause: str
    ) -> Dict[str, Any]:
        """Analyse de fallback simplifiée, qui porte la cause du repli (#2344)."""
        await asyncio.sleep(0.05)

        # Analyse basique basée sur des mots-clés
        fallback_result = {
            "mode": mode.value,
            "result": f"Analyse fallback {mode.value}",
            "authentic": False,
            "fallback": True,
            "fallback_cause": cause,
            "timestamp": datetime.now().isoformat(),
        }

        if mode == AnalysisMode.FALLACIES:
            # Détection simple de sophismes par mots-clés
            fallacy_keywords = {
                "ad_hominem": ["attaque", "personne", "individu"],
                "strawman": ["extrême", "caricature", "déformer"],
                "slippery_slope": ["conséquence", "mènera", "finira"],
            }

            detected_fallacies = []
            for fallacy, keywords in fallacy_keywords.items():
                if any(keyword in text.lower() for keyword in keywords):
                    detected_fallacies.append(fallacy)

            fallback_result["fallacies_detected"] = detected_fallacies
            fallback_result["confidence"] = 0.6

        return fallback_result

    async def _analyze_batch_parallel(
        self, texts: List[str], source_type: SourceType
    ) -> List[AnalysisResult]:
        """Analyse en parallèle avec contrôle de concurrence."""
        semaphore = asyncio.Semaphore(self.config.max_workers)

        async def analyze_with_semaphore(text):
            async with semaphore:
                return await self.analyze_text(text, source_type)

        tasks = [analyze_with_semaphore(text) for text in texts]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        # Traitement des exceptions
        processed_results = []
        for i, result in enumerate(results):
            if isinstance(result, Exception):
                error_result = AnalysisResult(
                    id=f"batch_error_{i}",
                    timestamp=datetime.now(),
                    source_type=source_type,
                    content_preview=texts[i][:200] if i < len(texts) else "unknown",
                    analysis_modes=[],
                    results={},
                    execution_time=0.0,
                    status="error",
                    errors=[str(result)],
                )
                processed_results.append(error_result)
            else:
                processed_results.append(result)

        return processed_results

    async def _analyze_batch_sequential(
        self, texts: List[str], source_type: SourceType
    ) -> List[AnalysisResult]:
        """Analyse séquentielle avec progression."""
        results = []

        for i, text in enumerate(texts):
            self.logger.info(f"[DOC] Analyse {i+1}/{len(texts)}")
            try:
                result = await self.analyze_text(text, source_type)
                results.append(result)
            except Exception as e:
                error_result = AnalysisResult(
                    id=f"sequential_error_{i}",
                    timestamp=datetime.now(),
                    source_type=source_type,
                    content_preview=text[:200],
                    analysis_modes=[],
                    results={},
                    execution_time=0.0,
                    status="error",
                    errors=[str(e)],
                )
                results.append(error_result)

        return results

    def get_session_summary(self) -> Dict[str, Any]:
        """Retourne un résumé de la session d'analyse."""
        total_analyses = len(self.results_cache)
        successful_analyses = len(
            [r for r in self.results_cache if r.status == "completed"]
        )
        failed_analyses = len([r for r in self.results_cache if r.status == "error"])
        degraded_analyses = len(
            [r for r in self.results_cache if r.status == "degraded"]
        )

        total_time = sum(r.execution_time for r in self.results_cache)
        avg_time = total_time / total_analyses if total_analyses > 0 else 0

        return {
            "session_id": self.session_id,
            "total_analyses": total_analyses,
            "successful_analyses": successful_analyses,
            "failed_analyses": failed_analyses,
            "degraded_analyses": degraded_analyses,
            "success_rate": (
                successful_analyses / total_analyses if total_analyses > 0 else 0
            ),
            "total_execution_time": total_time,
            "average_execution_time": avg_time,
            "analysis_modes": [mode.value for mode in self.config.analysis_modes],
        }


# Factory function pour faciliter l'utilisation
def create_analysis_pipeline(
    analysis_modes: Optional[List[str]] = None,
    parallel_workers: int = 4,
    require_authentic: bool = True,
) -> UnifiedAnalysisPipeline:
    """Crée un pipeline d'analyse avec configuration simplifiée."""

    modes = []
    if analysis_modes:
        for mode_str in analysis_modes:
            try:
                modes.append(AnalysisMode(mode_str))
            except ValueError:
                # #2344: the caller's mode list is ours; a typo used to drop
                # the mode with a warning and run the others.
                valid = ", ".join(m.value for m in AnalysisMode)
                raise ValueError(
                    f"Mode d'analyse invalide : {mode_str!r} (modes valides : {valid})"
                ) from None

    if not modes:
        modes = [AnalysisMode.UNIFIED]

    config = AnalysisConfig(
        analysis_modes=modes,
        max_workers=parallel_workers,
        require_real_llm=require_authentic,
        require_real_tweety=require_authentic,
        mock_level="none" if require_authentic else "minimal",
    )

    return UnifiedAnalysisPipeline(config)
