import json
import subprocess
import sys
from pathlib import Path

from scripts.panel import closing_reading_population_401 as exporter


def test_population_keeps_unfiltered_material():
    state = {
        "raw_text": "Source text.",
        "act1_framing": "First sentence. Second sentence.",
        "identified_fallacies": {"f1": {"justification": "A reason."}},
        "counter_arguments": [{"counter_content": "A counter."}],
    }
    result = exporter.population(state)
    assert result["source_text"] == state["raw_text"]
    assert "First sentence." in result["acts"]["act1_framing"]
    assert result["fallacies"] == [{"justification": "A reason."}]
    assert result["counter_arguments"] == state["counter_arguments"]


def test_refuses_tracked_location_and_missing_states(tmp_path):
    assert exporter.main([str(tmp_path), "--out", str(tmp_path / "out.json")]) == 2


def test_writes_once_under_results(tmp_path, monkeypatch):
    states = tmp_path / "states"
    states.mkdir()
    (states / "state_full_example.json").write_text(
        json.dumps({"raw_text": "Source.", "act2_narrative": "A sentence."}),
        encoding="utf-8",
    )
    results = tmp_path / "results"
    monkeypatch.setattr(exporter._common, "RESULTS_ROOT", results)
    monkeypatch.setattr(exporter._common, "ensure_gitignored", lambda _: None)
    out = results / "nested" / "population.json"
    renders = tmp_path / "renders"
    renders.mkdir()
    (renders / "example.txt").write_text("Rendered sentence.", encoding="utf-8")
    args = [str(states), "--renders", str(renders), "--out", str(out)]
    assert exporter.main(args) == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    doc = data["documents"]["s0"]
    assert doc["acts"]["act2_narrative"] == ["A sentence."]
    assert doc["complete_acts"]["act2_narrative"] == "A sentence."
    assert doc["judged_text"] == "Rendered sentence."
    assert doc["judged_sentences"] == ["Rendered sentence."]
    assert exporter.main(args) == 2


def test_missing_render_does_not_create_output(tmp_path, monkeypatch):
    states = tmp_path / "states"
    states.mkdir()
    (states / "state_full_example.json").write_text("{}", encoding="utf-8")
    results = tmp_path / "results"
    results.mkdir()
    monkeypatch.setattr(exporter._common, "RESULTS_ROOT", results)
    out = results / "population.json"
    assert (
        exporter.main([str(states), "--renders", str(tmp_path), "--out", str(out)]) == 2
    )
    assert not out.exists()


def test_empty_state_directory_is_not_a_measure(tmp_path, monkeypatch):
    monkeypatch.setattr(exporter._common, "RESULTS_ROOT", tmp_path)
    monkeypatch.setattr(exporter._common, "ensure_gitignored", lambda _: None)
    out = tmp_path / "population.json"
    assert exporter.main([str(tmp_path), "--out", str(out)]) == 2
    assert not out.exists()


def test_import_and_export_never_open_dotenv(tmp_path):
    states = tmp_path / "states"
    states.mkdir()
    (states / "state_full_example.json").write_text("{}", encoding="utf-8")
    script = r"""
import pathlib, sys
root, states, output = map(pathlib.Path, sys.argv[1:])
sys.path.insert(0, str(root))
def audit(event, args):
    if event == "open" and isinstance(args[0], (str, pathlib.Path)) and pathlib.Path(args[0]).name == ".env":
        raise RuntimeError("dotenv access forbidden")
sys.addaudithook(audit)
try:
    open(root / ".env")
except RuntimeError:
    pass
else:
    raise AssertionError("audit control failed")
from scripts.panel import closing_reading_population_401 as exporter
exporter._common.RESULTS_ROOT = output.parent
exporter._common.ensure_gitignored = lambda _: None
assert exporter.main([str(states), "--out", str(output)]) == 0
"""
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            script,
            str(exporter.ROOT),
            str(states),
            str(tmp_path / "out.json"),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
