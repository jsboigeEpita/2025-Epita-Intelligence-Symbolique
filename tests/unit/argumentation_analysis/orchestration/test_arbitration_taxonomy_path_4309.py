"""Taxonomy node provenance survives arbitration and historical replay."""

from copy import deepcopy
from types import SimpleNamespace

from argumentation_analysis.orchestration.invoke_callables import (
    _invoke_dung_arbitration,
)
from argumentation_analysis.orchestration.state_writers import (
    _write_dung_arbitration_to_state,
)
from argumentation_analysis.reporting.restitution.native_dung import arbitration_note
from argumentation_analysis.utils import taxonomy_loader


async def test_phase_writer_and_note_preserve_disambiguating_path(monkeypatch):
    monkeypatch.setattr(
        taxonomy_loader,
        "taxonomy_definition",
        lambda name, path: {
            ("ad_hominem", "1.2"): "right definition",
            ("appeal_to_authority", "2.3"): "other definition",
        }.get((name, path), ""),
    )
    output = await _invoke_dung_arbitration(
        "",
        {
            "dung_arbitration": True,
            "phase_hierarchical_fallacy_output": {
                "per_argument_fallacies": [
                    {
                        "fallacy_type": "ad_hominem",
                        "target_argument": "arg_3",
                        "taxonomy_path": "1.2",
                        "confidence": 0.9,
                    },
                    {
                        "fallacy_type": "appeal_to_authority",
                        "target_argument": "arg_3",
                        "taxonomy_path": "2.3",
                        "confidence": 0.4,
                    },
                ]
            },
        },
    )
    captured = {}
    state = SimpleNamespace(
        add_dung_framework=lambda **kw: captured.update(kw),
        add_trace_entry=lambda **kw: None,
        identified_arguments={"arg_3": "Invented passage."},
        identified_fallacies={},
    )
    _write_dung_arbitration_to_state(output, state, {})
    state.dung_frameworks = {"f": captured}
    note = arbitration_note(state)
    assert "right definition (ad_hominem)" in note
    assert "other definition (appeal_to_authority)" in note
    assert "Consigne :" not in note
    assert "battement" not in note


def test_historical_path_requires_unique_name_and_unit(monkeypatch):
    monkeypatch.setattr(
        taxonomy_loader,
        "taxonomy_definition",
        lambda name, path: "right definition" if path == "1.2" else "",
    )
    provenance = [
        {"id": "a", "fallacy_type": "ambiguous", "target_argument": "arg_1"},
        {"id": "b", "fallacy_type": "other", "target_argument": "arg_1"},
    ]
    state = SimpleNamespace(
        dung_frameworks={
            "f": {
                "name": "dung_arbitration",
                "attacks": [["a", "b"]],
                "extensions": {
                    "enabled": True,
                    "surviving_ids": ["a", "b"],
                    "candidates_provenance": provenance,
                },
            }
        },
        identified_arguments={"arg_1": "Invented passage."},
        identified_fallacies={
            "f": {
                "type": "ambiguous",
                "target_argument_id": "arg_1",
                "taxonomy_path": "1.2",
            }
        },
    )
    assert "right definition (ambiguous)" in arbitration_note(state)
    state.identified_fallacies["duplicate"] = deepcopy(state.identified_fallacies["f"])
    assert "right definition (ambiguous)" not in arbitration_note(state)
