"""#3741 (item 197) — the quote-tail replay reads what the walk is handed.

The instrument follows the producer rather than a private copy: every count
here is produced by the checkout's real ``FallacyWorkflowPlugin.run_guided_analysis``
on a scripted transport, and by the real state writer's callers (``add_argument``,
the production selector, ``record_analysis_coverage``). The fixtures are
synthetic, opaque and tiny; no corpus text enters the repository.

The "before" arm of these tests is the checkout's own plugin with its one
lever neutralised (``strip_quote_tail`` made the identity): it proves the
instrument's optics — that the tail is SEEN when the entry hands it. The
revision the fix is measured against is read by the run itself, whose
positive control makes the same demand on the real pair.
"""

from __future__ import annotations

import contextlib
import json
import logging
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

import pytest

from scripts.panel import replay_quote_tail_3741 as replay
from scripts.panel._common import REPO_ROOT

# An invented document, and the units an extraction would restate from it.
SENTENCE_1 = (
    "le dispositif fonctionne, selon la commission, sans qu'aucun resultat n'ait "
    "encore ete mesure par un laboratoire independant"
)
SENTENCE_2 = (
    "la reforme reduira les delais, d'apres le ministere, des la prochaine annee"
)
SENTENCE_3 = (
    "chacun s accorde sur le diagnostic, alors que deux groupes ont publie un desaccord"
)
RAW = (
    "Le rapport note que " + SENTENCE_1 + ". "
    "Un second passage indique que " + SENTENCE_2 + ". "
    "Enfin le texte affirme que " + SENTENCE_3 + ". "
    "La conclusion invite les lecteurs a ne pas discuter une evidence presentee "
    "comme partagee par tous."
)
UNITS: Tuple[Tuple[str, str], ...] = (
    (
        "la commission affirme que le dispositif fonctionne sans avoir mesure aucun resultat",
        SENTENCE_1,
    ),
    ("le ministere promet des delais plus courts des l annee prochaine", SENTENCE_2),
    (
        "chacun s accorderait sur le diagnostic, malgre le desaccord publie de deux groupes",
        SENTENCE_3,
    ),
)
#: The first unit's tail passage: the extraction quote's first 100 characters.
PASSAGE = SENTENCE_1[:100]

#: What a walk sends on a unit of fewer than 500 characters: three paths.
ASKS_PER_UNIT = 7
#: File order ranks the state WITHOUT units first; the synthetic panel lists
#: the other one first — the two orders disagree, as they do on the real one.
DOC_WITH_UNITS = "doc_b"
DOC_WITHOUT_UNITS = "doc_a"


def _stored(text: str, quote: str) -> str:
    """The state writer's unit: the text, then the quote's first 100 characters."""
    return f'{text} [quote: "{quote[:100]}"]'


def _recorded_state() -> Dict[str, Any]:
    """A recorded state: three units added as the writer adds them, the
    selection the production selector makes, and one fallacy record whose
    justification reproduces the first unit's tail passage."""
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState
    from scripts.panel import _common as c

    ns = UnifiedAnalysisState(RAW)
    for text, quote in UNITS:
        ns.add_argument(
            _stored(text, quote),
            producer="llm_extract",
            source_quote=quote,
            move_author="speaker",
        )
    selection = c.select(ns, c.population_of(ns))
    unit_ids = [unit.unit_id for unit in selection.selected]
    ns.record_analysis_coverage(
        "fallacy_per_argument",
        selection.k,
        selection.n_total,
        selection.bands_covered,
        selection.bands_total,
        span=selection.span,
        largest_uncovered_stretch=selection.largest_uncovered_stretch,
        unit_ids=unit_ids,
    )
    snapshot = ns.get_state_snapshot(summarize=False)
    snapshot["identified_fallacies"] = {
        "fallacy_1": {
            "target_argument_id": unit_ids[0],
            "type": "Appel a l'autorite",
            "justification": "Le locuteur s'appuie sur : "
            + PASSAGE
            + ", pour conclure.",
            "confidence": 0.7,
            "detection_paths": ["fallacy_per_argument"],
        }
    }
    return snapshot


