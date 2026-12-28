# -*- coding: utf-8 -*-
"""
Exemple de test utilisant la JVM réelle.
"""

import logging
import pytest
import jpype
import jpype.imports
import sys
from unittest.mock import MagicMock

# #4249: under --disable-jvm-session jpype is the conftest stand-in, which
# no longer reports a started JVM; the tests guarded below need a real one
# (#2482 idiom).
_jpype_is_mocked = isinstance(sys.modules.get("jpype"), MagicMock)

# Configuration du logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)

# La fixture locale 'simple_jvm_fixture' est supprimée pour éviter les conflits
# de démarrage de la JVM. Nous utilisons maintenant la fixture de session 'integration_jvm'.


# Le test est réactivé et utilise maintenant la fixture de session `jvm_session`
# définie dans le conftest.py principal pour garantir que la JVM est prête.
@pytest.mark.skipif(
    _jpype_is_mocked,
    reason="--disable-jvm-session: jpype is a mock, this test needs a real JVM",
)
def test_jvm_is_actually_started(jvm_session):
    """
    Teste si la JVM est bien démarrée en utilisant la fixture de session partagée.
    La fixture `jvm_session` garantit que l'initialisation a eu lieu.
    """
    # La fixture `jvm_session` ne retourne rien, on utilise directement le module jpype
    assert (
        jpype.isJVMStarted()
    ), "La JVM devrait être démarrée par la fixture de session `jvm_session`"
    logging.info(f"JVM Version from jpype: {jpype.getJVMVersion()}")


# On ne peut pas tester le chargement des JARs car on ne les met pas dans le classpath.
# On supprime donc le test `test_tweety_jars_loaded`.
