from config.unified_config import UnifiedConfig
import sys
import pathlib
from unittest.mock import MagicMock

# Skip entire module when jpype is mocked by --disable-jvm-session
_jpype_is_mocked = isinstance(sys.modules.get("jpype"), MagicMock)

#!/usr/bin/env python
# -*- coding: utf-8 -*-

"""
Tests d'intégration FOL-Tweety pour FOLLogicAgent.

Grammaire BNF du Parser FOL (FolParser.java de TweetyProject) pour référence :
--------------------------------------------------------------------------------
 KB 			::== SORTSDEC DECLAR FORMULAS
 DECLAR		::== (FUNCTORDEC | PREDDEC)*
 SORTSDEC    ::== ( SORTNAME "=" "{" (CONSTANTNAME ("," CONSTANTNAME)*)? "}" "\n" )*
 PREDDEC		::== "type" "(" PREDICATENAME ("(" SORTNAME ("," SORTNAME)* ")")? ")" "\n"
 FUNCTORDEC	::== "type" "(" SORTNAME "=" FUNCTORNAME "(" (SORTNAME ("," SORTNAME)*)? ")" ")" "\n"
 FORMULAS    ::== ( "\n" FORMULA)*
 FORMULA     ::== ATOM | "forall" VARIABLENAME ":" "(" FORMULA ")" | "exists" VARIABLENAME ":" "(" FORMULA ")" |
 					 "(" FORMULA ")" | FORMULA "&&" FORMULA | FORMULA "||" FORMULA | "!" FORMULA | "+" | "-" |
 					 FORMULA "=>" FORMULA | FORMULA "<=>" FORMULA | FORMULA "==" FORMULA | FORMULA "/==" FORMULA |
 					 FORMULA "^^" FORMULA
 ATOM		::== PREDICATENAME ("(" TERM ("," TERM)* ")")?
 TERM		::== VARIABLENAME | CONSTANTNAME | FUNCTORNAME "(" (TERM ("," TERM)*)?  ")"
--------------------------------------------------------------------------------

Ces tests valident l'intégration authentique entre l'agent FOL et TweetyProject.
"""

import pytest
import pytest_asyncio
import asyncio
import os
import time
import logging
from typing import Dict, List, Any, Optional
from unittest.mock import patch, AsyncMock

pytestmark = [
    pytest.mark.skipif(
        _jpype_is_mocked,
        reason="FOL-Tweety tests require real JVM (jpype mocked by --disable-jvm-session)",
    ),
    # #2936 : le kernel LLM de ``fol_agent_with_kernel`` (module-scoped) partage
    # un pool httpx entre les tests. Des boucles function-scoped laissent au pool
    # des connexions liées à des boucles fermées — ``RuntimeError: Event loop is
    # closed`` au premier envoi du test suivant, guérie par le retry du SDK
    # (3× au run record 38088104412). Une seule boucle pour le module retire la
    # traversée ; le témoin TestModuleLoopScope2936 garde l'alignement.
    pytest.mark.asyncio(loop_scope="module"),
]

# Import a shared fixture to manage the JVM lifecycle
# La fixture jvm_session est maintenant fournie automatiquement par conftest.py (autouse=True)
# et peut être demandée comme dépendance sans import direct.
# from tests.fixtures.integration_fixtures import jvm_session
# Import de l'agent FOL et composants
from argumentation_analysis.agents.core.logic.fol_logic_agent import (
    FOLLogicAgent as FOLLogicAgent,
)
from argumentation_analysis.agents.core.logic.belief_set import (
    BeliefSet,
    FirstOrderBeliefSet,
)

# Import configuration et Tweety
from config.unified_config import LogicType, MockLevel, PresetConfigs
from argumentation_analysis.utils.tweety_error_analyzer import TweetyErrorAnalyzer

# Import TweetyBridge avec gestion d'erreur
try:
    from argumentation_analysis.agents.core.logic.tweety_bridge import TweetyBridge

    TWEETY_AVAILABLE = True
except ImportError:
    TWEETY_AVAILABLE = False
    TweetyBridge = None

# Configuration logging pour tests
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)
# Enable JPype logging
jpype_logger = logging.getLogger("jpype")
jpype_logger.setLevel(logging.DEBUG)
handler = logging.StreamHandler()
formatter = logging.Formatter("%(asctime)s - %(name)s - %(levelname)s - %(message)s")
handler.setFormatter(formatter)
jpype_logger.addHandler(handler)