def _cycle(tmp_path: Path, *, panel: str = "none", with_units: bool = True) -> Path:
    """A synthetic cycle's states directory.

    ``panel``: ``"flag"`` writes a panel file the command line is pointed at;
    ``"recorded"`` also has the cycle record it, as a campaign's does.
    """
    states = tmp_path / "c1" / "states"
    states.mkdir(parents=True)
    if with_units:
        (states / f"state_full_{DOC_WITH_UNITS}.json").write_text(
            json.dumps({"state": _recorded_state()}, ensure_ascii=False),
            encoding="utf-8",
        )
    (states / f"state_full_{DOC_WITHOUT_UNITS}.json").write_text(
        json.dumps({"state": {"raw_text": "un avis invente, tres court."}}),
        encoding="utf-8",
    )
    if panel != "none":
        ids = [DOC_WITH_UNITS, DOC_WITHOUT_UNITS] if with_units else [DOC_WITHOUT_UNITS]
        panel_file = tmp_path / "c1" / "panel.txt"
        panel_file.write_text("# synthetic\n" + "\n".join(ids) + "\n", encoding="utf-8")
        if panel == "recorded":
            (tmp_path / "c1" / "cycle.json").write_text(
                json.dumps({"panel_file": str(panel_file)}), encoding="utf-8"
            )
    return states


@pytest.fixture(scope="module")
def arms() -> Dict[str, Any]:
    """The checkout's plugin twice; on the before arm the strip is the identity."""
    after_cls, _ = replay.load_arm("HEAD")
    before_cls, _ = replay.load_arm("HEAD")
    globals_of_arm = before_cls.run_guided_analysis.__globals__
    globals_of_arm["strip_quote_tail"] = lambda unit_text: str(unit_text or "")
    return {"before": before_cls, "after": after_cls}


@pytest.fixture
def emulated(monkeypatch: pytest.MonkeyPatch, arms: Dict[str, Any]) -> Dict[str, str]:
    """The command line, reading two arms that differ in the plugin alone."""
    shas = {"before": "1" * 40, "after": "2" * 40}

    def load(rev: str, repo_root: Path = replay.REPO_ROOT) -> Tuple[Any, str]:
        arm = "before" if rev == "origin/main" else "after"
        return arms[arm], shas[arm]

    monkeypatch.setattr(replay, "load_arm", load)
    monkeypatch.setattr(replay, "production_diff", lambda *a, **k: [replay.PLUGIN_PATH])
    monkeypatch.setattr(replay, "tree_diff", lambda *a, **k: [])
    return shas


# ---------------------------------------------------------------------------
# The optics
# ---------------------------------------------------------------------------


class TestTheAsksAreReadOnTheirOwnOpenings:
    @pytest.mark.parametrize(
        "opening, kind",
        [
            ("Analyze this text exhaustively for logical fallacies:", "wide_net"),
            ("Analyze the following text:\n--- TEXT ---", "one_shot"),
            ("…\nYou reached a LEAF node in the fallacy taxonomy.", "leaf"),
            (
                'Text to analyze: "x"\nYou are navigating the fallacy taxonomy.',
                "navigation",
            ),
            ("anything else", "other"),
        ],
    )
    def test_each_opening_names_its_kind(self, opening: str, kind: str) -> None:
        # Read on the WHOLE prompt: a navigation ask opens with the unit, and
        # a long frame block sits before the sentence that names it.
        assert replay.kind_of(opening + "\n" + "frame " * 200) == kind


class TestThePaths:
    def test_a_short_unit_knows_three_paths(self) -> None:
        paths = replay.paths_for(_stored(*UNITS[0]))
        assert sorted(paths) == ["head", "no_candidate", "one_shot"]
        # Not located: the descent reads the whole unit.
        assert json.loads(paths["head"]["wide_net_answer"])[0]["quote"] == ""
        assert json.loads(paths["no_candidate"]["wide_net_answer"]) == []

    def test_a_long_unit_adds_the_located_quote(self) -> None:
        own = (
            "une phrase inventee du locuteur, assez longue pour etre lue en fenetre. "
        ) * 9
        stored = _stored(own, SENTENCE_1)
        paths = replay.paths_for(stored)
        quote = json.loads(paths["centred"]["wide_net_answer"])[0]["quote"]
        assert len(quote) == 40
        assert quote in own
        assert SENTENCE_1[:100] not in quote


