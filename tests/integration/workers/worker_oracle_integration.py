# tests/integration/workers/worker_oracle_integration.py
"""
Worker pour les tests d'intégration du système Oracle complet.
"""

import sys

import pytest
import pytest_asyncio
import asyncio
import time

from typing import Dict, Any, List
from datetime import datetime

from semantic_kernel.kernel import Kernel
from config.unified_config import UnifiedConfig
from semantic_kernel.contents.chat_message_content import ChatMessageContent
from unittest.mock import patch, Mock

# Imports du système Oracle
from argumentation_analysis.orchestration.cluedo_extended_orchestrator import (
    CluedoExtendedOrchestrator,
    # run_cluedo_oracle_game
)
from argumentation_analysis.core.cluedo_oracle_state import CluedoOracleState
from argumentation_analysis.agents.core.oracle.cluedo_dataset import (
    CluedoDataset,
    RevealPolicy,
)
from argumentation_analysis.agents.core.oracle.permissions import (
    QueryType,
    PermissionManager,
)
from argumentation_analysis.agents.core.pm.sherlock_enquete_agent import (
    SherlockEnqueteAgent,
)
from argumentation_analysis.agents.core.logic.watson_logic_assistant import (
    WatsonLogicAssistant,
)
from argumentation_analysis.agents.core.oracle.moriarty_interrogator_agent import (
    MoriartyInterrogatorAgent,
)
from tests.unit.argumentation_analysis.orchestration.rendezvous import Rendezvous


async def _create_test_kernel():
    """Create the configured test kernel shared by all Oracle test classes."""
    return UnifiedConfig().get_kernel_with_gpt4o_mini()