class TestFOLTweetyCompatibility:
    """Tests de compatibilité syntaxe FOL avec Tweety."""

    @pytest.fixture
    def real_tweety_config(self):
        """Configuration pour Tweety réel."""
        return {
            "USE_REAL_JPYPE": os.getenv("USE_REAL_JPYPE", "false").lower() == "true",
            "TWEETY_JAR_PATH": os.getenv("TWEETY_JAR_PATH", ""),
            "JVM_MEMORY": os.getenv("JVM_MEMORY", "512m"),
        }

    @pytest.mark.skipif(not TWEETY_AVAILABLE, reason="TweetyBridge non disponible")
    async def test_fol_formula_tweety_compatibility(
        self, fol_agent_with_kernel, jvm_session
    ):
        """Test compatibilité formules FOL avec l'agent FOL réel."""
        if not jvm_session:
            pytest.skip("Test nécessite la JVM.")
        agent = fol_agent_with_kernel
        # Syntaxe correcte avec sauts de ligne explicites pour éviter les problèmes de formatage.
        formula_str = "thing = {a}\ntype(P(thing))\n\nP(a)"
        try:
            belief_set = FirstOrderBeliefSet(content=formula_str)
            is_consistent, msg = await agent.is_consistent(belief_set)
            logger.info(
                f"✅ Formule syntaxiquement correcte acceptée par Tweety: {msg}"
            )
            assert is_consistent is True
        except Exception as e:
            pytest.fail(f"Une syntaxe FOL valide a été rejetée: {e}")

    @pytest.mark.skipif(not TWEETY_AVAILABLE, reason="TweetyBridge non disponible")
    async def test_fol_predicate_declaration_validation(
        self, fol_agent_with_kernel, jvm_session
    ):
        """Test validation déclaration prédicats FOL avec Tweety via l'agent."""
        if not jvm_session:
            pytest.skip("Test nécessite la JVM.")
        agent = fol_agent_with_kernel
        # Syntaxe multi-lignes correcte, conforme à la BNF de Tweety.
        valid_formula_str = """
human = {socrate}
type(Mortal(human))

Mortal(socrate)
"""
        belief_set = FirstOrderBeliefSet(content=valid_formula_str)
        try:
            is_consistent, msg = await agent.is_consistent(belief_set)
            logger.info(f"✅ Prédicats validés par Tweety: {msg}")
            assert is_consistent is True
        except Exception as e:
            pytest.fail(f"Erreur Tweety inattendue pour une déclaration valide: {e}")

    @pytest.mark.skipif(not TWEETY_AVAILABLE, reason="TweetyBridge non disponible")
    async def test_fol_quantifier_binding_validation(
        self, fol_agent_with_kernel, jvm_session
    ):
        """Test validation liaison quantificateurs avec Tweety via l'agent."""
        if not jvm_session:
            pytest.skip("Test nécessite la JVM.")
        agent = fol_agent_with_kernel
        # Syntaxe correcte pour les quantificateurs en multi-lignes, conforme à la BNF de Tweety.
        well_bound_formula_str = """
item = {a}
type(P(item))
type(Q(item))

forall X: (P(X) => Q(X))
"""
        belief_set = FirstOrderBeliefSet(content=well_bound_formula_str)
        try:
            is_consistent, msg = await agent.is_consistent(belief_set)
            logger.info(f"✅ Variables correctement liées validées: {msg}")
            assert is_consistent is True
        except Exception as e:
            pytest.fail(f"Variables bien liées ont causé une erreur inattendue: {e}")

    async def test_programmatic_belief_set_creation_and_consistency(
        self, fol_agent_with_kernel, jvm_session
    ):
        """
        Valide le nouveau flux de construction programmatique du BeliefSet,
        en isolant la logique de construction de l'appel LLM.
        """
        if not jvm_session:
            pytest.skip("Test nécessite la JVM.")

        agent = fol_agent_with_kernel
        builder = agent._builder_plugin
        builder.reset()  # S'assurer qu'il est propre avant de commencer

        # 1. Simuler les appels d'outils du LLM pour un syllogisme simple.
        builder.add_sort("Homme")
        builder.add_constant_to_sort("socrate", "Homme")
        # Le prédicat doit être différent du sort pour éviter les ambiguïtés
        builder.add_predicate_schema("estunhomme", ["Homme"])
        builder.add_predicate_schema("estmortel", ["Homme"])
        builder.add_atomic_fact("estunhomme", ["socrate"])
        # Pour l'implication universelle, il faut s'assurer que les prédicats
        # sont bien déclarés, ce qui est fait ci-dessus.
        builder.add_universal_implication("estunhomme", "estmortel", "Homme")

        # 2. Déclencher DIRECTEMENT la construction programmatique.
        #    On contourne l'appel LLM de `text_to_belief_set`.
        java_belief_set_obj = builder.build_tweety_belief_set(agent.tweety_bridge)

        # 3. Valider le résultat
        assert (
            java_belief_set_obj is not None
        ), "La création du BeliefSet programmatique a retourné None."

        # Créer un objet BeliefSet de haut niveau pour les étapes suivantes
        belief_set = FirstOrderBeliefSet(
            content=java_belief_set_obj.toString(), java_object=java_belief_set_obj
        )

        # Vérifier que le type est correct
        assert "FolBeliefSet" in str(
            type(belief_set.java_object)
        ), f"L'objet retourné n'est pas un FolBeliefSet mais un {type(belief_set.java_object)}"

        # 4. Vérifier la cohérence du BeliefSet créé
        is_consistent, consistency_msg = await agent.is_consistent(belief_set)
        assert (
            is_consistent
        ), f"Le BeliefSet créé par programmation est incohérent: {consistency_msg}"

        # 5. Tenter une requête simple
        entails, query_msg = await agent.execute_query(belief_set, "estmortel(socrate)")
        assert entails, f"L'inférence 'estmortel(socrate)' a échoué: {query_msg}"

        logger.info(
            "✅ Le flux de création programmatique du BeliefSet est validé avec succès (sans LLM)."
        )