class TestOneUnit:
    async def test_the_tail_is_handed_on_every_ask_before_and_on_none_after(
        self, arms: Dict[str, Any]
    ) -> None:
        counts = await replay.replay_unit(arms, _stored(*UNITS[0]), [], {}, None)
        assert counts["tail"] is True
        before, after = counts["before"], counts["after"]
        # head: wide net + 2 navigation + leaf; no_candidate: wide net + the
        # one-shot fallback; one_shot: the retry.
        assert (before["asks"], before["carrying"], before["units"]) == (
            ASKS_PER_UNIT,
            ASKS_PER_UNIT,
            1,
        )
        assert sorted(kind for kind, row in before["by_kind"].items() if row[0]) == [
            "leaf",
            "navigation",
            "one_shot",
            "wide_net",
        ]
        assert {kind: row[1] for kind, row in before["by_kind"].items() if row[0]} == {
            "wide_net": 2,
            "one_shot": 2,
            "navigation": 2,
            "leaf": 1,
        }
        assert (after["asks"], after["carrying"], after["marker"], after["units"]) == (
            ASKS_PER_UNIT,
            0,
            0,
            0,
        )
        assert before["errors"] == after["errors"] == {}

    async def test_a_unit_without_a_tail_is_read_the_same_on_both_arms(
        self, arms: Dict[str, Any]
    ) -> None:
        counts = await replay.replay_unit(arms, UNITS[0][0], [], {}, None)
        assert counts["tail"] is False
        for arm in ("before", "after"):
            assert counts[arm]["asks"] == ASKS_PER_UNIT
            assert counts[arm]["carrying"] == counts[arm]["units"] == 0

    async def test_the_prompts_never_leave_the_counts(
        self, arms: Dict[str, Any]
    ) -> None:
        counts = await replay.replay_unit(arms, _stored(*UNITS[0]), [], {}, None)
        assert all(arm["prompts"] for arm in (counts["before"], counts["after"]))
        assert "prompts" not in replay._blank_arm()

    @pytest.mark.parametrize(
        "frame, survives",
        [
            ({"source_quote": PASSAGE}, True),
            ({}, False),
        ],
    )
    async def test_the_words_survive_through_the_frame_and_nothing_else(
        self, arms: Dict[str, Any], frame: Dict[str, str], survives: bool
    ) -> None:
        counts = await replay.replay_unit(arms, _stored(*UNITS[0]), [], frame, None)
        # The frame's own line rides the descent and the one-shot asks.
        assert replay.survives(counts, "after", PASSAGE) is survives
        # The wide net carries no frame: there the unit's own words are read,
        # and they restate the passage instead of reproducing it.
        assert replay.survives(counts, "after", PASSAGE, kind="wide_net") is False
        # An empty passage is not a reading.
        assert replay.survives(counts, "after", "") is False


class TestThePositiveControl:
    async def test_a_pair_that_hands_then_drops_the_tail_passes(
        self, arms: Dict[str, Any]
    ) -> None:
        assert await replay.positive_control(arms) is None

    async def test_a_before_arm_that_hands_no_tail_is_refused(
        self, arms: Dict[str, Any]
    ) -> None:
        refusal = await replay.positive_control(
            {"before": arms["after"], "after": arms["after"]}
        )
        assert refusal is not None and "hands no tail" in refusal

    async def test_an_after_arm_that_still_hands_the_tail_is_refused(
        self, arms: Dict[str, Any]
    ) -> None:
        refusal = await replay.positive_control(
            {"before": arms["before"], "after": arms["before"]}
        )
        assert refusal is not None and "still hands the tail" in refusal


# ---------------------------------------------------------------------------
# The recorded states
# ---------------------------------------------------------------------------


