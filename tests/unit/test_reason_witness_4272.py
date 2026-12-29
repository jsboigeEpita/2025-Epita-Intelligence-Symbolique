"""The witness gate fails closed; no model is invoked by these tests."""

import json
from copy import deepcopy

from scripts.panel import reason_witness_4272 as witness

from scripts.panel.reason_witness_4272 import (
    ORACLE,
    STATEMENTS,
    link_metrics,
    matches,
    prompt,
    score,
)


def pair():
    full = deepcopy(ORACLE)
    twin = {key: value for key, value in deepcopy(ORACLE).items() if key != "A"}
    return {"full": full, "twin": twin}


def test_twin_removes_only_one_statement():
    full_lines = prompt(False).splitlines()
    twin_lines = prompt(True).splitlines()
    assert [line for line in full_lines if not line.startswith("A:")] == twin_lines
    assert ORACLE["A"]["targets"] == ORACLE["B"]["targets"] == ["T"]
    assert ORACLE["C"]["targets"] == ["B"]
    for key in ("N", "L", "I", "R", "X"):
        assert ORACLE[key]["targets"] == []
    assert list(STATEMENTS).index("T") - list(STATEMENTS).index("A") >= 5
    assert all(
        "for T" not in text and "for B" not in text for text in STATEMENTS.values()
    )


def test_gate_requires_five_correct_pairs():
    draws = [pair() for _ in range(5)]
    assert score(draws) == (5, True)
    assert score(draws[:4]) == (4, False)
    draws[2]["twin"]["C"]["targets"] = ["T"]
    assert score(draws) == (4, False)


def test_roles_do_not_decide_link_gate():
    draws = [pair() for _ in range(5)]
    draws[0]["full"]["I"]["role"] = "background"
    assert score(draws) == (5, True)
    assert link_metrics(draws[0]["full"], False)["roles_correct"] == 8
    draws[0]["full"]["I"]["targets"] = ["T"]
    assert score(draws) == (4, False)


def test_fenced_json_is_accepted():
    answer = pair()["full"]
    assert witness.parse_reply("```json\n" + json.dumps(answer) + "\n```") == answer


def test_missing_extra_or_duplicate_output_fails():
    answer = pair()["full"]
    assert matches(answer, False)
    answer["A"]["targets"] = ["T", "T"]
    assert not matches(answer, False)
    answer = pair()["full"]
    del answer["N"]
    assert not matches(answer, False)
    answer = pair()["full"]
    answer["N"]["extra"] = True
    assert not matches(answer, False)


def test_counts_found_invented_and_non_reasons_separately():
    answer = pair()["full"]
    answer["A"]["targets"] = []
    answer["I"]["targets"] = ["T"]
    answer["R"]["role"] = "reason"
    metrics = link_metrics(answer, False)
    assert metrics == {
        "links_found": 2,
        "links_expected": 3,
        "links_invented": 1,
        "links_missed": 1,
        "non_reasons_correct": 3,
        "non_reasons_total": 5,
        "roles_correct": 8,
        "roles_total": 9,
        "non_reason_links_invented": 1,
    }
    assert link_metrics({"N": {}}, False) is None
    assert link_metrics(pair()["twin"], True)["links_expected"] == 2


def test_cli_reports_each_draw_and_does_not_count_malformed_as_zero(
    tmp_path, monkeypatch, capsys
):
    draws = [pair() for _ in range(5)]
    draws[1]["full"] = {"invalid": {}}
    path = tmp_path / "draws.json"
    path.write_text(json.dumps(draws), encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["reason_witness_4272.py", "--score", str(path)])
    assert witness.main() == 1
    report = json.loads(capsys.readouterr().out)
    assert report["draw_count"] == 5
    assert report["paired_draws_passed"] == 4
    assert report["per_draw"][1]["full"] is None
    assert report["per_draw"][1]["twin"]["links_found"] == 2
