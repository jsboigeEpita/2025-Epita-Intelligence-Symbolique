"""The witness gate fails closed; no model is invoked by these tests."""

from copy import deepcopy

from scripts.panel.reason_witness_4272 import ORACLE, matches, prompt, score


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
    for key in ("N", "L", "X"):
        assert ORACLE[key]["targets"] == []


def test_gate_requires_five_correct_pairs():
    draws = [pair() for _ in range(5)]
    assert score(draws) == (5, True)
    assert score(draws[:4]) == (0, False)
    draws[2]["twin"]["C"]["targets"] = ["T"]
    assert score(draws) == (4, False)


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
