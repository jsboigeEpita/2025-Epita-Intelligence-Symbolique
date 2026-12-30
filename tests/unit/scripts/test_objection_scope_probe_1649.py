"""The probe is tested with a model double; no network or corpus is used."""

import json

import pytest

from scripts.panel import objection_scope_probe_1649 as probe


def test_verbatim_quotes_and_absence():
    text = "Une objection. Une réponse."
    raw = json.dumps(
        {
            "objections": [
                {
                    "objection_quote": "Une objection.",
                    "objection_target": "fait",
                    "reply_quote": None,
                    "reply_target": None,
                },
                {
                    "objection_quote": "inventée",
                    "objection_target": "fait",
                    "reply_quote": "absente",
                    "reply_target": "fait",
                },
            ]
        }
    )
    result = probe.checked_answer(raw, text)
    assert len(result["objections"]) == 1
    assert result["rejected_quotes"] == 2
    assert probe.checked_answer('{"objections": []}', text)["objections"] == []


def test_resume_and_model_refusal(tmp_path, monkeypatch):
    monkeypatch.setattr(probe, "RESULTS", tmp_path)
    calls = []

    def fake(model, prompt):
        calls.append((model, prompt))
        return model, '{"objections": []}'

    output = tmp_path / "run"
    probe.run_records({"control": "Texte"}, output, "expected", fake)
    probe.run_records({"control": "Texte"}, output, "expected", fake)
    assert len(calls) == 2
    assert (
        json.loads((output / "control_1.json").read_text(encoding="utf-8"))["status"]
        == "complete"
    )
    with pytest.raises(ValueError, match="different prompt"):
        probe.run_records({"control": "Autre texte"}, output, "expected", fake)
    with pytest.raises(ValueError, match="substituted"):
        probe.run_records(
            {"other": "Texte"}, output, "expected", lambda m, p: ("other-model", "{}")
        )
    assert (
        json.loads((output / "other_1.json").read_text(encoding="utf-8"))["status"]
        == "substituted_model"
    )
    with pytest.raises(ValueError, match="substituted"):
        probe.run_records({"other": "Texte"}, output, "expected", fake)


def test_route_prefix_is_accepted_for_the_requested_model(tmp_path, monkeypatch):
    monkeypatch.setattr(probe, "RESULTS", tmp_path)
    out = tmp_path / "run"
    probe.run_records(
        {"control": "Texte"},
        out,
        "vllm-myia@swift-1.5-27b",
        lambda m, p: ("swift-1.5-27b", '{"objections": []}'),
    )
    assert (
        json.loads((out / "control_1.json").read_text(encoding="utf-8"))["status"]
        == "complete"
    )


def test_other_served_model_is_refused_even_without_route_prefix(tmp_path, monkeypatch):
    monkeypatch.setattr(probe, "RESULTS", tmp_path)
    out = tmp_path / "run"
    with pytest.raises(ValueError, match="substituted"):
        probe.run_records(
            {"control": "Texte"},
            out,
            "vllm-myia@swift-1.5-27b",
            lambda m, p: ("other-model", '{"objections": []}'),
        )
    assert (
        json.loads((out / "control_1.json").read_text(encoding="utf-8"))["status"]
        == "substituted_model"
    )


def test_invalid_response_is_saved_and_not_silently_counted(tmp_path, monkeypatch):
    monkeypatch.setattr(probe, "RESULTS", tmp_path)
    out = tmp_path / "run"
    probe.run_records({"control": "Texte"}, out, "m", lambda m, p: (m, "not json"))
    assert (
        json.loads((out / "control_1.json").read_text(encoding="utf-8"))["status"]
        == "invalid_response"
    )


def test_refuses_output_outside_results(tmp_path, monkeypatch):
    monkeypatch.setattr(probe, "RESULTS", tmp_path / "results")
    with pytest.raises(ValueError, match="dedicated directory"):
        probe.output_directory(tmp_path / "elsewhere")
