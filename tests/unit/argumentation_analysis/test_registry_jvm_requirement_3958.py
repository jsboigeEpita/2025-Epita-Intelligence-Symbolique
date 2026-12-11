"""The registry checks the live JVM state, not a stale provider."""

import pytest

from argumentation_analysis.core import jvm_setup
from argumentation_analysis.orchestration.registry_setup import setup_registry


@pytest.mark.parametrize("started", [False, True])
def test_tweety_requirement_tracks_live_jvm(monkeypatch, started):
    monkeypatch.setattr(jvm_setup, "is_jvm_started", lambda: started)
    registry = setup_registry(include_optional=True)
    registration = next(
        r for r in registry.get_all_registrations() if r.name == "delp_handler"
    )
    assert registration.requires == ["jvm"]
    assert "requires" not in registration.metadata
    assert registry.check_requirements(registration.name) == {"jvm": started}
    assert registry.can_satisfy(registration.name) is started


def test_asp_python_route_has_no_jvm_requirement():
    registry = setup_registry(include_optional=True)
    registration = next(
        r for r in registry.get_all_registrations() if r.name == "asp_reasoning_handler"
    )
    assert "jvm" not in registration.requires
    assert "requires" not in registration.metadata
