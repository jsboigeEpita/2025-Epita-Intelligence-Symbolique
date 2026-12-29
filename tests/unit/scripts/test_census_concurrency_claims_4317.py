"""#4317 — the guard: no test may claim a concurrency and prove none.

The census of the rule lives in ``scripts/ci/census_concurrency_claims.py``.
This guard reads it and fails when a row claims a concurrency and carries no
in-flight witness: the list cannot drift.
"""

from __future__ import annotations

import functools
import importlib.util
import sys
from pathlib import Path
from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parents[3]
CENSUS = REPO_ROOT / "scripts" / "ci" / "census_concurrency_claims.py"


@functools.lru_cache(maxsize=1)
def _census() -> ModuleType:
    """The census, read from its file.

    The module is read once: its walk of the tree is the expensive part, and
    the answer depends on nothing but the tree.
    """
    spec = importlib.util.spec_from_file_location(
        "census_concurrency_claims_4317", CENSUS
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_the_census_finds_no_concurrency_claim_without_a_witness() -> None:
    """No test claims a concurrency and proves nothing about it."""
    census = _census()
    rows = census.collect()
    assert (
        rows["unproven"] == []
    ), "a test claims a concurrency and proves nothing about it: " + "; ".join(
        f"{row.path}:{row.lineno} {row.name}" for row in rows["unproven"]
    )


def test_every_declared_exclusion_is_a_row_of_the_population() -> None:
    """The declared reasons stay attached to the rows they judge."""
    census = _census()
    rows = census.collect()
    population = {(row.path, row.name) for row in rows["judged"]}
    declared = {(path, name) for path, name, _reason in census.JUDGED_EXCLUSIONS}
    stale = declared - population
    assert stale == set(), (
        "a declared exclusion judges no row of the population any more "
        "— the rule no longer reads the word it was written for: "
        + "; ".join(f"{path}::{name}" for path, name in sorted(stale))
    )
    assert len(rows["judged"]) == len(census.JUDGED_EXCLUSIONS), (
        "a row of the population is judged without a declared reason, "
        "or by two declared reasons"
    )