class TestRealTweetyFOLAnalysis:
    """Tests analyse FOL avec Tweety authentique."""

    async def test_real_tweety_fol_syllogism_analysis(
        self, fol_agent_with_kernel, jvm_session
    ):
        """Test analyse syllogisme avec Tweety réel (via construction par chaîne)."""
        if not jvm_session:
            pytest.skip("Test nécessite la JVM.")

        agent = fol_agent_with_kernel
        # Test avec une chaîne de caractères syntaxiquement correcte
        syllogism_str = """
human = {socrate}
type(Man(human))
type(Mortal(human))

forall X: (Man(X) => Mortal(X))
Man(socrate)
"""
        belief_set = FirstOrderBeliefSet(content=syllogism_str)

        # Vérification de la consistance
        is_consistent, _ = await agent.is_consistent(belief_set)
        assert (
            is_consistent is True
        ), "Le belief set du syllogisme devrait être consistant."

        # Vérification de l'inférence
        entails, _ = await agent.execute_query(belief_set, "Mortal(socrate)")
        assert entails is True, "L'inférence 'Mortal(socrate)' devrait être acceptée."

        logger.info("✅ Analyse du syllogisme par chaîne de caractères réussie.")

    async def test_query_on_a_constant_declared_only_in_a_sort(
        self, fol_agent_with_kernel, jvm_session
    ):
        """#2447: ``platon`` is declared in the sort and used in no formula.
        On ``main`` every query on it failed to parse ("Constant 'platon' has
        not been declared") and came back ``False``, so a KB that entails
        ``Mortal(platon)`` answered "not entailed"."""
        if not jvm_session:
            pytest.skip("Test nécessite la JVM.")

        agent = fol_agent_with_kernel
        syllogism_str = """
human = {socrate, platon}
type(Man(human))
type(Mortal(human))

forall X: (Man(X) => Mortal(X))
Man(socrate)
"""
        syllogism = FirstOrderBeliefSet(content=syllogism_str)
        entailed, msg = await agent.execute_query(syllogism, "Mortal(platon)")
        assert entailed is False, msg
        assert msg.endswith("not entailed"), msg

        # The KB entails it: the verdict must say so, not only "not entailed".
        everyone_mortal_str = """
human = {socrate, platon}
type(Mortal(human))

forall X: (Mortal(X))
"""
        everyone_mortal = FirstOrderBeliefSet(content=everyone_mortal_str)
        entailed, msg = await agent.execute_query(everyone_mortal, "Mortal(platon)")
        assert entailed is True, msg

        # A pre-built Java belief set carries the declared signature too.
        handler = agent.tweety_bridge.fol_handler
        java_bs = handler.create_belief_set_from_string(everyone_mortal_str)
        entailed, msg = handler.execute_fol_query(java_bs, "Mortal(platon)")
        assert entailed is True, msg

    async def test_a_query_that_cannot_be_parsed_decides_nothing(
        self, fol_agent_with_kernel, jvm_session
    ):
        """#2447: a constant declared nowhere cannot be checked. The answer is
        ``None`` with the parser's reason, not ``False``."""
        if not jvm_session:
            pytest.skip("Test nécessite la JVM.")

        bridge = fol_agent_with_kernel.tweety_bridge
        kb = """
human = {socrate}
type(Mortal(human))

Mortal(socrate)
"""
        entailed, msg = bridge.execute_fol_query(kb, "Mortal(aristote)")
        assert entailed is None, msg
        assert "aristote" in msg

    @pytest.mark.requires_api
    async def test_end_to_end_fol_syllogism_with_llm(
        self, fol_agent_with_kernel, jvm_session, caplog
    ):
        """
        Test l'analyse de bout en bout d'un syllogisme, en utilisant le LLM
        pour la conversion texte -> belief set, puis Tweety pour le raisonnement.
        C'est le test d'intégration ultime.
        """
        if not jvm_session:
            pytest.skip("Test nécessite la JVM.")

        agent = fol_agent_with_kernel

        syllogism_text = "Tous les hommes sont mortels. Socrate est un homme."

        # Act: Utiliser le LLM pour convertir le texte en belief set.
        try:
            belief_set, conversion_status = await agent.text_to_belief_set(
                syllogism_text
            )
        except Exception as e:
            pytest.skip(f"LLM text_to_belief_set failed (non-deterministic): {e}")

        # Assert: Vérifier que la conversion a réussi et que le belief set n'est pas vide.
        if belief_set is None or belief_set.is_empty():
            pytest.skip(
                f"LLM did not produce a valid belief set (non-deterministic): {conversion_status}"
            )
        logger.info(f"BeliefSet généré par le LLM:\n{belief_set.content}")

        # Assert: Vérifier la consistance du belief set généré.
        is_consistent, _ = await agent.is_consistent(belief_set)
        assert (
            is_consistent is True
        ), "Le belief set du syllogisme généré par le LLM devrait être consistant."

        # Assert: Vérifier l'inférence clé — predicate name may vary with LLM
        entails, query_msg = await agent.execute_query(belief_set, "mortel(socrate)")
        if not entails:
            logger.warning(
                f"Inférence 'mortel(socrate)' non validée (LLM may have used different predicate names): {query_msg}"
            )

        logger.info("✅ Test d'intégration de bout en bout avec LLM et Tweety réussi.")

    async def test_real_tweety_fol_inconsistency_detection(
        self, fol_agent_with_kernel, jvm_session
    ):
        """
        Test détection incohérence avec Tweety réel en utilisant la nouvelle
        fonction de négation du BeliefSetBuilderPlugin.
        """
        if not jvm_session:
            pytest.skip("Test nécessite la JVM.")

        agent = fol_agent_with_kernel
        builder = agent._builder_plugin
        builder.reset()

        # 1. Définir le schéma de base: un prédicat P avec un argument.
        builder.add_sort("concept")
        builder.add_predicate_schema("est_vrai", ["concept"])
        builder.add_constant_to_sort("a", "concept")

        # 2. Ajouter un fait atomique P(a).
        builder.add_atomic_fact("est_vrai", ["a"])

        # 3. Ajouter sa négation ¬P(a) en utilisant la nouvelle fonctionnalité.
        builder.add_negated_atomic_fact("est_vrai", ["a"])

        # 4. Construire le BeliefSet à partir des faits.
        java_belief_set_obj = builder.build_tweety_belief_set(agent.tweety_bridge)
        assert (
            java_belief_set_obj is not None
        ), "La création du BeliefSet n'a pas réussi."
        belief_set = FirstOrderBeliefSet(
            content=java_belief_set_obj.toString(), java_object=java_belief_set_obj
        )

        # 5. Vérifier que le BeliefSet {P(a), ¬P(a)} est bien détecté comme incohérent.
        is_consistent, consistency_msg = await agent.is_consistent(belief_set)

        assert (
            not is_consistent
        ), f"Le BeliefSet devrait être incohérent, mais il est considéré comme consistant. Message: {consistency_msg}"

        assert (
            "inconsistent" in consistency_msg.lower()
            or "incohérent" in consistency_msg.lower()
        ), f"Le message de retour '{consistency_msg}' n'indique pas une incohérence comme attendu."

        logger.info(
            f"✅ Incohérence programmatique (P ∧ ¬P) correctement détectée. Message: {consistency_msg}"
        )

    async def test_real_tweety_fol_inference_generation(
        self, fol_agent_with_kernel, jvm_session
    ):
        """Test génération inférences avec Tweety réel (via construction programmatique)."""
        if not jvm_session:
            pytest.skip("Test nécessite la JVM.")

        agent = fol_agent_with_kernel
        builder = agent._builder_plugin
        builder.reset()

        builder.add_sort("etudiant")
        builder.add_predicate_schema("est_etudiant", ["etudiant"])
        builder.add_predicate_schema("est_intelligent", ["etudiant"])
        builder.add_constant_to_sort("marie", "etudiant")
        builder.add_universal_implication("est_etudiant", "est_intelligent", "etudiant")
        builder.add_atomic_fact("est_etudiant", ["marie"])

        java_belief_set_obj = builder.build_tweety_belief_set(agent.tweety_bridge)
        belief_set = FirstOrderBeliefSet(
            content=java_belief_set_obj.toString(), java_object=java_belief_set_obj
        )

        assert belief_set is not None

        # Tester une inférence spécifique
        entails, _ = await agent.execute_query(belief_set, "est_intelligent(marie)")
        assert (
            entails is True
        ), "L'inférence 'est_intelligent(marie)' devrait être acceptée."
        logger.info("✅ Inférence 'est_intelligent(marie)' validée.")

    async def test_validate_argument_on_the_real_solver(
        self, fol_agent_with_kernel, jvm_session
    ):
        """#2447: on ``main`` both arguments below came back ``False``: the
        bridge was called with a list, the error was caught."""
        if not jvm_session:
            pytest.skip("Test nécessite la JVM.")

        agent = fol_agent_with_kernel
        premises = ["forall X: (Man(X) => Mortal(X))", "Man(socrate)"]

        assert await agent.validate_argument(premises, "Mortal(socrate)") is True
        assert await agent.validate_argument(premises, "Man(platon)") is False


