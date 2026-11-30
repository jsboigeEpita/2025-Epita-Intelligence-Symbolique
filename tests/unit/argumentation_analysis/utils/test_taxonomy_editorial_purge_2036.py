"""#2036 tranche 1 — raw editorial notes in ``nom_vulgarisé`` never reach a loaded taxonomy.

PK 41 and PK 992 of the vendored Argumentum fallacy taxonomy used to carry
raw editorial notes in ``nom_vulgarisé`` (verbatim upstream at c86b71ff: a
titling brainstorm « Je n'aime aucun des titres… » and a column-swap question
« ON INVERSERAIT PAS LE TEXT_FR… »). ``taxonomy_sophism_detector`` echoes
``nom_vulgarisé`` on every detection, so a detection of either node could
put the whole note in reader prose.

The vendored CSV stays a byte-faithful mirror of upstream (integrity guard
#1956): a purge lives in a code-level override applied at load, never in the
CSV.

#3764 (2026-11-30): upstream fixed both rows, and the re-pull took them in.
PK 41 is empty, PK 992 carries the plain name « Versatilité ». The override
table is therefore **empty** — keeping PK 992 would have erased a real name.
These tests now pin two things:

- the property that made the override necessary still holds on every loader
  that feeds a name-bearing surface (informal plugin dataframe, fallacy
  workflow navigator, benchmark runner) — because upstream says so, not
  because we purge;
- an entry put back in the table has to change a row, and may not blank a
  row upstream named (a dead or contradictory override reddens).
"""

from __future__ import annotations

import csv
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import semantic_kernel as sk

from argumentation_analysis.paths import DATA_DIR

REAL_CSV = Path(DATA_DIR) / "argumentum_fallacies_taxonomy.csv"

# The two raw editorial notes (upstream Argumentum content, not corpus
# text — quotable verbatim).
_NOTE_SIGNATURES = (
    "aucun des titres",
    "ON INVERSERAIT PAS LE TEXT_FR",
)


def _real_csv_rows() -> list:
    with open(REAL_CSV, "r", encoding="utf-8") as f:
        return list(csv.DictReader(f))


class TestUpstreamNowCarriesTheFix:
    """The reason the purge existed is gone at the source (#3764)."""

    def test_no_editorial_note_signature_anywhere_in_the_csv(self):
        rows = _real_csv_rows()
        by_pk = {r["PK"]: r for r in rows}
        assert by_pk["41"]["nom_vulgarisé"].strip() == "", by_pk["41"]["nom_vulgarisé"]
        assert by_pk["992"]["nom_vulgarisé"] == "Versatilité", by_pk["992"][
            "nom_vulgarisé"
        ]
        hits = [
            (r["PK"], sig)
            for r in rows
            for sig in _NOTE_SIGNATURES
            if sig in r["nom_vulgarisé"]
        ]
        assert hits == [], hits


def _stale_entries(table: dict, rows_by_pk: dict[str, dict[str, str]]) -> list[str]:
    """Why each entry of ``table`` must not be there, given the CSV rows.

    Empty when every entry is live: it addresses a row that exists, replaces
    an editorial note (not a name), and the CSV does not already hold the
    replacement.
    """
    findings = []
    for pk, overrides in table.items():
        row = rows_by_pk.get(str(pk))
        if row is None:
            findings.append(
                f"PK {pk} absent from the vendored CSV — the override is dead"
            )
            continue
        for field, replacement in overrides.items():
            current = row[field]
            if current == replacement:
                findings.append(
                    f"PK {pk} {field}: the CSV already holds {replacement!r} — upstream "
                    "absorbed this purge, retire the entry (#3764)"
                )
            elif replacement.strip() == "" and not any(
                sig in current for sig in _NOTE_SIGNATURES
            ):
                findings.append(
                    f"PK {pk} {field}: the CSV holds {current!r}, not an editorial note — "
                    "blanking it erases upstream content"
                )
    return findings


