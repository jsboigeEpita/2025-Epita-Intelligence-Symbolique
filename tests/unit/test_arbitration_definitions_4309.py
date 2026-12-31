"""Controls for the offline arbitration-definition replay."""

from types import SimpleNamespace

import pytest

from scripts.panel.arbitration_definitions_4309 import measure


def test_counts_definitions_once_and_restores_loader():
    def definition(name, path=None):
        return {"A": "first definition", "B": "second definition"}.get(name, "")

    loader = SimpleNamespace(taxonomy_definition=definition)

    def render(state, *, decided_only):
        names = ["A", "B", "unknown"]
        values = [loader.taxonomy_definition(name) for name in names]
        text = " ".join(
            f"{name} ({value})" if value else name for name, value in zip(names, values)
        )
        return text + (
            " » résiste à « "
            if decided_only
            else " se contestent sur la même unité sans noms résolus"
        )

    result = measure([{}], render, loader)
    assert result["states"] == 1
    assert result["full"]["contests"] == 1
    assert result["full"]["resolved"] == 2
    assert result["full"]["unresolved"] == 1
    assert result["full"]["missing_rendered_definitions"] == 0
    assert result["full"]["notes_reporting_omissions"] == 1
    assert result["decided_only"]["contests"] == 1
    assert loader.taxonomy_definition is definition


def test_mutation_that_discards_definition_is_detected():
    loader = SimpleNamespace(taxonomy_definition=lambda name, path=None: "definition")

    def render(state, *, decided_only):
        loader.taxonomy_definition("A")
        return "A se contestent sur la même unité"

    result = measure([{}], render, loader)
    assert result["full"]["missing_rendered_definitions"] == 1


def test_empty_population_is_not_a_measure():
    with pytest.raises(ValueError):
        measure([], lambda *args: "", SimpleNamespace(taxonomy_definition=None))