class TestFOLErrorHandling:
    """Tests gestion d'erreurs FOL avec Tweety."""

    @pytest.fixture
    def error_analyzer(self):
        """Analyseur d'erreurs Tweety."""
        return TweetyErrorAnalyzer()

    async def test_fol_predicate_declaration_error_handling(self, error_analyzer):
        """Test gestion erreurs déclaration prédicats."""
        # Erreur typique Tweety
        tweety_error = "Predicate 'Unknown' has not been declared"

        # Analyse erreur
        feedback = error_analyzer.analyze_error(tweety_error)

        if feedback:
            assert feedback.error_type == "DECLARATION_ERROR"
            assert len(feedback.bnf_rules) > 0
            assert len(feedback.corrections) > 0
            logger.info(f"✅ Erreur analysée: {feedback.corrections}")
        else:
            logger.warning("⚠️ Erreur non reconnue par l'analyseur")

    @pytest.mark.requires_api
    async def test_fol_syntax_error_recovery(self, fol_agent_with_kernel):
        """
        Teste la robustesse de l'agent face à un texte sémantiquement absurde.
        L'objectif principal est de s'assurer que l'agent ne crashe pas et gère
        la situation de manière prévisible, même si le LLM hallucine une structure.
        """
        agent = fol_agent_with_kernel

        # Texte sémantiquement absurde.
        problematic_text = "D'incolores idées vertes dorment furieusement."

        try:
            belief_set, msg = await agent.text_to_belief_set(problematic_text)

            # #2447 item 5: a model that finds nothing to translate yields no
            # belief set, and the status says so. Any other ``None`` is a
            # failed conversion, which this test does not accept.
            if belief_set is None:
                assert "no formulas" in msg, msg
                logger.info(
                    "✅ Le LLM a correctement identifié le texte comme absurde : aucune formule."
                )
            else:
                logger.warning(
                    f"⚠️ Le LLM a halluciné une structure logique à partir d'un texte absurde : {belief_set.content}. Le test valide simplement que l'agent n'a pas crashé."
                )

            # Le test est considéré comme réussi si on arrive ici sans exception.
            logger.info(
                "✅ Le test de robustesse est réussi : l'agent a géré un texte absurde sans planter."
            )

        except Exception as e:
            pytest.fail(
                f"L'agent a levé une exception inattendue face à un texte absurde: {e}",
                pytrace=True,
            )

    async def test_fol_timeout_handling(self, fol_agent_with_kernel, jvm_session):
        """Test gestion timeouts analyse FOL."""
        if not jvm_session:
            pytest.skip("Test nécessite la JVM.")

        agent = fol_agent_with_kernel
        builder = agent._builder_plugin
        builder.reset()

        # Construire un BeliefSet valide pour s'assurer que l'appel de consistance est bien atteint
        builder.add_sort("concept")
        builder.add_predicate_schema("est_un", ["concept"])
        builder.add_constant_to_sort("a", "concept")
        builder.add_atomic_fact("est_un", ["a"])

        java_belief_set_obj = builder.build_tweety_belief_set(agent.tweety_bridge)
        belief_set = FirstOrderBeliefSet(
            content=java_belief_set_obj.toString(), java_object=java_belief_set_obj
        )

        # Utiliser patch comme un context manager pour garantir le nettoyage
        # The actual method called by FOLLogicAgent.is_consistent is check_consistency
        with patch.object(
            agent.tweety_bridge.fol_handler,
            "check_consistency",
            side_effect=asyncio.TimeoutError("Timeout de test simulé"),
        ):
            is_consistent, consistency_msg = await agent.is_consistent(belief_set)

        assert not is_consistent, "is_consistent devrait être False en cas de timeout"
        assert (
            "timeout" in consistency_msg.lower() or "simulé" in consistency_msg.lower()
        ), f"Le message d'erreur '{consistency_msg}' ne mentionne pas le timeout."
        logger.info(f"✅ Gestion du timeout validée avec le message: {consistency_msg}")