@pytest.mark.integration
class TestOracleWorkflowIntegration:
    """Tests d'intégration pour le workflow Oracle complet."""

    @pytest.fixture
    async def mock_kernel(self):
        """Kernel Semantic Kernel mocké pour les tests d'intégration."""
        kernel = await _create_test_kernel()
        # Le kernel authentique est déjà configuré, pas besoin de .add_plugin ou .add_filter ici
        return kernel

    @pytest.fixture
    def integration_elements(self):
        """Éléments Cluedo simplifiés pour tests d'intégration rapides."""
        return {
            "suspects": ["Colonel Moutarde", "Professeur Violet", "Mademoiselle Rose"],
            "armes": ["Poignard", "Chandelier", "Revolver"],
            "lieux": ["Salon", "Cuisine", "Bureau"],
        }

    @pytest.fixture
    def oracle_orchestrator(self, mock_kernel):
        """Orchestrateur Oracle configuré pour les tests."""
        return CluedoExtendedOrchestrator(
            kernel=mock_kernel,
            settings=Mock(),
            max_turns=10,
            max_cycles=3,
            oracle_strategy="balanced",
        )

    @pytest.mark.asyncio
    async def test_complete_oracle_workflow_setup(
        self, oracle_orchestrator, integration_elements
    ):
        """Test la configuration complète du workflow Oracle."""
        # Configuration du workflow
        oracle_state = await oracle_orchestrator.setup_workflow(
            nom_enquete="Integration Test Case", elements_jeu=integration_elements
        )

        # Vérifications de base
        assert isinstance(oracle_state, CluedoOracleState)
        assert oracle_state.nom_enquete == "Integration Test Case"
        assert oracle_state.oracle_strategy == "balanced"

        # Vérification des agents créés
        assert oracle_orchestrator.sherlock_agent is not None
        assert oracle_orchestrator.watson_agent is not None
        assert oracle_orchestrator.moriarty_agent is not None

        # Vérification de l'orchestration de groupe
        assert oracle_orchestrator.orchestration is not None
        assert len(oracle_orchestrator.orchestration.active_agents) == 3

        # Vérification des noms d'agents
        agent_names = list(oracle_orchestrator.orchestration.active_agents)
        assert "Sherlock" in agent_names
        assert "Watson" in agent_names
        assert "Moriarty" in agent_names

    @pytest.mark.asyncio
    async def test_agent_communication_flow(
        self, oracle_orchestrator, integration_elements
    ):
        """Test le flux de communication entre les 3 agents."""
        # Configuration
        await oracle_orchestrator.setup_workflow(elements_jeu=integration_elements)

        messages = {
            "Sherlock": "Je commence l'investigation...",
            "Watson": "Analysons logiquement...",
            "Moriarty": "Je révèle que...",
        }
        for agent_name, content in messages.items():
            oracle_orchestrator.orchestration.add_message(agent_name, content)

        history = oracle_orchestrator.orchestration.conversation_history
        assert len(history) == 3
        assert {message["agent_id"] for message in history} == set(messages)

        summary = oracle_orchestrator.orchestration.get_conversation_summary()
        assert summary["total_messages"] == 3
        assert set(summary["active_agents"]) == set(messages)
        assert summary["agents_participation"] == {
            "Sherlock": 1,
            "Watson": 1,
            "Moriarty": 1,
        }

    @pytest.mark.asyncio
    async def test_oracle_permissions_integration(
        self, oracle_orchestrator, integration_elements
    ):
        """Test l'intégration du système de permissions Oracle."""
        oracle_state = await oracle_orchestrator.setup_workflow(
            elements_jeu=integration_elements
        )

        # Test des permissions pour différents agents
        permission_manager = oracle_state.dataset_access_manager.permission_manager

        # Sherlock devrait avoir accès aux requêtes de base
        sherlock_access = permission_manager.is_authorized(
            "Sherlock", QueryType.CARD_INQUIRY
        )
        assert isinstance(sherlock_access, bool)

        # Watson devrait avoir accès aux validations
        watson_access = permission_manager.is_authorized(
            "Watson", QueryType.SUGGESTION_VALIDATION
        )
        assert isinstance(watson_access, bool)

        # Moriarty devrait avoir des permissions spéciales
        moriarty_access = permission_manager.is_authorized(
            "Moriarty", QueryType.CARD_INQUIRY
        )
        assert isinstance(moriarty_access, bool)

    @pytest.mark.asyncio
    async def test_revelation_system_integration(
        self, oracle_orchestrator, integration_elements
    ):
        """Test l'intégration du système de révélations."""
        oracle_state = await oracle_orchestrator.setup_workflow(
            elements_jeu=integration_elements
        )

        # Simulation d'une révélation par Moriarty
        moriarty_cards = oracle_state.get_moriarty_cards()
        if moriarty_cards:
            test_card = moriarty_cards[0]

            # Test de révélation via l'Oracle
            revelation_result = await oracle_state.query_oracle(
                agent_name="Moriarty",
                query_type="card_inquiry",
                query_params={"card_name": test_card},
            )

            # Vérification que la révélation est enregistrée
            assert isinstance(revelation_result, object)  # OracleResponse

            # Vérification des métriques
            stats = oracle_state.get_oracle_statistics()
            assert stats["workflow_metrics"]["oracle_interactions"] >= 1

    def test_strategy_impact_on_workflow(self, mock_kernel, integration_elements):
        """Test l'impact des différentes stratégies sur le workflow."""
        strategies = ["cooperative", "competitive", "balanced", "progressive"]
        orchestrators = []

        for strategy in strategies:
            orchestrator = CluedoExtendedOrchestrator(
                kernel=mock_kernel,
                settings=Mock(),
                max_turns=5,
                max_cycles=2,
                oracle_strategy=strategy,
            )
            orchestrators.append(orchestrator)

        # Vérification que chaque orchestrateur a sa stratégie
        for i, strategy in enumerate(strategies):
            assert orchestrators[i].oracle_strategy == strategy

    @pytest.mark.asyncio
    async def test_termination_conditions(
        self, oracle_orchestrator, integration_elements
    ):
        """Test les conditions de terminaison du workflow Oracle."""
        oracle_state = await oracle_orchestrator.setup_workflow(
            elements_jeu=integration_elements
        )

        # Test de la stratégie de terminaison
        termination_strategy = oracle_orchestrator.termination_strategy

        # Simulation d'historique pour test de terminaison
        mock_agent = Mock()
        mock_agent.name = "TestAgent"
        mock_history = [
            ChatMessageContent(
                role="assistant", content="Test message", name="TestAgent"
            )
        ]

        # Test de terminaison par nombre de tours
        should_terminate = await termination_strategy.should_terminate(
            mock_agent, mock_history
        )
        assert isinstance(should_terminate, bool)

        # Test de résumé de terminaison
        summary = termination_strategy.get_termination_summary()
        assert isinstance(summary, dict)
        assert "turn_count" in summary
        assert "cycle_count" in summary