class TestTheRecordSide:
    def test_a_run_is_read_whole_partial_or_not_at_all(self) -> None:
        assert replay.longest_run("abcd", "xx abcd yy") == 4
        assert replay.longest_run("abcd", "xx abc yy") == 3
        assert replay.longest_run("abcd", "nothing") == 0
        assert replay.longest_run("", "anything") == 0

    def test_each_record_is_counted_for_what_its_justification_holds(self) -> None:
        with_tail = _stored(UNITS[0][0], SENTENCE_1)
        part = PASSAGE[12:54]  # 42 characters of the passage, not the whole
        state = {
            "identified_arguments": {
                "arg_1": with_tail,
                "arg_2": UNITS[1][0],
                "arg_3": _stored(UNITS[2][0], "court"),
                "arg_4": _stored(UNITS[2][0], ""),
            },
            "identified_fallacies": {
                "no_unit": {"target_argument_id": "arg_9", "justification": PASSAGE},
                "no_tail": {"target_argument_id": "arg_2", "justification": PASSAGE},
                "whole": {
                    "target_argument_id": "arg_1",
                    "justification": "… " + PASSAGE + " …",
                },
                "run": {
                    "target_argument_id": "arg_1",
                    "justification": "avant " + part + " apres",
                },
                "notation": {
                    "target_argument_id": "arg_3",
                    "justification": 'lit [quote: "court"]',
                },
                "empty_tail": {"target_argument_id": "arg_4", "justification": PASSAGE},
                "not_a_record": "skip",
            },
        }
        # ``court`` (5 characters) is held whole by its justification: shorter
        # than a run, it is not read as holding the passage.
        assert replay.findings_of(state) == {
            "records": 6,
            "with_unit": 5,
            "unit_tail": 4,
            "justification_whole_passage": 1,
            "justification_run": 2,
            "justification_notation": 1,
        }

    def test_a_state_without_fallacies_reads_zero(self) -> None:
        assert sum(replay.findings_of({"raw_text": "x"}).values()) == 0


class TestACycle:
    async def test_every_recorded_unit_is_walked_and_counted(
        self, tmp_path: Path, arms: Dict[str, Any]
    ) -> None:
        summary = await replay.replay_states(_cycle(tmp_path), arms)
        assert summary["docs"] == [DOC_WITHOUT_UNITS, DOC_WITH_UNITS]
        bare, read = summary["rows"][DOC_WITHOUT_UNITS], summary["rows"][DOC_WITH_UNITS]
        assert (bare["record"], bare["population"], bare["recorded"]) == (
            False,
            "no_record",
            0,
        )
        assert read["population"] == "production"
        assert (read["recorded"], read["walked"], read["added_by"], read["tail"]) == (
            3,
            3,
            0,
            3,
        )
        assert read["before"]["asks"] == read["before"]["carrying"] == 3 * ASKS_PER_UNIT
        assert read["after"]["asks"] == 3 * ASKS_PER_UNIT
        assert read["after"]["carrying"] == 0
        # Nothing of the unit was the tail alone, and nothing is lost.
        assert (read["own_text_le_20"], read["stripped_empty"]) == (0, 0)
        assert read["survive_any"] == 3
        assert read["survive_wide_net"] == 0
        # One tail per unit, as long as the quote's first 100 characters.
        assert sorted(read["tail_chars"]) == sorted(
            len(f' [quote: "{quote[:100]}"]') for _, quote in UNITS
        )
        assert read["findings"] == {
            "records": 1,
            "with_unit": 1,
            "unit_tail": 1,
            "justification_whole_passage": 1,
            "justification_run": 1,
            "justification_notation": 0,
        }

    def test_the_totals_sum_the_cycles_and_skip_nothing(self) -> None:
        def row(recorded: int, carrying: int) -> Dict[str, Any]:
            row = replay._blank_row("production")
            row["record"] = bool(recorded)
            row["recorded"] = row["walked"] = row["tail"] = recorded
            row["before"]["carrying"] = carrying
            row["before"]["by_kind"]["leaf"][1] = carrying
            return row

        cycles = [
            {"docs": ["a", "b"], "rows": {"a": row(2, 14), "b": row(0, 0)}},
            {"docs": ["c"], "rows": {"c": row(1, 7)}},
        ]
        total = replay.totals(cycles)
        assert (total["states"], total["states_with_record"]) == (3, 2)
        assert (total["recorded"], total["walked"], total["tail"]) == (3, 3, 3)
        assert total["before"]["carrying"] == 21
        assert total["before"]["by_kind"]["leaf"] == [0, 21, 0]
        assert total["after"]["carrying"] == 0
        assert replay.population_kinds(cycles[0]) == {"production": 2}