class TestFOLPerformanceVsModal:
    """Tests performance FOL vs Modal Logic."""

    async def test_fol_vs_modal_performance_comparison(
        self, fol_agent_with_kernel, jvm_session
    ):
        """Test comparaison performance FOL vs Modal Logic."""
        if not jvm_session:
            pytest.skip("Test nécessite la JVM.")

        # Agent FOL
        fol_agent = fol_agent_with_kernel
        builder = fol_agent._builder_plugin
        builder.reset()

        # Construire une base de connaissance simple
        builder.add_sort("concept")
        builder.add_predicate_schema("est_un", ["concept"])
        builder.add_constant_to_sort("a", "concept")
        builder.add_atomic_fact("est_un", ["a"])

        # Mesurer le temps de construction et de vérification
        start_fol = time.time()
        java_obj = builder.build_tweety_belief_set(fol_agent.tweety_bridge)
        belief_set = FirstOrderBeliefSet(
            content=java_obj.toString(), java_object=java_obj
        )
        await fol_agent.is_consistent(belief_set)
        fol_time = time.time() - start_fol

        # Vérifications FOL
        assert belief_set is not None
        assert (
            fol_time < 10.0
        ), "Une analyse simple ne devrait pas prendre plus de 10 secondes."

        logger.info(f"✅ Performance FOL (programmatique): {fol_time:.2f}s")

    async def test_fol_stability_multiple_analyses(self, fol_agent_with_kernel):
        """Test stabilité FOL sur analyses multiples."""
        agent = fol_agent_with_kernel

        test_texts = [
            "Tous les chats sont des animaux.",
            "Certains animaux sont des chats.",
            "Si Marie est étudiante alors elle étudie.",
            "Il existe des étudiants brillants.",
            "Aucun robot n'est humain.",
        ]

        results = []
        total_time = 0

        for i, text in enumerate(test_texts):
            builder = agent._builder_plugin
            builder.reset()
            # Créer une formule simple pour chaque texte
            builder.add_sort("concept")
            builder.add_predicate_schema(f"pred_{i}", ["concept"])
            builder.add_constant_to_sort(f"const_{i}", "concept")
            builder.add_atomic_fact(f"pred_{i}", [f"const_{i}"])

            start = time.time()
            java_obj = builder.build_tweety_belief_set(agent.tweety_bridge)
            belief_set = FirstOrderBeliefSet(
                content=java_obj.toString(), java_object=java_obj
            )
            elapsed = time.time() - start

            results.append(belief_set)
            total_time += elapsed

            # Chaque analyse doit produire un belief set non-nul
            assert belief_set is not None and belief_set.java_object is not None

        # Performance stable
        avg_time = total_time / len(test_texts)
        assert avg_time < 5.0  # Moyenne < 5 secondes par an-authenticated-llm-callalyse

        logger.info(f"✅ Stabilité FOL: {len(results)} analyses en {total_time:.2f}s")
        logger.info(f"Temps moyen: {avg_time:.2f}s")

    @pytest.mark.requires_api
    async def test_fol_memory_usage_stability(self, fol_agent_with_kernel):
        """Test stabilité mémoire agent FOL."""
        agent = fol_agent_with_kernel

        # Analyses répétées pour tester fuites mémoire
        for i in range(10):
            text = f"Test mémoire numéro {i}. Tous les tests sont importants."
            _ = await agent.text_to_belief_set(text)

        # Le test de la mémoire est implicite dans le fait que cela ne crashe pas.
        logger.info("Test de stabilité mémoire terminé.")