@pytest.mark.integration
class TestOraclePerformanceIntegration:
    """Tests de performance et métriques pour le système Oracle."""

    @pytest.fixture
    async def performance_kernel(self):
        """Kernel optimisé pour tests de performance."""
        kernel = await _create_test_kernel()
        return kernel

    @pytest.mark.asyncio
    async def test_oracle_query_performance(self, performance_kernel):
        """Test les performances des requêtes Oracle."""
        # Configuration rapide
        elements_jeu = {
            "suspects": ["Colonel Moutarde", "Professeur Violet"],
            "armes": ["Poignard", "Chandelier"],
            "lieux": ["Salon", "Cuisine"],
        }

        oracle_state = CluedoOracleState(
            nom_enquete_cluedo="Performance Test",
            elements_jeu_cluedo=elements_jeu,
            description_cas="Cas de test pour la performance des requêtes.",
            initial_context={"test_id": "performance_query"},
            oracle_strategy="balanced",
        )

        # Test de performance des requêtes multiples
        start_time = time.time()

        for i in range(5):
            result = await oracle_state.query_oracle(
                agent_name="TestAgent",
                query_type="game_state",
                query_params={"request": f"test_{i}"},
            )
            assert result is not None

        execution_time = time.time() - start_time

        # Vérification que les requêtes sont rapides (< 1 seconde pour 5 requêtes)
        assert execution_time < 1.0

        # Vérification des métriques
        stats = oracle_state.get_oracle_statistics()
        assert stats["workflow_metrics"]["oracle_interactions"] == 5

    @pytest.mark.asyncio
    async def test_concurrent_oracle_operations(self, performance_kernel):
        """Test les opérations Oracle concurrentes.

        #4314 — la concurrence se prouve par le POINT DE RENDEZ-VOUS, pas
        par une horloge : un mur dit « la machine était rapide », le
        rendez-vous dit « les requêtes ont volé ensemble ». Le mur était un
        plafond de 2 s qu'un run séquentiel passait aussi.

        Le rendez-vous se tient à l'intérieur de l'appel au dataset que
        l'Oracle attend : le témoin porte donc sur l'Oracle — un Oracle
        qui sérialiserait ses requêtes ne tiendrait pas la rencontre.
        """
        elements_jeu = {
            "suspects": ["Colonel Moutarde", "Professeur Violet"],
            "armes": ["Poignard", "Chandelier"],
            "lieux": ["Salon", "Cuisine"],
        }

        oracle_state = CluedoOracleState(
            nom_enquete_cluedo="Concurrency Test",
            elements_jeu_cluedo=elements_jeu,
            description_cas="Cas de test pour les opérations concurrentes.",
            initial_context={"test_id": "concurrency_test"},
            oracle_strategy="balanced",
        )

        # La promesse du test, c'est que les trois requêtes sont ENTRÉES
        # ENSEMBLE dans l'appel du dataset que l'Oracle attend : le point de
        # rendez-vous se tient à l'INTÉRIEUR de cet appel, donc un Oracle
        # qui sérialiserait ses requêtes (un verrou autour de l'appel au
        # dataset) ne tiendrait jamais la rencontre. Le rendez-vous est
        # dans l'Oracle, pas dans le test (#4314).
        parties = 3
        assert parties >= 2, (
            "une rencontre à une seule partie ne prouve rien — "
            "dites-le fort au lieu de passer"
        )
        meeting = Rendezvous(parties=parties, timeout=5.0)
        dataset = oracle_state.cluedo_dataset
        _process_query = dataset.process_query

        async def _dataset_call_at_the_meeting(*args: Any, **kwargs: Any) -> Any:
            try:
                await meeting.arrive()
            except asyncio.TimeoutError:
                # Une partie qui a abandonné, c'est le ROUGE, pas une
                # exception : le site avale un appel en échec, donc seul le
                # témoin peut dire si les requêtes volaient ensemble.
                pass
            return await _process_query(*args, **kwargs)

        setattr(dataset, "process_query", _dataset_call_at_the_meeting)

        # Lancement de requêtes concurrentes
        async def concurrent_query(agent_name, query_id):
            return await oracle_state.query_oracle(
                agent_name=agent_name,
                query_type="card_inquiry",
                query_params={"card_name": f"TestCard{query_id}"},
            )

        # Exécution concurrente
        tasks = [
            concurrent_query("Sherlock", 1),
            concurrent_query("Watson", 2),
            concurrent_query("Moriarty", 3),
        ]

        results = await asyncio.gather(*tasks)

        # Vérifications
        assert len(results) == 3
        for result in results:
            assert result is not None

        # Vérification que les requêtes ont bien volé ensemble
        assert meeting.held, (
            f"{parties} requêtes lancées ensemble doivent tenir une rencontre "
            "de 3 parties à l'intérieur de l'appel au dataset — elle n'a pas "
            "été tenue (une partie a abandonné), donc l'Oracle ne fait pas "
            "voler les requêtes ensemble (#4314)"
        )

        # Vérification de la cohérence de l'état
        stats = oracle_state.get_oracle_statistics()
        assert stats["workflow_metrics"]["oracle_interactions"] == 3

    def test_memory_usage_oracle_state(self, performance_kernel):
        """Test l'utilisation mémoire de l'état Oracle."""
        import sys

        # Mesure de la mémoire avant
        initial_size = sys.getsizeof({})

        # Création d'un état Oracle avec beaucoup de données
        elements_jeu = {
            "suspects": [f"Suspect{i}" for i in range(10)],
            "armes": [f"Arme{i}" for i in range(10)],
            "lieux": [f"Lieu{i}" for i in range(10)],
        }

        oracle_state = CluedoOracleState(
            nom_enquete_cluedo="Memory Test",
            elements_jeu_cluedo=elements_jeu,
            description_cas="Cas de test pour l'utilisation mémoire.",
            initial_context={"test_id": "memory_usage"},
            oracle_strategy="balanced",
        )

        # Simulation d'activité intensive
        for i in range(20):
            oracle_state.record_agent_turn(f"Agent{i%3}", "test", {"data": f"test_{i}"})

        # Mesure approximative de l'utilisation mémoire
        stats = oracle_state.get_oracle_statistics()

        # Vérification que les données sont bien organisées
        assert len(stats["agent_interactions"]["agents_active"]) <= 3  # Max 3 agents
        assert (
            len(oracle_state.recent_revelations) <= 10
        )  # Limite des révélations récentes


