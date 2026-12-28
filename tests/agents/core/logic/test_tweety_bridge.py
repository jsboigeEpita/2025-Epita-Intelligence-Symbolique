# -*- coding: utf-8 -*-
# tests/agents/core/logic/test_tweety_bridge.py
"""
Tests unitaires pour la classe TweetyBridge.
"""

import sys
import os
from pathlib import Path
import unittest
from unittest.mock import MagicMock, patch, AsyncMock
import asyncio

# Ajout pour forcer la reconnaissance du package principal
current_script_path = Path(__file__).resolve()
project_root_for_test = current_script_path.parents[4]
sys.path.insert(0, str(project_root_for_test))

from argumentation_analysis.agents.core.logic.tweety_bridge import TweetyBridge
from argumentation_analysis.agents.core.logic.pl_handler import PLHandler
from argumentation_analysis.agents.core.logic.fol_handler import FOLHandler

# #4249: under --disable-jvm-session jpype is the conftest stand-in, which
# no longer reports a started JVM; the tests guarded below need a real one
# (#2482 idiom).
_jpype_is_mocked = isinstance(sys.modules.get("jpype"), MagicMock)


def test_setup_does_not_take_a_leftover_singleton():
    """#2664: a bridge that another test left in the singleton is not the one
    ``setUp`` hands over. Its handlers were built before this class's patches,
    so the handler mocks would never be called."""
    leftover = object.__new__(TweetyBridge)
    TweetyBridge._instance = leftover
    case = TestTweetyBridge("test_singleton_instance")
    case.setUp()
    try:
        assert case.bridge is not leftover
    finally:
        case.tearDown()