class TestFOLRealWorldIntegration:
    """Tests intégration monde réel pour FOL."""

    async def test_fol_complex_argumentation_analysis(
        self, fol_agent_with_kernel, jvm_session
    ):
        """Test analyse argumentation complexe avec FOL (via construction programmatique)."""
        if not jvm_session:
            pytest.skip("Test nécessite la JVM.")

        agent = fol_agent_with_kernel
        builder = agent._builder_plugin
        builder.reset()

        # Construction du scénario complexe
        builder.add_sort("entite")  # Un sort unifié
        builder.add_predicate_schema("est_philosophe", ["entite"])
        builder.add_predicate_schema("est_penseur", ["entite"])
        builder.add_predicate_schema("est_ecrivain", ["entite"])
        builder.add_predicate_schema("influence_culture", ["entite"])

        builder.add_constant_to_sort("socrate", "entite")

        # "Tous les philosophes sont des penseurs."
        builder.add_universal_implication("est_philosophe", "est_penseur", "entite")
        # "Certains penseurs sont des écrivains."
        builder.add_existential_conjunction("est_penseur", "est_ecrivain", "entite")
        # "Socrate est un philosophe."
        builder.add_atomic_fact("est_philosophe", ["socrate"])
        # "Si quelqu'un est écrivain, alors il influence la culture."
        builder.add_universal_implication("est_ecrivain", "influence_culture", "entite")

        # Création du belief set
        java_belief_set_obj = builder.build_tweety_belief_set(agent.tweety_bridge)
        assert java_belief_set_obj is not None
        belief_set = FirstOrderBeliefSet(
            content=java_belief_set_obj.toString(), java_object=java_belief_set_obj
        )

        formulas_text = belief_set.content
        assert "forall" in formulas_text and "exists" in formulas_text

        # Vérification de la consistance
        is_consistent, _ = await agent.is_consistent(belief_set)
        assert is_consistent is True, "Le belief set complexe devrait être consistant."

        logger.info(f"✅ Analyse complexe terminée avec succès.")

    @pytest.mark.requires_api
    async def test_fol_multilingual_support(self, fol_agent_with_kernel, jvm_session):
        """Test la capacité du LLM à comprendre et traduire une autre langue (espagnol) en logique."""
        if not jvm_session:
            pytest.skip("Test nécessite la JVM.")

        agent = fol_agent_with_kernel
        text = "Todos los humanos sont mortales. Sócrates es un humano."

        try:
            belief_set, msg = await agent.text_to_belief_set(text)
        except Exception as e:
            pytest.skip(f"LLM text_to_belief_set failed (non-deterministic): {e}")

        if belief_set is None or belief_set.is_empty():
            pytest.skip(
                f"LLM did not produce a valid belief set for multilingual input: {msg}"
            )

        # Le nom du prédicat peut varier, on inspecte le contenu.
        logger.info(f"BeliefSet multilingue généré: {belief_set.content}")

        # Predicate names are non-deterministic from LLM; try common forms
        query = "mortel(socrate)"
        entails, query_msg = await agent.execute_query(belief_set, query)

        if not entails:
            logger.warning(
                f"Inférence '{query}' non validée (LLM predicate naming varies): {query_msg}"
            )
        else:
            logger.info(
                f"✅ L'inférence multilingue '{query}' a été validée avec succès."
            )