@pytest.mark.integration
class TestOracleErrorHandlingIntegration:
    """Tests de gestion d'erreurs dans l'intégration Oracle."""

    @pytest.fixture
    async def error_test_kernel(self):
        """Kernel pour tests d'erreurs."""
        return await _create_test_kernel()

    @pytest.mark.asyncio
    async def test_agent_failure_recovery(self, error_test_kernel):
        """Test la récupération en cas d'échec d'agent."""
        orchestrator = CluedoExtendedOrchestrator(
            kernel=error_test_kernel,  # pytest-asyncio injecte le résultat de la fixture, pas la coroutine
            settings=Mock(),
            max_turns=5,
            max_cycles=2,
            oracle_strategy="balanced",
        )

        # Configuration avec gestion d'erreur
        try:
            oracle_state = await orchestrator.setup_workflow()

            # The mock replaces the recovery boundary itself, so the injected
            # exception must remain observable rather than becoming a result.
            with patch.object(
                oracle_state, "query_oracle", side_effect=Exception("Agent error")
            ), pytest.raises(Exception, match="Agent error"):
                await oracle_state.query_oracle("FailingAgent", "test_query", {})

        except Exception as e:
            # Configuration failures remain distinct from the injected agent error.
            assert "kernel" in str(e).lower() or "service" in str(e).lower()

    @pytest.mark.asyncio
    async def test_dataset_connection_failure(self, error_test_kernel):
        """Test la gestion d'échec de connexion au dataset."""
        elements_jeu = {
            "suspects": ["Colonel Moutarde"],
            "armes": ["Poignard"],
            "lieux": ["Salon"],
        }

        oracle_state = CluedoOracleState(
            nom_enquete_cluedo="Error Test",
            elements_jeu_cluedo=elements_jeu,
            description_cas="Cas de test pour la gestion d'erreur.",
            initial_context={"test_id": "error_handling_dataset"},
            oracle_strategy="balanced",
        )

        # Simulation d'erreur de dataset
        with patch.object(
            oracle_state.cluedo_dataset,
            "process_query",
            side_effect=Exception("Dataset connection failed"),
        ):
            result = await oracle_state.query_oracle(
                agent_name="TestAgent", query_type="test_query", query_params={}
            )

            # L'erreur devrait être gérée
            assert hasattr(result, "success")
            if hasattr(result, "success"):
                assert result.success is False

    @pytest.mark.asyncio
    async def test_invalid_configuration_handling(self, error_test_kernel):
        """Test la gestion de configurations invalides."""
        # Test avec éléments de jeu invalides
        invalid_elements = {
            "suspects": [],  # Liste vide
            "armes": ["Poignard"],
            "lieux": ["Salon"],
        }

        # La création devrait soit échouer, soit se corriger automatiquement
        try:
            oracle_state = CluedoOracleState(
                nom_enquete_cluedo="Invalid Config Test",
                elements_jeu_cluedo=invalid_elements,
                description_cas="Cas de test pour configuration invalide.",
                initial_context={"test_id": "invalid_config"},
                oracle_strategy="invalid_strategy",  # Stratégie invalide
            )

            # Si la création réussit, vérifier les corrections automatiques
            if hasattr(oracle_state, "oracle_strategy"):
                # La stratégie devrait être corrigée ou avoir une valeur par défaut
                assert oracle_state.oracle_strategy in [
                    "cooperative",
                    "competitive",
                    "balanced",
                    "progressive",
                    "invalid_strategy",
                ]

        except (ValueError, TypeError, AttributeError) as e:
            # Les erreurs de validation sont acceptables
            assert len(str(e)) > 0