class TestTweetyBridge(unittest.TestCase):
    """Tests pour la classe TweetyBridge."""

    def setUp(self):
        """Initialisation avant chaque test."""
        # #2858 keeps this switch: it selects mock-vs-real for THIS file's
        # local runs only (the gate runs these 106 tests mocked, and the
        # real-Tweety instruments now ride the session JVM unconditionally —
        # see test_fb39_adversarial_verify.py / test_pl_handler_normalize.py).
        self.use_real_jpype = os.environ.get("USE_REAL_JPYPE") == "true"
        # #2664: the singleton may hold a bridge an earlier test left there,
        # with handlers built before the patches below.
        TweetyBridge._instance = None

        if self.use_real_jpype:
            self.bridge = TweetyBridge.get_instance()
            try:
                self.bridge.initialize_jvm()
            except Exception as e:
                self.fail(
                    f"L'initialisation de la JVM en condition réelle a échoué: {e}"
                )
        else:
            # Patcher entièrement TweetyInitializer pour éviter tout contact avec jpype
            # On retire spec=True car le patching de cette classe est problématique.
            # #2483: patched where the SUT resolves it. Since #1697,
            # ``TweetyBridge.__init__`` imports it lazily
            # (``from .tweety_initializer import TweetyInitializer``), so it is
            # never an attribute of ``tweety_bridge`` and the old target made
            # every test of this class fail in setUp.
            self.initializer_patcher = patch(
                "argumentation_analysis.agents.core.logic.tweety_initializer.TweetyInitializer"
            )
            self.mock_initializer_class = self.initializer_patcher.start()
            self.mock_initializer_instance = self.mock_initializer_class.return_value
            # Simuler une JVM prête
            self.mock_initializer_instance.is_jvm_ready.return_value = True

            # Patcher les classes Handler pour injecter des mocks
            # #2483: same, the properties import ``PLHandler`` / ``FOLHandler``
            # from their own modules at first access; the aliases
            # ``PropositionalLogicHandler`` / ``FirstOrderLogicHandler`` exist
            # only inside those properties.
            self.pl_handler_patcher = patch(
                "argumentation_analysis.agents.core.logic.pl_handler.PLHandler",
                autospec=True,
            )
            self.fol_handler_patcher = patch(
                "argumentation_analysis.agents.core.logic.fol_handler.FOLHandler",
                autospec=True,
            )
            self.mock_pl_handler_class = self.pl_handler_patcher.start()
            self.mock_fol_handler_class = self.fol_handler_patcher.start()

            self.mock_pl_handler_instance = self.mock_pl_handler_class.return_value
            self.mock_fol_handler_instance = self.mock_fol_handler_class.return_value

            self.bridge = TweetyBridge.get_instance()

    def tearDown(self):
        """Nettoyage après chaque test.

        #2858: the real branch never shuts the JVM down. JPype cannot restart
        a JVM in-process, so this call killed every later JVM test the moment
        real mode ran in the same session ("OSError: JVM cannot be restarted"
        — 30 failures). The session JVM belongs to pytest_sessionstart
        (tests/conftest.py) and dies with the process; the census guard
        tests/unit/test_session_jvm_shutdown_census_2858.py pins this.
        """
        if not self.use_real_jpype:
            patch.stopall()
        # Réinitialiser le singleton pour l'isolation des tests
        TweetyBridge._instance = None

    def test_singleton_instance(self):
        """Vérifie que get_instance retourne toujours la même instance."""
        instance1 = TweetyBridge.get_instance()
        instance2 = TweetyBridge.get_instance()
        self.assertIs(instance1, instance2)

    @unittest.skipIf(
        os.environ.get("USE_REAL_JPYPE") == "true",
        "Test pour environnement mocké uniquement",
    )
    def test_lazy_loading_of_handlers(self):
        """Vérifie que les handlers sont créés uniquement au premier accès."""
        # Au début, les handlers ne doivent pas être initialisés
        self.assertIsNone(self.bridge._pl_handler)
        self.assertIsNone(self.bridge._fol_handler)
        self.mock_pl_handler_class.assert_not_called()
        self.mock_fol_handler_class.assert_not_called()

        # Premier accès au pl_handler
        _ = self.bridge.pl_handler
        self.mock_pl_handler_class.assert_called_once_with(self.bridge._initializer)
        self.assertIsNotNone(self.bridge._pl_handler)

        # Premier accès au fol_handler
        # Premier accès au fol_handler
        _ = self.bridge.fol_handler
        self.mock_fol_handler_class.assert_called_once_with(self.bridge._initializer)
        self.assertIsNotNone(self.bridge._fol_handler)

    def test_pl_query_delegation(self):
        """Vérifie que pl_query délègue correctement l'appel au handler."""
        kb = "a"
        query = "b"
        if not self.use_real_jpype:
            self.bridge.pl_query(kb, query)
            self.mock_pl_handler_instance.pl_query.assert_called_once_with(kb, query)
        else:
            # En mode réel, on vérifie juste que ça ne crashe pas
            try:
                self.bridge.pl_query(kb, query)
            except Exception as e:
                self.fail(f"pl_query a levé une exception inattendue: {e}")

    def test_fol_query_delegation(self):
        """Vérifie que fol_query délègue correctement l'appel au handler."""
        query_str = "p(a)."
        if not self.use_real_jpype:
            belief_set_mock = MagicMock()

            # Appel via le handler mocké
            self.bridge.fol_handler.fol_query(belief_set_mock, query_str)

            # Vérifier que la méthode du handler est appelée correctement
            self.mock_fol_handler_instance.fol_query.assert_called_once_with(
                belief_set_mock, query_str
            )
        else:
            try:
                # #2860: the real FolParser wants the sort and type
                # declarations BEFORE bare predicates — the mock-era
                # "forall X: p(X)." dies with "Unrecognized formula type 'p'"
                # (measured). Same typed shape as the #2851 verifier's FOL
                # pair, measured to decide through this same handler.
                belief_set_obj = self.bridge.fol_handler.create_belief_set_from_string(
                    "Mortal = {socrate}\ntype(Human(Mortal))\nHuman(socrate)"
                )
                self.assertIsNotNone(belief_set_obj)
                self.bridge.fol_handler.fol_query(belief_set_obj, "Human(socrate)")
            except Exception as e:
                self.fail(f"fol_query a levé une exception inattendue: {e}")

    def test_pl_check_consistency_delegation(self):
        """PLHandler exposes the uniform check_consistency API (#1083).

        Regression guard: TweetyBridge.check_consistency(belief, "propositional")
        must dispatch to PLHandler.check_consistency. Before #1083, PLHandler only
        exposed pl_check_consistency/pl_check_consistency_sat, so the dispatch raised
        AttributeError on every formula -> the per-formula isolation loop in
        _invoke_propositional_logic collapsed to 0 survivors (PL=0).
        """
        belief_set = "p => q"
        if not self.use_real_jpype:
            self.mock_pl_handler_instance.check_consistency.return_value = (
                True,
                "consistent",
            )
            ok, msg = self.bridge.check_consistency(belief_set, "propositional")
            self.mock_pl_handler_instance.check_consistency.assert_called_once_with(
                belief_set
            )
            self.assertTrue(ok)
            self.assertEqual(msg, "consistent")
        else:
            # Real JVM: the textbook implication must parse and report consistent.
            ok, _msg = self.bridge.check_consistency(belief_set, "propositional")
            self.assertTrue(ok)

    def test_validate_pl_formula_delegation(self):
        """Vérifie que validate_pl_formula délègue correctement."""
        formula = "a => b"
        if not self.use_real_jpype:
            self.bridge.validate_pl_formula(formula)
            self.mock_pl_handler_instance.parse_pl_formula.assert_called_once_with(
                formula
            )
        else:
            self.assertTrue(self.bridge.validate_pl_formula(formula))
            # #2860: the mock-era expectation read "a ==> b" as invalid; the
            # real parser normalises the ASCII implication ("a ==> b" ->
            # "a => b") and accepts it — measured on the real stack. The
            # negative case is a formula that genuinely does not parse.
            self.assertTrue(self.bridge.validate_pl_formula("a ==> b"))
            self.assertFalse(self.bridge.validate_pl_formula("a =>"))

    def test_validate_fol_formula_delegation(self):
        """Vérifie que validate_fol_formula délègue correctement."""
        formula = "forall X : p(X)"
        if not self.use_real_jpype:
            self.bridge.fol_handler.validate_formula_with_signature(
                MagicMock(), formula
            )
            self.mock_fol_handler_instance.validate_formula_with_signature.assert_called_once()
        else:
            # #2860: a MagicMock where the real parser wants a FolSignature
            # ("No matching overloads found for ... setSignature(MagicMock)",
            # measured). The signature comes from production code: the belief
            # set built from a typed KB carries the real FolSignature of that
            # KB — no hand-built Java object, no mock in the real branch.
            signature = self.bridge.fol_handler.create_belief_set_from_string(
                "Mortal = {socrate}\ntype(Human(Mortal))\nHuman(socrate)"
            ).getSignature()
            self.assertTrue(
                self.bridge.fol_handler.validate_formula_with_signature(
                    signature, "Human(socrate)"
                )[0]
            )
            self.assertFalse(
                self.bridge.fol_handler.validate_formula_with_signature(
                    signature, "forall X p(X)"
                )[0]
            )

    def test_async_lock_singleton(self):
        """Vérifie que _get_async_lock retourne toujours la même instance."""
        lock1 = TweetyBridge._get_async_lock()
        lock2 = TweetyBridge._get_async_lock()
        self.assertIs(lock1, lock2)

    def test_async_lock_is_asyncio_lock(self):
        """Vérifie que _get_async_lock retourne un asyncio.Lock."""
        import asyncio

        lock = TweetyBridge._get_async_lock()
        self.assertIsInstance(lock, asyncio.Lock)


