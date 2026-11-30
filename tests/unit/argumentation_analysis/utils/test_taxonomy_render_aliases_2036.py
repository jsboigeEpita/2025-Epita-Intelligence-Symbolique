"""#2036 item 2 — attested display aliases for the broken-register node names.

Arbitration (issue #2036): option 3 (display-only alias) with the added
constraint that an alias must be *attested*, never *forged*. On the first
snapshot (upstream c86b71ff) four of the « sûrs » had an attested French
rendering. The re-pull of #3764 (upstream 32886e80) renamed three of them
upstream, which retired their aliases:

* PK 320 « Appel aux têtes blondes » → upstream now says « Pensez aux
  enfants » — the very term the alias held (a no-op if kept);
* PK 328 « Facteur beurk » → upstream now says « Sagesse du dégoût » — same;
* PK 1311 « Plus c'est gros, plus ça passe » → upstream now says « Grand
  mensonge », another attested rendering of « big lie », where our alias
  said « Gros mensonge »: kept, it would have shown the reader a name the
  taxonomy no longer has.

One alias remains:

* PK 449 « Un-peu-c'est-mieux-que-rien » → « Mieux vaut peu que rien »
  (attested French proverb, linternaute.fr/proverbe/2008 & dicocitations).

The alias is DISPLAY-ONLY: it applies where a node's name is resolved for a
reader or an LLM (detector state writes, benchmark name preference,
navigator prompt renders). The matching fields (``text_fr``,
``nom_vulgarisé``) stay byte-identical — the lexical matcher reads them, so
an alias in the loaded data would change what matches.
"""

from __future__ import annotations

import csv
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import semantic_kernel as sk

from argumentation_analysis.paths import DATA_DIR

REAL_CSV = Path(DATA_DIR) / "argumentum_fallacies_taxonomy.csv"

# PK -> the name upstream gives since #3764, for the three retired aliases.
_UPSTREAM_NAMES_OF_RETIRED = {
    320: "Pensez aux enfants",
    328: "Sagesse du dégoût",
    1311: "Grand mensonge",
}


