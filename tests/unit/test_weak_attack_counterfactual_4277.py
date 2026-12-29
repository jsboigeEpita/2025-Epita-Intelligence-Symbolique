"""Offline controls for the preregistered weak-attack counterfactual."""

import io
import json
import tarfile

from scripts.panel import weak_attack_counterfactual_4277 as counter


def state(weight=0.3):
    return {
        "dung_frameworks": {
            "f": {
                "name": "weighted_grounded",
                "arguments": ["a", "b"],
                "attacks": [["a", "b"]],
                "formalism_specific": {
                    "attack_weights": [{"source": "a", "target": "b", "weight": weight}]
                },
            }
        }
    }


def test_weak_attack_changes_grounded_answer():
    assert counter.measure(state())["newly_accepted"] == 1
    assert counter.measure(state(0.5))["newly_accepted"] == 0
    assert counter.measure(state(0.9))["weak_attacks"] == 0


def test_missing_or_invalid_weights_are_unmeasurable():
    for value in (None, float("nan"), True, -0.1, 1.1):
        assert counter.measure(state(value))["measurable"] is False
    item = state()
    item["dung_frameworks"]["f"]["formalism_specific"]["attack_weights"] = []
    assert counter.measure(item)["measurable"] is False
    assert counter.measure({"dung_frameworks": {}})["measurable"] is False


def test_empty_edges_are_measurable_but_empty_nodes_are_not():
    graph = state()["dung_frameworks"]["f"]
    graph["attacks"] = []
    graph.pop("formalism_specific")
    assert counter.measure({"dung_frameworks": {"f": graph}})["newly_accepted"] == 0
    graph["arguments"] = []
    assert counter.measure({"dung_frameworks": {"f": graph}})["measurable"] is False


def test_archive_requires_all_ten_states(tmp_path, monkeypatch, capsys):
    path = tmp_path / "states.tgz"
    with tarfile.open(path, "w:gz") as archive:
        for i in range(10):
            contents = json.dumps(state() if i else {"dung_frameworks": {}}).encode()
            info = tarfile.TarInfo(f"c/states/state_{i}.json")
            info.size = len(contents)
            archive.addfile(info, io.BytesIO(contents))
    monkeypatch.setattr("sys.argv", ["counter", str(path)])
    assert counter.main() == 1
    result = json.loads(capsys.readouterr().out)
    assert result["state_count"] == 10
    assert result["measurable"] == 9
    assert result["newly_accepted"] is None


def test_complete_archive_and_duplicate_names(tmp_path, monkeypatch, capsys):
    path = tmp_path / "states.tgz"
    monkeypatch.setattr("sys.argv", ["counter", str(path)])
    for duplicate in (False, True):
        with tarfile.open(path, "w:gz") as archive:
            for i in range(10):
                contents = json.dumps(state()).encode()
                info = tarfile.TarInfo(
                    f"c/states/state_{0 if duplicate and i == 9 else i}.json"
                )
                info.size = len(contents)
                archive.addfile(info, io.BytesIO(contents))
        assert counter.main() == int(duplicate)
        result = json.loads(capsys.readouterr().out)
        assert result["complete"] is not duplicate
        assert result["newly_accepted"] == (None if duplicate else 10)
