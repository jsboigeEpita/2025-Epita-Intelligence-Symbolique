"""Controls for the paired language-probe comparison."""

import copy

import pytest

from scripts.panel.compare_french_findings_4271 import EXPECTED, compare_runs


def make_run(head):
    return {
        "head": head,
        "model": "local-model",
        "endpoint": "local-endpoint",
        "utc": "2026-12-29T10:00:00+00:00",
        "records": [
            {
                "id": key,
                "passage": passage,
                "descent": {"fallacies": [{"taxonomy_pk": "node-a"}]},
            }
            for key, passage in EXPECTED.items()
        ],
    }


def test_counts_sets_and_keeps_unmeasured_in_denominator():
    old_a, old_b, new = make_run("base"), make_run("base"), make_run("candidate")
    old_b["records"][0]["descent"]["fallacies"] = []
    new["records"][1]["descent"]["fallacies"][0]["taxonomy_pk"] = "node-b"
    new["records"][2]["descent"]["descent_budget_exceeded"] = True
    result = compare_runs(old_a, old_b, new)
    assert (
        result["old_vs_old"]["agree"],
        result["old_vs_old"]["comparable"],
        result["old_vs_old"]["total"],
    ) == (9, 9, 10)
    assert (
        result["old_vs_new"]["agree"],
        result["old_vs_new"]["comparable"],
        result["old_vs_new"]["total"],
    ) == (8, 9, 10)
    assert result["old_vs_new"]["by_unit"]["fr_3"] is None


def test_changed_or_duplicate_units_are_rejected():
    old_a, old_b, new = make_run("base"), make_run("base"), make_run("candidate")
    new["records"][0]["passage"] = "different"
    with pytest.raises(ValueError, match="altered unit"):
        compare_runs(old_a, old_b, new)
    new = make_run("candidate")
    new["records"].append(copy.deepcopy(new["records"][0]))
    with pytest.raises(ValueError, match="duplicate"):
        compare_runs(old_a, old_b, new)


def test_rejects_mismatched_route_day_or_control_head():
    old_a, old_b, new = make_run("base"), make_run("base"), make_run("candidate")
    for key, value in (
        ("endpoint", "other"),
        ("utc", "2026-12-30T10:00:00Z"),
        ("head", "other"),
    ):
        changed = copy.deepcopy(old_b)
        changed[key] = value
        with pytest.raises(ValueError):
            compare_runs(old_a, changed, new)