def _real_csv_rows() -> list:
    with open(REAL_CSV, "r", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _real_detector():
    """A TaxonomySophismDetector wired to the REAL taxonomy dataframe.

    The detector news up its own InformalAnalysisPlugin (kernel-required);
    the factory path not passing a kernel is a pre-existing latent issue
    (#2041 sweep), so the test injects a real plugin built like production
    builds it — real CSV through the loader chain.
    """
    from argumentation_analysis.agents.core.informal import (
        taxonomy_sophism_detector as tsd,
    )
    from argumentation_analysis.agents.core.informal.informal_definitions import (
        InformalAnalysisPlugin,
    )

    real_plugin = InformalAnalysisPlugin(
        kernel=MagicMock(spec=sk.Kernel), taxonomy_file_path=str(REAL_CSV)
    )
    with patch.object(tsd, "InformalAnalysisPlugin", return_value=real_plugin):
        return tsd.TaxonomySophismDetector(taxonomy_file_path=str(REAL_CSV))


class TestAliasTableIsAliveAndSourced:
    """A dead alias (PK absent from the data) would be a silent no-op, and an
    unsourced alias would violate the arbitration — both must fail loudly."""

    def test_every_aliased_pk_exists_in_the_csv(self):
        from argumentation_analysis.utils.taxonomy_local_overrides import (
            RENDER_ALIASES,
        )

        rows = _real_csv_rows()
        present = {r["PK"] for r in rows}
        for pk in RENDER_ALIASES:
            assert str(pk) in present, (
                f"PK {pk} is aliased but absent from the vendored CSV — "
                "the alias is dead"
            )

    def test_every_alias_has_a_cited_source(self):
        from argumentation_analysis.utils.taxonomy_local_overrides import (
            RENDER_ALIASES,
            RENDER_ALIAS_SOURCES,
        )

        assert set(RENDER_ALIAS_SOURCES) == set(RENDER_ALIASES), (
            "RENDER_ALIAS_SOURCES must cite a source for exactly the "
            "aliased PKs — an alias without a source is a forged name"
        )
        for pk, source in RENDER_ALIAS_SOURCES.items():
            assert (
                isinstance(source, str) and source.strip()
            ), f"PK {pk} alias carries an empty source citation"

    def test_alias_actually_renames_something(self):
        from argumentation_analysis.utils.taxonomy_local_overrides import (
            RENDER_ALIASES,
        )

        rows = {r["PK"]: r for r in _real_csv_rows()}
        for pk, alias in RENDER_ALIASES.items():
            current = rows[str(pk)]["text_fr"]
            assert alias.strip() != current.strip(), (
                f"PK {pk} alias {alias!r} equals the current text_fr — "
                "a no-op entry rots in the table (#3764)"
            )

    def test_the_three_retired_aliases_stay_retired(self):
        """#3764: upstream renamed these rows to a register-correct name.
        An alias put back on one of them contradicts the taxonomy."""
        from argumentation_analysis.utils.taxonomy_local_overrides import (
            RENDER_ALIASES,
        )

        rows = {r["PK"]: r for r in _real_csv_rows()}
        for pk, upstream_name in _UPSTREAM_NAMES_OF_RETIRED.items():
            assert (
                rows[str(pk)]["text_fr"] == upstream_name
            ), f"PK {pk}: upstream renamed this row again — re-check its alias"
            assert pk not in RENDER_ALIASES, (
                f"PK {pk} is named « {upstream_name} » upstream since #3764: "
                "an alias here shows the reader a name the taxonomy does not have"
            )


class TestDetectorWritesAliasedName:
    """The detector's state/pattern writes carry the attested alias as the
    node's display name, while the identity fields stay canonical."""

    def test_pattern_search_of_pk449_carries_the_alias(self):
        detector = _real_detector()
        hits = detector.search_sophisms_by_pattern("mieux-que-rien")
        hit = next(h for h in hits if h["taxonomy_key"] == 449)
        assert (
            hit["nom_vulgarise"] == "Mieux vaut peu que rien"
        ), f"PK 449 pattern hit must carry the alias, got {hit['nom_vulgarise']!r}"
        assert hit["description"] == "Un-peu-c’est-mieux-que-rien"

    def test_lexical_detection_path_carries_the_alias(self):
        """Wiring witness for the lexical path, on a synthetic row.

        The real PK 449 cannot be reached by the lexical matcher: its
        ``text_fr`` is one hyphenated word (0.1, under the 0.3 bar) and its
        ``nom_vulgarisé`` is empty. Before #3764 this was witnessed on real
        data through PK 320; upstream renamed that row, so the one-row
        dataframe below stands in for it and only proves the call is wired.
        """
        detector = _real_detector()
        # The real dataframe, one cell changed: PK 449's text_fr becomes three
        # >4-char words no other row holds, so the lexical bar (3 x 0.1) is
        # met by this row alone. Everything else (the enrichment walks the
        # real tree) stays as loaded.
        words = "xzqwv plmkj hgfdc"
        frame = detector._get_taxonomy_df().copy()
        assert not frame["text_fr"].fillna("").str.contains("xzqwv").any()
        frame.loc[449, "text_fr"] = words
        with patch.object(detector, "_get_taxonomy_df", return_value=frame):
            detections = detector.detect_sophisms_from_taxonomy(words, max_sophisms=50)
        hit = next(d for d in detections if d["taxonomy_key"] == 449)
        assert hit["nom_vulgarise"] == "Mieux vaut peu que rien"
        assert hit["description"] == words

    def test_non_aliased_detection_is_passthrough(self):
        detector = _real_detector()
        # A borderline node (PK 885 « Prêcher le faux pour savoir le vrai »)
        # is deliberately NOT aliased — its detection must echo the CSV value.
        hits = detector.search_sophisms_by_pattern("prêcher le faux")
        hit = next(h for h in hits if h["taxonomy_key"] == 885)
        value = hit["nom_vulgarise"]
        # empty upstream (pandas NaN through the DF path), stays unaliased
        assert value == "" or value != value


class TestBenchmarkNamePreference:
    """The benchmark resolves the reader-facing name of a node (the R924
    leak surface) — the alias must win over the text_fr preference."""

    def test_display_name_of_pk449_is_the_alias(self):
        from argumentation_analysis.evaluation.fallacy_benchmark import (
            FallacyBenchmarkRunner,
            _display_name,
        )

        runner = FallacyBenchmarkRunner()
        node = runner.node_map["449"]
        assert _display_name(node) == "Mieux vaut peu que rien"

    def test_display_name_of_non_aliased_node_is_text_fr(self):
        from argumentation_analysis.evaluation.fallacy_benchmark import (
            FallacyBenchmarkRunner,
            _display_name,
        )

        runner = FallacyBenchmarkRunner()
        node = runner.node_map["885"]
        assert _display_name(node) == node["text_fr"]

    def test_display_name_of_a_retired_alias_is_the_upstream_name(self):
        from argumentation_analysis.evaluation.fallacy_benchmark import (
            FallacyBenchmarkRunner,
            _display_name,
        )

        runner = FallacyBenchmarkRunner()
        for pk, upstream_name in _UPSTREAM_NAMES_OF_RETIRED.items():
            assert _display_name(runner.node_map[str(pk)]) == upstream_name

    def test_loaded_matching_fields_are_untouched(self):
        from argumentation_analysis.evaluation.fallacy_benchmark import (
            FallacyBenchmarkRunner,
        )
        from argumentation_analysis.utils.taxonomy_local_overrides import (
            RENDER_ALIASES,
        )

        runner = FallacyBenchmarkRunner()
        rows = {r["PK"]: r for r in _real_csv_rows()}
        for pk in RENDER_ALIASES:
            node = runner.node_map[str(pk)]
            assert (
                node["text_fr"] == rows[str(pk)]["text_fr"]
            ), f"PK {pk} text_fr drifted from the upstream mirror: {node['text_fr']!r}"


class TestNavigatorRendersAliasedName:
    """Navigator prompt renders are name surfaces — the alias applies."""

    @staticmethod
    def _navigator():
        from argumentation_analysis.agents.utils.taxonomy_navigator import (
            TaxonomyNavigator,
        )

        with open(REAL_CSV, "r", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        return TaxonomyNavigator(rows)

    def test_branch_str_of_pk449_shows_the_alias(self):
        nav = self._navigator()
        branch = nav.get_branch_as_str("449")
        assert (
            "Mieux vaut peu que rien" in branch
        ), f"navigator branch render must show the alias, got: {branch!r}"
        assert "Un-peu-c’est-mieux-que-rien" not in branch

    def test_preview_shows_the_upstream_names_of_the_retired_aliases(self):
        nav = self._navigator()
        preview = nav.get_taxonomy_preview(depth=6)
        for upstream_name in _UPSTREAM_NAMES_OF_RETIRED.values():
            assert upstream_name in preview, upstream_name
        for old_calque in ("Facteur beurk", "Appel aux têtes blondes"):
            assert old_calque not in preview

    def test_non_aliased_branch_is_passthrough(self):
        nav = self._navigator()
        # PK 885 has an empty nom_vulgarisé — the render keeps its (pre-fix)
        # empty-name shape, and a by-design familial node (PK 5) keeps its
        # upstream vulgarisé verbatim.
        branch_885 = nav.get_branch_as_str("885")
        assert "Prêcher le faux pour savoir le vrai" not in branch_885  # never aliased
        assert "-  (ID: 885)" in branch_885
        branch_5 = nav.get_branch_as_str("5")
        assert "La tête dans le sable" in branch_5


class TestAliasHelperContract:
    def test_unknown_pk_returns_the_default(self):
        from argumentation_analysis.utils.taxonomy_local_overrides import (
            render_alias,
        )

        assert render_alias("885", "Prêcher le faux pour savoir le vrai") == (
            "Prêcher le faux pour savoir le vrai"
        )

    def test_malformed_pk_returns_the_default(self):
        from argumentation_analysis.utils.taxonomy_local_overrides import (
            render_alias,
        )

        assert render_alias(None, "X") == "X"
        assert render_alias("not-a-pk", "X") == "X"
        assert render_alias("", "X") == "X"
