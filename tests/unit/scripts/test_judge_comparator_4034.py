"""The standalone comparison refuses different zero-shot comparators."""

import asyncio
import json

import pytest

from scripts.dataset import judge_panel as jp


def _pass(path, name):
    path.mkdir()
    if name is not None:
        (path / "META.json").write_text(
            json.dumps({"zeroshot_prompt": {"name": name}}), encoding="utf-8"
        )
    return path


@pytest.mark.parametrize("mode", ["rerender", "consensus", "reverify"])
def test_cli_refuses_before_writing(tmp_path, mode):
    left = _pass(tmp_path / "left", "generic")
    right = _pass(tmp_path / "right", "briefed")
    out = tmp_path / "out" if mode == "consensus" else left
    args = ["--out-dir", str(out), "--compare-with", str(right)]
    if mode == "consensus":
        args += ["--consensus", str(left), str(left)]
    elif mode == "reverify":
        args += ["--reverify", "--reverify-output", str(tmp_path / "new")]
    else:
        args += ["--rerender"]
    with pytest.raises(SystemExit, match="different|one|ONE"):
        asyncio.run(jp.run(args, judge_call=None, document_loader=None))
    assert not (out / "STABILITY.md").exists()
    assert not (tmp_path / "new").exists()


@pytest.mark.parametrize(
    "left_name,right_name",
    [("generic", "generic"), (None, "generic"), ("briefed", "briefed")],
)
def test_equal_comparators_reach_stability(
    tmp_path, monkeypatch, left_name, right_name
):
    left = _pass(tmp_path / "left", left_name)
    right = _pass(tmp_path / "right", right_name)
    monkeypatch.setattr(jp, "rerender", lambda *_: ([], ""))
    monkeypatch.setattr(jp, "load_rows", lambda *_: [])
    monkeypatch.setattr(jp, "stability_outputs", lambda *_: {"STABILITY.md": "ok"})
    assert (
        asyncio.run(
            jp.run(
                ["--rerender", "--out-dir", str(left), "--compare-with", str(right)],
                judge_call=None,
            )
        )
        == 0
    )
    assert (left / "STABILITY.md").read_text(encoding="utf-8") == "ok"


def test_mutation_removing_guard_breaks_refusal_witness(tmp_path, monkeypatch):
    monkeypatch.setattr(jp, "_refuse_directory_comparator_mix", lambda *_: None)
    monkeypatch.setattr(jp, "rerender", lambda *_: ([], ""))
    monkeypatch.setattr(jp, "load_rows", lambda *_: [])
    monkeypatch.setattr(jp, "stability_outputs", lambda *_: {"STABILITY.md": "bad"})
    with pytest.raises(pytest.fail.Exception, match="DID NOT RAISE"):
        test_cli_refuses_before_writing(tmp_path, "rerender")


def test_direct_reverify_and_stability_refuse(tmp_path):
    left = _pass(tmp_path / "left", "generic")
    right = _pass(tmp_path / "right", "briefed")
    with pytest.raises(SystemExit, match="ONE comparator"):
        jp._write_stability(left, [], right, None)
    with pytest.raises(SystemExit, match="ONE comparator"):
        jp.reverify(left, {}, destination=tmp_path / "new", compare_with=right)