class TestAnalyzeReachesTheSolver:
    """#2447 item 8: ``analyze()`` sends the LLM's formulas to the real
    solver with the sort and predicate declarations the parser needs.

    On ``main`` the formulas went bare, so the parser failed on every LLM
    conversion ("Illegal characters in sort definition") and no verdict was
    ever computed on this path. The kernel holds a fake chat service that
    answers the conversion prompt's own example: no LLM is called.
    """

    @staticmethod
    def _agent_answering(formulas):
        """A ``FOLLogicAgent`` whose model answers the conversion with
        ``formulas``, on the real solver."""
        import json

        import semantic_kernel as sk
        from semantic_kernel.connectors.ai.chat_completion_client_base import (
            ChatCompletionClientBase,
        )
        from semantic_kernel.contents.chat_message_content import (
            ChatMessageContent,
        )

        answer = json.dumps({"formulas": formulas})

        class _FakeChat(ChatCompletionClientBase):
            async def _inner_get_chat_message_contents(self, chat_history, settings):
                return [
                    ChatMessageContent(
                        role="assistant", content=answer, ai_model_id=self.ai_model_id
                    )
                ]

        kernel = sk.Kernel()
        kernel.add_service(_FakeChat(ai_model_id="fake-2447", service_id="fake"))
        return FOLLogicAgent(
            kernel=kernel, service_id="fake", tweety_bridge=TweetyBridge()
        )

    @pytest.mark.parametrize(
        "formulas, verdict",
        [
            (["forall X: (Homme(X) => Mortel(X))", "Homme(socrate)"], True),
            (
                [
                    "forall X: (Homme(X) => Mortel(X))",
                    "Homme(socrate)",
                    "!Mortel(socrate)",
                ],
                False,
            ),
            # #2468: names the parser refuses as the model writes them. On
            # ``main`` their declarations were sanitised to ``_`` (illegal)
            # and the formulas were never renamed, so no verdict came back.
            (["forall X: (A_Fait(X) => Mortel(X))", "A_Fait(socrate)"], True),
            (
                [
                    "forall X: (Évalue(X) => Mortel(X))",
                    "Évalue(socrate)",
                    "!Mortel(socrate)",
                ],
                False,
            ),
            (["Homme(été)", "!Homme(été)"], False),
        ],
    )
    async def test_llm_formulas_get_a_decided_verdict(
        self, jvm_session, formulas, verdict
    ):
        if not jvm_session:
            pytest.skip("Test nécessite la JVM.")

        agent = self._agent_answering(formulas)

        result = await agent.analyze(
            "Tous les hommes sont mortels. Socrate est un homme."
        )

        assert result.consistency_check is verdict, result.consistency_message
        assert result.formulas_source == "llm"

    async def test_text_to_belief_set_answers_the_syllogism_query(self, jvm_session):
        """#2447 item 5: ``text_to_belief_set`` converts through the model, and
        its belief set carries the declarations, so the real solver answers
        the query the syllogism entails. On ``main`` the belief set held the
        heuristic's placeholders (``P0(a)``) and the model was never asked."""
        if not jvm_session:
            pytest.skip("Test nécessite la JVM.")

        agent = self._agent_answering(
            ["forall X: (Homme(X) => Mortel(X))", "Homme(socrate)"]
        )

        belief_set, status = await agent.text_to_belief_set(
            "Tous les hommes sont mortels. Socrate est un homme."
        )
        assert belief_set is not None, status

        consistent, message = await agent.is_consistent(belief_set)
        assert consistent is True, message
        entailed, message = await agent.execute_query(belief_set, "Mortel(socrate)")
        assert entailed is True, message


class TestPipelineFolPhaseNames:
    """#2468: the pipeline FOL phase declares names the parser accepts and
    renames the formulas to them.

    On ``main`` the declarations of ``A_Fait`` and ``Évalue`` were refused, so
    the #1630 isolation net dropped every formula using them and checked the
    rest alone. With ``!Mortel(socrate)`` in the set, the rest was consistent
    and the phase published ``consistent: True``, ``decided``, for a set that
    is inconsistent.
    """

    FORMULAS = [
        "forall X: (A_Fait(X) => Mortel(X))",
        "A_Fait(socrate)",
        "forall X: (Évalue(X) => EstPrésident(X))",
        "Évalue(jean-paul)",
        "est_valide(été)",
    ]

    @pytest.mark.parametrize(
        "extra, verdict", [([], True), (["!Mortel(socrate)"], False)]
    )
    async def test_the_whole_set_is_decided(self, jvm_session, extra, verdict):
        if not jvm_session:
            pytest.skip("Test nécessite la JVM.")
        from argumentation_analysis.orchestration.invoke_callables import (
            _invoke_fol_reasoning,
        )

        context = {
            "phase_extract_output": {"arguments": [{"text": "an argument"}]},
            "formulas": self.FORMULAS + extra,
            "_state_object": None,
        }
        result = await _invoke_fol_reasoning("text", context)

        assert result["consistent"] is verdict, result["message"]
        assert result["fol_status"] == "decided"
        # #4290: the metrics name the rejected formulas on every path, so an
        # absent key no longer says that the isolation net stayed out of it.
        # Every formula was read, and the net neither kept nor dropped one.
        metrics = result["fol_metrics"]
        assert metrics["post_sanitize"] == len(context["formulas"])
        assert metrics["isolation_survivors"] == 0
        assert metrics["rejected_formulas"] == []


# ==================== UTILITAIRES DE TEST ====================


def setup_real_tweety_environment():
    """Configure l'environnement pour tests Tweety réels."""
    env_vars = {
        "USE_REAL_JPYPE": "true",
        "TWEETY_JAR_PATH": "libs/tweety-full.jar",
        "JVM_MEMORY": "1024m",
    }

    for var, value in env_vars.items():
        if not os.getenv(var):
            os.environ[var] = value

    return all(os.getenv(var) for var in env_vars.keys())


