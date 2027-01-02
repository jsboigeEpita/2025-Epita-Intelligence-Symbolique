import pytest
from pathlib import Path

# #4468: four of the six test files of this directory moved to
# tests/integration/services/, which the gate runs. Their conftest imports
# the two fixtures below from here — they are defined once, in the directory
# of the tests that stayed (the browser test and the port failover test).


@pytest.fixture
def webapp_config():
    """
    Fournit une configuration de webapp mockée pour les tests.
    Basé sur la structure de _get_default_config dans UnifiedWebOrchestrator.
    """
    return {
        "webapp": {"name": "Test Web App", "version": "0.1.0", "environment": "test"},
        "backend": {
            "enabled": True,
            # #1853: the archived Flask module exports app = None — the
            # deep-merge in _load_config let this entry override the
            # orchestrator's live default (api.main:app) for five months.
            "module": "api.main:app",
            "start_port": 8000,
            "fallback_ports": [8001, 8002],
            "timeout_seconds": 180,
            "health_endpoint": "/api/health",
        },
        "frontend": {
            "enabled": False,
            "path": "fake/frontend/path",
            "port": 3000,
            "start_command": "npm start",
            "timeout_seconds": 10,
        },
        "playwright": {"enabled": False},
        "logging": {"level": "DEBUG", "file": "logs/test_webapp.log"},
        "cleanup": {"auto_cleanup": False},
    }


@pytest.fixture
def test_config_path(tmp_path: Path) -> Path:
    """Crée un chemin vers un fichier de configuration temporaire."""
    return tmp_path / "test_config.yml"