@unittest.skipIf(
    _jpype_is_mocked,
    "--disable-jvm-session: jpype is a mock, this test needs a real JVM",
)
class TestTweetyBridgeAsync(unittest.IsolatedAsyncioTestCase):
    """Tests async pour la classe TweetyBridge."""

    def setUp(self):
        """Initialisation avant chaque test."""
        # Reset async_lock for test isolation
        TweetyBridge._async_lock = None

    async def test_async_initialize_jvm_uses_async_lock(self):
        """Vérifie que async_initialize_jvm utilise l'async lock."""
        import asyncio

        # Create a spy to track lock acquisition
        acquired = []

        original_acquire = asyncio.Lock.acquire
        original_release = asyncio.Lock.release

        async def tracked_acquire(self):
            result = await original_acquire(self)
            acquired.append("acquired")
            return result

        def tracked_release(self):
            acquired.append("released")
            original_release(self)

        # Patch temporarily
        asyncio.Lock.acquire = tracked_acquire
        asyncio.Lock.release = tracked_release

        try:
            # Mock the sync initialize_jvm to avoid actual JVM startup
            with patch.object(TweetyBridge, "initialize_jvm") as mock_init:
                bridge = TweetyBridge.get_instance()
                await bridge.async_initialize_jvm()
                mock_init.assert_called_once()
                self.assertIn("acquired", acquired)
                self.assertIn("released", acquired)
        finally:
            asyncio.Lock.acquire = original_acquire
            asyncio.Lock.release = original_release

        # Reset singleton
        TweetyBridge._instance = None

    async def test_async_shutdown_jvm_uses_async_lock(self):
        """Vérifie que async_shutdown_jvm utilise l'async lock."""
        import asyncio

        acquired = []

        original_acquire = asyncio.Lock.acquire
        original_release = asyncio.Lock.release

        async def tracked_acquire(self):
            result = await original_acquire(self)
            acquired.append("acquired")
            return result

        def tracked_release(self):
            acquired.append("released")
            original_release(self)

        asyncio.Lock.acquire = tracked_acquire
        asyncio.Lock.release = tracked_release

        try:
            with patch.object(TweetyBridge, "shutdown_jvm") as mock_shutdown:
                bridge = TweetyBridge.get_instance()
                await bridge.async_shutdown_jvm()
                mock_shutdown.assert_called_once()
                self.assertIn("acquired", acquired)
                self.assertIn("released", acquired)
        finally:
            asyncio.Lock.acquire = original_acquire
            asyncio.Lock.release = original_release

        TweetyBridge._instance = None


if __name__ == "__main__":
    unittest.main()