# ---------------------------------------------------------------------------
# The command line
# ---------------------------------------------------------------------------

#: An arm whose every walk raises — an exception's MESSAGE can carry unit text.
_RAISED_MESSAGE = "a message carrying unit text: " + UNITS[0][0]


class _Raising:
    def __init__(self, **kwargs: Any) -> None:
        pass

    async def run_guided_analysis(self, **kwargs: Any) -> None:
        raise RuntimeError(_RAISED_MESSAGE)


def _no_corpus_text(*outputs: str) -> None:
    """No unit, no document words and no document id reaches an output."""
    for output in outputs:
        for needle in (
            RAW,
            SENTENCE_1,
            PASSAGE,
            UNITS[0][0],
            DOC_WITH_UNITS,
            DOC_WITHOUT_UNITS,
        ):
            # A prefix: a producer may cut what it logs or prints.
            assert needle[:40] not in output, needle[:20]


class TestTheCommandLine:
    def test_a_cycle_is_read_labelled_and_written_as_counts(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
        emulated: Dict[str, str],
    ) -> None:
        states = _cycle(tmp_path, panel="flag")
        written = tmp_path / "counts.json"
        panel_file = tmp_path / "c1" / "panel.txt"
        assert replay.main(
            [str(states), "--panel-file", str(panel_file), "--json", str(written)]
        ) == (replay.EXIT_OK)
        out = capsys.readouterr().out
        json_text = written.read_text(encoding="utf-8")
        _no_corpus_text(out, json_text)
        assert (
            "d0: recorded=3 (added_by=0) walked=3 carrying the tail=3 population=production"
            in out
        )
        assert "d1: recorded=0 (added_by=0) walked=0" in out
        assert (
            "arm before (plugin module at 111111111): asks=21 carrying the unit's own tail=21"
            in out
        )
        assert (
            "units with at least one ask carrying their own tail: 3/3\n" in out
            and "units with at least one ask carrying their own tail: 0/3\n" in out
        )
        assert "the tail's words reach an ask 3/3" in out
        assert (
            "passage (28 characters or more)=1 a run of 28 characters or more of it=1"
            in out
        )
        assert "model calls: 0 (the replay makes none)" in out
        assert "state files loaded=2" in out
        document = json.loads(json_text)
        assert sorted(document) == ["arms", "cycles", "total"]
        assert document["arms"] == {
            "before": "1" * 40,
            "after": "2" * 40,
            "production_files_differing": [replay.PLUGIN_PATH],
        }
        assert [sorted(cycle["documents"]) for cycle in document["cycles"]] == [
            ["d0", "d1"]
        ]
        assert document["cycles"][0]["population"] == {"no_record": 1, "production": 1}
        assert document["total"]["tail"] == 3

    def test_a_panel_the_cycle_recorded_is_read_without_the_flag(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
        emulated: Dict[str, str],
    ) -> None:
        states = _cycle(tmp_path, panel="recorded")
        assert replay.main([str(states)]) == replay.EXIT_OK
        out = capsys.readouterr().out
        _no_corpus_text(out)
        assert "d0: recorded=3" in out and "d1: recorded=0" in out
        assert " s0:" not in out and " s1:" not in out

    def test_the_plugin_s_own_logging_cannot_carry_a_unit_out(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
        caplog: pytest.LogCaptureFixture,
        emulated: Dict[str, str],
    ) -> None:
        # With logging so configured, the plugin announces each walk with the
        # unit's first characters: a ``2>&1`` of the replay would hand
        # document words to whoever reads it.
        states = _cycle(tmp_path)
        caplog.clear()  # the fixture's own writers log too; the replay is what is read
        with caplog.at_level(logging.INFO):
            assert replay.main([str(states)]) == replay.EXIT_OK
        assert "walked=3" in capsys.readouterr().out
        for needle in (UNITS[0][0][:40], SENTENCE_1[:40], replay.CONTROL_UNIT[:40]):
            assert needle not in caplog.text, needle
        assert logging.getLogger(replay.PLUGIN_MODULE).disabled is False

    def test_that_witness_sees_the_unit_once_the_silencing_is_removed(
        self,
        tmp_path: Path,
        caplog: pytest.LogCaptureFixture,
        emulated: Dict[str, str],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        # The control of the witness above, independent of its record: the
        # same run, the silencing taken out, and the unit IS in the log.
        monkeypatch.setattr(replay, "_quiet_plugin", contextlib.nullcontext)
        states = _cycle(tmp_path)
        caplog.clear()
        with caplog.at_level(logging.INFO):
            assert replay.main([str(states)]) == replay.EXIT_OK
        assert UNITS[0][0][:40] in caplog.text
        assert replay.CONTROL_UNIT[:40] in caplog.text

    def test_without_a_panel_the_labels_are_file_order(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
        emulated: Dict[str, str],
    ) -> None:
        states = _cycle(tmp_path)
        assert replay.main([str(states)]) == replay.EXIT_OK
        out = capsys.readouterr().out
        _no_corpus_text(out)
        # File order ranks the state WITHOUT units first: the same document
        # is d0 with the panel and s1 without it (#3910).
        assert "s0: recorded=0" in out and "s1: recorded=3" in out
        assert " d0:" not in out and " d1:" not in out

    def test_no_state_with_a_record_is_not_a_measurement(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
        emulated: Dict[str, str],
    ) -> None:
        states = _cycle(tmp_path, with_units=False)
        assert replay.main([str(states)]) == replay.EXIT_NOTHING
        assert "no state carries a per-argument record" in capsys.readouterr().out

    def test_a_missing_directory_is_not_a_measurement(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
        emulated: Dict[str, str],
    ) -> None:
        assert replay.main([str(tmp_path / "nowhere")]) == replay.EXIT_NOTHING
        assert "(no such directory)" in capsys.readouterr().out

    def test_a_panel_file_that_cannot_be_read_stops_the_run(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
        emulated: Dict[str, str],
    ) -> None:
        states = _cycle(tmp_path)
        assert replay.main(
            [str(states), "--panel-file", str(tmp_path / "none.txt")]
        ) == (replay.EXIT_NOTHING)
        assert "panel file refused" in capsys.readouterr().out

    def test_a_json_path_git_could_track_is_refused_before_any_walk(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
        emulated: Dict[str, str],
    ) -> None:
        tracked = REPO_ROOT / "scripts" / "panel" / "_replay_should_be_refused.json"
        assert (
            replay.main([str(_cycle(tmp_path)), "--json", str(tracked)])
            == replay.EXIT_REFUSED
        )
        out = capsys.readouterr().out
        assert "gitignored" in out and "== " not in out
        assert not tracked.exists()

    @pytest.mark.parametrize(
        "patched, expected",
        [
            (
                "production_diff",
                "1 other production file(s) under argumentation_analysis/ "
                "(argumentation_analysis/core/x.py)",
            ),
            (
                "tree_diff",
                "the working tree differs from the after revision (222222222)",
            ),
        ],
    )
    def test_arms_differing_beyond_the_plugin_are_refused(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
        emulated: Dict[str, str],
        monkeypatch: pytest.MonkeyPatch,
        patched: str,
        expected: str,
    ) -> None:
        elsewhere = [replay.PLUGIN_PATH, "argumentation_analysis/core/x.py"]
        monkeypatch.setattr(replay, patched, lambda *a, **k: elsewhere)
        assert replay.main([str(_cycle(tmp_path))]) == replay.EXIT_REFUSED
        out = capsys.readouterr().out
        assert expected in out and "== " not in out

    def test_one_revision_for_both_arms_is_refused(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        # The real loader, on the checkout's own HEAD twice.
        assert replay.main(
            [str(_cycle(tmp_path)), "--before", "HEAD", "--after", "HEAD"]
        ) == (replay.EXIT_REFUSED)
        assert "the two arms are one revision" in capsys.readouterr().out

    def test_an_arm_that_raises_stops_the_run_at_its_control(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
        emulated: Dict[str, str],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        def load(rev: str, repo_root: Path = replay.REPO_ROOT) -> Tuple[Any, str]:
            return _Raising, ("1" if rev == "origin/main" else "2") * 40

        monkeypatch.setattr(replay, "load_arm", load)
        assert replay.main([str(_cycle(tmp_path))]) == replay.EXIT_REFUSED
        out = capsys.readouterr().out
        assert (
            "control: the before arm did not walk the scripted descent "
            "(ask kinds seen: [], errors: {'RuntimeError': 3})" in out
        )
        assert _RAISED_MESSAGE not in out and "== " not in out

    def test_a_path_that_raises_on_a_recorded_unit_is_refused_and_its_message_unread(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
        arms: Dict[str, Any],
        emulated: Dict[str, str],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        # The control passes (it reads a synthetic unit); the before arm then
        # raises on every recorded unit — three paths each. A count over a
        # path not walked would read as a zero, and the exception's message
        # may carry unit text: neither reaches the output.
        def load(rev: str, repo_root: Path = replay.REPO_ROOT) -> Tuple[Any, str]:
            if rev == "origin/main":
                return _Raising, "1" * 40
            return arms["after"], "2" * 40

        real_control = replay.positive_control

        async def control(classes: Dict[str, Any]) -> None:
            assert await real_control(arms) is None

        monkeypatch.setattr(replay, "load_arm", load)
        monkeypatch.setattr(replay, "positive_control", control)
        assert replay.main([str(_cycle(tmp_path))]) == replay.EXIT_REFUSED
        out = capsys.readouterr().out
        assert "== " in out
        assert "a path of the walk raised on {'RuntimeError': 9} / {}" in out
        assert _RAISED_MESSAGE not in out


# ---------------------------------------------------------------------------
# The arms, on a repository of their own
# ---------------------------------------------------------------------------

PLUGIN_ONE = "class FallacyWorkflowPlugin:\n    marker = 'one'\n"
PLUGIN_TWO = "class FallacyWorkflowPlugin:\n    marker = 'two'\n"
OTHER = "argumentation_analysis/core/other.py"


def _git(root: Path, *query: str) -> str:
    done = subprocess.run(
        [
            "git",
            "-C",
            str(root),
            "-c",
            "user.name=witness",
            "-c",
            "user.email=witness@example.invalid",
            "-c",
            f"core.hooksPath={root / '.no-hooks'}",
            *query,
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


def _commit(root: Path, files: Dict[str, str], message: str) -> str:
    for rel, content in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", message)
    return _git(root, "rev-parse", "HEAD")


class TestTheArms:
    def test_the_plugin_is_read_from_the_revision_not_from_the_tree(
        self, tmp_path: Path
    ) -> None:
        root = tmp_path / "repo"
        root.mkdir()
        _git(root, "init", "-q")
        first = _commit(root, {replay.PLUGIN_PATH: PLUGIN_ONE}, "one")
        held = sys.modules.get(replay.PLUGIN_MODULE)
        cls, sha = replay.load_arm(first, root)
        assert (cls.marker, sha) == ("one", first)
        # The name is given back to whatever the process held before.
        assert sys.modules.get(replay.PLUGIN_MODULE) is held

        second = _commit(root, {replay.PLUGIN_PATH: PLUGIN_TWO}, "two")
        (root / replay.PLUGIN_PATH).write_text(
            "marker = 'uncommitted'\n", encoding="utf-8"
        )
        assert replay.load_arm(second, root)[0].marker == "two"
        assert replay.load_arm("HEAD", root)[0].marker == "two"
        # Both arms stay alive at once, each with its own module.
        assert replay.load_arm(first, root)[0].marker == "one"

    @pytest.mark.parametrize(
        "content, expected",
        [
            ("X = 1\n", "defines no FallacyWorkflowPlugin"),
            ("raise NameError('boom')\n", "does not import: NameError"),
        ],
    )
    def test_a_module_that_cannot_be_an_arm_is_refused(
        self, tmp_path: Path, content: str, expected: str
    ) -> None:
        root = tmp_path / "repo"
        root.mkdir()
        _git(root, "init", "-q")
        _commit(root, {replay.PLUGIN_PATH: content}, "arm")
        held = sys.modules.get(replay.PLUGIN_MODULE)
        with pytest.raises(replay.Refused, match=expected):
            replay.load_arm("HEAD", root)
        assert sys.modules.get(replay.PLUGIN_MODULE) is held

    def test_a_revision_the_checkout_does_not_hold_is_refused(
        self, tmp_path: Path
    ) -> None:
        root = tmp_path / "repo"
        root.mkdir()
        _git(root, "init", "-q")
        with pytest.raises(replay.Refused, match="not a commit this checkout holds"):
            replay.load_arm("no-such-revision", root)

    def test_the_diffs_name_what_separates_two_revisions(self, tmp_path: Path) -> None:
        root = tmp_path / "repo"
        root.mkdir()
        _git(root, "init", "-q")
        first = _commit(root, {replay.PLUGIN_PATH: PLUGIN_ONE, OTHER: "a = 1\n"}, "one")
        second = _commit(root, {replay.PLUGIN_PATH: PLUGIN_TWO}, "two")

        only_plugin = replay.production_diff(first, second, root)
        assert only_plugin == [replay.PLUGIN_PATH]
        assert replay.arms_refusal(first, second, only_plugin) is None
        # The tree IS the after revision: nothing is read from elsewhere.
        assert replay.tree_diff(second, root) == []
        assert replay.tree_refusal(second, replay.tree_diff(second, root)) is None

        third = _commit(root, {OTHER: "a = 2\n"}, "three")
        wider = replay.production_diff(first, third, root)
        assert wider == [OTHER, replay.PLUGIN_PATH]
        refusal = replay.arms_refusal(first, third, wider)
        assert (
            refusal is not None
            and OTHER in refusal
            and "1 other production file" in refusal
        )
        # The same two revisions differ in the plugin alone: read against a
        # tree that moved on, the plugin would not be the only difference.
        assert replay.tree_diff(second, root) == [OTHER]

    def test_one_revision_and_an_unchanged_plugin_are_refused(self) -> None:
        same = replay.arms_refusal("a" * 40, "a" * 40, [])
        assert same is not None and "one revision" in same
        unchanged = replay.arms_refusal("a" * 40, "b" * 40, [])
        assert (
            unchanged is not None
            and "the plugin module is the same on both" in unchanged
        )

    def test_a_tree_that_drifted_from_the_after_revision_is_refused(
        self, tmp_path: Path
    ) -> None:
        root = tmp_path / "repo"
        root.mkdir()
        _git(root, "init", "-q")
        _commit(root, {replay.PLUGIN_PATH: PLUGIN_ONE, OTHER: "a = 1\n"}, "one")
        head = _commit(root, {replay.PLUGIN_PATH: PLUGIN_TWO}, "two")
        (root / OTHER).write_text("a = 2\n", encoding="utf-8")
        drifted = replay.tree_diff(head, root)
        assert drifted == [OTHER]
        refusal = replay.tree_refusal(head, drifted)
        assert (
            refusal is not None and OTHER in refusal and "1 production file" in refusal
        )

    def test_a_file_outside_the_package_is_no_arm_difference(
        self, tmp_path: Path
    ) -> None:
        root = tmp_path / "repo"
        root.mkdir()
        _git(root, "init", "-q")
        _commit(
            root, {replay.PLUGIN_PATH: PLUGIN_ONE, "scripts/x.py": "a = 1\n"}, "one"
        )
        second = _commit(root, {"scripts/x.py": "a = 2\n", "docs/y.md": "z"}, "two")
        assert replay.production_diff("HEAD~1", second, root) == []