class TestOverrideTableIsAlive:
    """An entry that no longer changes a row, or that blanks a name upstream
    now gives, is the 'garde périmée' shape — it must fail loudly."""

    def test_table_is_empty(self):
        from argumentation_analysis.utils.taxonomy_local_overrides import (
            EDITORIAL_NOTE_PURGES,
        )

        assert EDITORIAL_NOTE_PURGES == {}

    def test_every_entry_is_live(self):
        from argumentation_analysis.utils.taxonomy_local_overrides import (
            EDITORIAL_NOTE_PURGES,
        )

        assert _stale_entries(EDITORIAL_NOTE_PURGES, _rows_by_pk()) == []

    @pytest.mark.parametrize(
        "entry, reason",
        [
            ({41: {"nom_vulgarisé": ""}}, "already holds"),  # upstream made it a no-op
            (
                {992: {"nom_vulgarisé": ""}},
                "erases upstream content",
            ),  # upstream named it
            ({999999: {"nom_vulgarisé": ""}}, "absent"),  # dead PK
        ],
    )
    def test_the_retired_rows_back_in_the_table_are_flagged(self, entry, reason):
        """Mutation control for ``test_every_entry_is_live``: the two rows
        #3764 retired, and a PK that does not exist, each redden it."""
        assert any(reason in f for f in _stale_entries(entry, _rows_by_pk())), entry

    def test_the_live_shape_is_not_flagged(self):
        """The shape the table exists for — a raw note, replaced by nothing —
        passes: the control above must not flag everything."""
        raw = "Je n’aime aucun des titres. Chercher vers…"
        assert (
            _stale_entries({41: {"nom_vulgarisé": ""}}, {"41": {"nom_vulgarisé": raw}})
            == []
        )


def _rows_by_pk() -> dict[str, dict[str, str]]:
    return {r["PK"]: r for r in _real_csv_rows()}


class TestInformalPluginDataframeIsPurged:
    def test_no_editorial_note_signature_in_the_column(self):
        from argumentation_analysis.agents.core.informal.informal_definitions import (
            InformalAnalysisPlugin,
        )

        plugin = InformalAnalysisPlugin(
            kernel=MagicMock(spec=sk.Kernel), taxonomy_file_path=str(REAL_CSV)
        )
        df = plugin._get_taxonomy_dataframe()

        assert "nom_vulgarisé" in df.columns
        for value in df["nom_vulgarisé"].fillna("").astype(str):
            for signature in _NOTE_SIGNATURES:
                assert signature not in value

    def test_pk992_keeps_the_name_upstream_gives(self):
        from argumentation_analysis.agents.core.informal.informal_definitions import (
            InformalAnalysisPlugin,
        )

        plugin = InformalAnalysisPlugin(
            kernel=MagicMock(spec=sk.Kernel), taxonomy_file_path=str(REAL_CSV)
        )
        df = plugin._get_taxonomy_dataframe()
        assert df.loc[992, "nom_vulgarisé"] == "Versatilité"


class TestFallacyWorkflowNavigatorIsPurged:
    @pytest.mark.parametrize("pk, expected", [("41", ""), ("992", "Versatilité")])
    def test_navigator_rows_carry_the_upstream_value(self, pk, expected):
        from argumentation_analysis.plugins.fallacy_workflow_plugin import (
            FallacyWorkflowPlugin,
        )

        plugin = FallacyWorkflowPlugin(
            master_kernel=sk.Kernel(),
            llm_service=MagicMock(),
            taxonomy_file_path=str(REAL_CSV),
        )
        node = plugin.taxonomy_navigator.get_node(pk)
        assert node is not None, f"PK {pk} missing from navigator"
        assert node.get("nom_vulgarisé", "") == expected


class TestBenchmarkRunnerIsPurged:
    @pytest.mark.parametrize("pk, expected", [("41", ""), ("992", "Versatilité")])
    def test_benchmark_rows_carry_the_upstream_value(self, pk, expected):
        from argumentation_analysis.evaluation.fallacy_benchmark import (
            FallacyBenchmarkRunner,
        )

        runner = FallacyBenchmarkRunner()
        node = runner.node_map.get(pk)
        assert node is not None, f"PK {pk} missing from benchmark rows"
        assert node.get("nom_vulgarisé", "") == expected