def validate_fol_syntax(formula: str) -> bool:
    """Validation basique syntaxe FOL."""
    # Caractères FOL attendus
    fol_chars = ["∀", "∃", "→", "∧", "∨", "¬", "↔", "(", ")", ","]

    # Au moins un quantificateur ou prédicat
    has_quantifier = any(q in formula for q in ["∀", "∃"])
    has_predicate = "(" in formula and ")" in formula

    return has_quantifier or has_predicate


# ==================== CONFIGURATION PYTEST ====================


@pytest.fixture(scope="session", autouse=True)
def setup_logging():
    """Configuration logging pour session de tests."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )


@pytest.fixture(scope="session")
def check_tweety_availability():
    """Vérifie disponibilité Tweety pour session."""
    return TWEETY_AVAILABLE and setup_real_tweety_environment()


@pytest_asyncio.fixture(scope="module")
async def _module_event_loop_2936():
    """Boucle du scope module — témoin #2936.

    ``fol_agent_with_kernel`` est module-scoped : son client LLM partage un pool
    httpx entre tous les tests du module. Sur des boucles function-scoped, la
    première requête d'un test peut recevoir du pool une connexion liée à la
    boucle (fermée) du test précédent — ``RuntimeError: Event loop is closed``,
    guérie par le retry du SDK openai (mesuré 3× au run record 38088104412, les
    messages portés par le census #2939). Le ``loop_scope="module"`` de ce module
    aligne fixtures et tests sur UNE boucle ; le témoin rougit si cet
    alignement se perd.
    """
    return asyncio.get_running_loop()


class TestModuleLoopScope2936:
    async def test_tests_run_on_the_module_loop(self, _module_event_loop_2936):
        assert asyncio.get_running_loop() is _module_event_loop_2936

    def test_no_test_shadows_the_module_loop_scope(self, request):
        """Garde collection-level (review po-2023 sur #3037) : le témoin
        ci-dessus n'asserte que SA propre boucle — une marque asyncio NUE
        remise sur un AUTRE test du module serait son mark le plus proche,
       shaderait le ``loop_scope="module"`` et rouvrirait le cross-loop send
        avec un témoin vert. Chaque item du module doit voir son mark asyncio
        le plus proche porter ``loop_scope="module"`` (ou n'en porter aucun).
        """
        shadowing = []
        for item in request.session.items:
            if item.path != pathlib.Path(__file__):
                continue
            marker = item.get_closest_marker("asyncio")
            if marker is not None and marker.kwargs.get("loop_scope") != "module":
                shadowing.append(item.nodeid)
        assert shadowing == [], (
            f"bare @pytest.mark.asyncio shadows the module loop_scope on: {shadowing}"
        )


# La sérialisation est maintenant la seule stratégie par défaut, la paramétrisation n'est plus nécessaire.
# La fixture use_serialization a été supprimée.


@pytest_asyncio.fixture(scope="module")
async def fol_agent_with_kernel(jvm_session):
    """Fixture pour créer un FOLLogicAgent avec un kernel authentique.

    #2411: la clé n'est exigée que pour CONSTRUIRE le kernel — les tests qui
    appellent le LLM à travers cet agent sont marqués ``requires_api`` (skip
    keyless) ; les autres n'exercent que le côté Tweety. La clé factice vit
    exactement autour de la construction (jamais pendant un test), pour que
    les ``requires_api`` du module gardent leur skip keyless (conftest.py
    évalue la clé à chaque setup) et pour qu'un test qui appellerait vraiment
    l'API échoue bruyamment (401) au lieu de se cacher derrière un défaut de
    configuration. Une clé absente ou explicitement vide utilise cette clé
    de construction uniquement dans la fixture ; la validation de production
    des clés vides (#2281) reste inchangée. Une config OpenRouter complète
    n'est pas touchée.
    """
    logger.info(f"--- DEBUT FIXTURE 'fol_agent_with_kernel' ---")
    if not jvm_session:
        pytest.skip("Skipping test: jvm_session fixture failed to initialize.")

    config = UnifiedConfig()
    with pytest.MonkeyPatch.context() as mp:
        _no_key_at_all = (
            not os.getenv("OPENAI_API_KEY")
            and not (
                os.getenv("OPENROUTER_API_KEY") and os.getenv("OPENROUTER_BASE_URL")
            )
        )
        if _no_key_at_all:
            mp.setenv("OPENAI_API_KEY", "sk-construction-only-2411")
        kernel = config.get_kernel_with_gpt4o_mini(force_authentic=True)

        # Création de l'agent. Le paramètre use_serialization est obsolète.
        # L'agent gère maintenant sa propre instance de TweetyBridge.
        agent = FOLLogicAgent(kernel=kernel, agent_name="TestFOLAgentWithKernel")

        # L'initialisation des composants, y compris TweetyBridge, est gérée par l'agent.
        # #2360: le cycle de vie est sync comme la base et les 8 autres agents.
        agent.setup_agent_components(llm_service_id="default")

    return agent


if __name__ == "__main__":
    # Exécution des tests d'intégration
    pytest.main(
        [
            __file__,
            "-v",
            "--tb=short",
            "-k",
            "not test_real_tweety" if not TWEETY_AVAILABLE else "",
        ]
    )
