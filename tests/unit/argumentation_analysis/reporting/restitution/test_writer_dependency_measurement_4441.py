"""Controls for the writer dependency trace, without recorded text."""

import sys

import pytest

from scripts.panel import measure_writer_dependencies_4441 as measure


def test_trace_detects_changed_module_and_restores_profile(monkeypatch):
    namespace = {}
    exec(
        compile(
            "def invoke():\n    return 'synthetic'\n",
            "/project/reporting/restitution/reference_map.py",
            "exec",
        ),
        namespace,
    )
    monkeypatch.setattr(
        measure, "writer_prompts", lambda state: [namespace["invoke"]()]
    )
    previous = sys.getprofile()
    count, calls = measure.trace_prompts({})
    assert count == 1
    assert calls == {"reference_map.py": 1}
    assert sys.getprofile() is previous


def test_trace_restores_profile_when_writer_fails(monkeypatch):
    def failed(state):
        raise ValueError("synthetic failure")

    monkeypatch.setattr(measure, "writer_prompts", failed)
    previous = sys.getprofile()
    with pytest.raises(ValueError):
        measure.trace_prompts({})
    assert sys.getprofile() is previous