@pytest.mark.integration
@pytest.mark.slow
class TestOracleScalabilityIntegration:
    """Tests de scalabilité pour le système Oracle."""

    @pytest.mark.asyncio
    async def test_large_game_configuration(self):
        """Test avec une configuration de jeu importante."""
        # Configuration étendue
        large_elements = {
            "suspects": [f"Suspect{i}" for i in range(20)],
            "armes": [f"Arme{i}" for i in range(15)],
            "lieux": [f"Lieu{i}" for i in range(25)],
        }

        start_time = time.time()

        oracle_state = CluedoOracleState(
            nom_enquete_cluedo="Large Scale Test",
            elements_jeu_cluedo=large_elements,
            description_cas="Cas de test pour la scalabilité.",
            initial_context={"test_id": "scalability_large_game"},
            oracle_strategy="balanced",
        )

        setup_time = time.time() - start_time

        # La configuration ne devrait pas être trop lente
        assert setup_time < 5.0  # Moins de 5 secondes

        # Vérification que tous les éléments sont bien configurés
        solution = oracle_state.get_solution_secrete()
        assert solution["suspect"] in large_elements["suspects"]
        assert solution["arme"] in large_elements["armes"]
        assert solution["lieu"] in large_elements["lieux"]

        moriarty_cards = oracle_state.get_moriarty_cards()
        assert len(moriarty_cards) > 0
        assert len(moriarty_cards) < len(large_elements["suspects"]) + len(
            large_elements["armes"]
        ) + len(large_elements["lieux"])

    @pytest.mark.asyncio
    async def test_extended_workflow_simulation(self):
        """Test d'un workflow étendu avec nombreux tours."""
        elements_jeu = {
            "suspects": ["Colonel Moutarde", "Professeur Violet", "Mademoiselle Rose"],
            "armes": ["Poignard", "Chandelier", "Revolver"],
            "lieux": ["Salon", "Cuisine", "Bureau"],
        }

        oracle_state = CluedoOracleState(
            nom_enquete_cluedo="Extended Workflow Test",
            elements_jeu_cluedo=elements_jeu,
            description_cas="Cas de test pour workflow étendu.",
            initial_context={"test_id": "extended_workflow_sim"},
            oracle_strategy="progressive",
        )

        # Simulation de nombreux tours
        agents = ["Sherlock", "Watson", "Moriarty"]

        start_time = time.time()

        for turn in range(30):  # 30 tours (10 cycles de 3 agents)
            agent = agents[turn % 3]

            # Enregistrement du tour
            oracle_state.record_agent_turn(
                agent_name=agent,
                action_type="extended_test",
                action_details={"turn": turn, "agent": agent},
            )

            # Requête Oracle occasionnelle
            if turn % 3 == 0:  # Une requête tous les 3 tours
                await oracle_state.query_oracle(
                    agent_name=agent,
                    query_type="game_state",
                    query_params={"turn": turn},
                )

        execution_time = time.time() - start_time

        # Vérification des performances
        assert execution_time < 10.0  # Moins de 10 secondes pour 30 tours

        # Vérification des métriques finales
        stats = oracle_state.get_oracle_statistics()
        assert stats["agent_interactions"]["total_turns"] == 30
        assert (
            stats["workflow_metrics"]["oracle_interactions"] == 10
        )  # Une requête tous les 3 tours


if __name__ == "__main__":
    # Ce fichier était spawné par son lanceur SANS bloc __main__ : il
    # définissait 14 tests, n'en lançait aucun, et sortait 0 — le lanceur
    # concluait PASS sur zéro test exécuté.
    sys.exit(pytest.main([__file__, "-v"]))
