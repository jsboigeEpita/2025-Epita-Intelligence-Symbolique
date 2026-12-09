"""#3747 — the paired probe asks whose move it is under two one-shot asks.

On a recorded cycle, seven units the extractor stated ``speaker`` drew
``reported`` from the one-shot. #3753 replaced the sentence the one-shot asked
with. Whether the new ask moves those answers is the model's to say, so the
probe runs both asks on the same recorded inputs. This witness holds the
probe to what makes its reading mean something — with no key, no network and
no corpus (the states are synthetic):

- **the selection** is a record of the per-unit walk carrying the one-shot's
  signature, stored ``reported`` on a unit the extractor stated ``speaker``.
  A guided record, a record outside the walk, a record storing ``speaker``
  and a unit stated ``reported`` are each not selected: the seven units are
  the seven, not a neighbourhood of them;
- **the plan's arithmetic** counts every unit-call, every draw, both arms —
  42, not 21 — and the bound refuses an estimate above it, and a model the
  price table does not know (an unpriced bound is no bound);
- **the two arms are comparable**: same units, same statements and frame, and
  at least one prompt that differs. Two arms sending the model the same words
  measure the model's own spread and nothing else — the probe refuses them;
- **the reading** is ``move_author`` of the fallacy a draw files, and a draw
  without a detection is ``none``, never a third author;
- **the spend is summed over every phase**: the arm's plugin may name its own
  phase around a call, and a delta on one phase name would then read zero;
- **nothing is paid without consent, and nothing is read from a cassette**:
  ``paid`` without ``--confirm-spend`` is a usage error, a seat set on a
  cassette is refused (never flipped to live calls), and a live arm whose
  route is not the model asked for stops before any call;
- **end to end**, on a state written here, each arm's own plugin builds one
  real prompt per unit and the stubbed ``reported`` is read back — and two
  arms at the same revision are refused: the born-red shape of the probe
  itself, on a ``main`` that does not carry #3753 yet;
- **the render names what produced it** (#2353): the report opens with its
  provenance — the code, the arms, the route by host, the command, the
  request count, the versions — a unit is a word count and never a text, the
  spend of a pass is the sum of its two arms and not the last one's, and a
  dry run on a seat without the route is refused as the paid pass would be.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from panel import move_author_probe as probe  # noqa: E402

SCRIPT = REPO_ROOT / "scripts" / "panel" / "move_author_probe.py"
UNIT_TEXT = "Un argument synthétique, écrit pour la sonde et pour rien d'autre."
DOC_ID = "probe00"  # a synthetic state's name: no document of the corpus
NO_SUCH_MODEL = "no-such-model-probe-3747"


def _state(
    *,
    stored: str = "reported",
    stated: str = "speaker",
    walk: bool = True,
    guided: bool = False,
) -> Dict[str, Any]:
    """A recorded state with one unit and one fallacy record."""
    record: Dict[str, Any] = {
        "detection_paths": ["fallacy_per_argument"] if walk else ["fallacy_taxonomy"],
        "move_author": stored,
        "target_argument_id": "arg_1",
        "type": "Appel à l'autorité",
        "confidence": 0.5,
    }
    if guided:
        record["taxonomy_path"] = "appel > autorite"
        record["family"] = "Appel à l'autorité"
    return {
        "identified_arguments": {"arg_1": UNIT_TEXT},
        "argument_provenance": {"arg_1": {"move_author": stated}},
        "identified_fallacies": {"fallacy_1": record},
    }


def _unit(key: str, prompt_sha: str, inputs_sha: str = "same-inputs") -> Dict[str, Any]:
    return {"key": key, "prompt_sha": prompt_sha, "inputs_sha": inputs_sha, "calls": 1}


def _arm(name: str, units: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {"rev": f"{name}000000000", "units": units}


# ---------------------------------------------------------------------------
# The selection
# ---------------------------------------------------------------------------


class TestSelection:
    def test_a_one_shot_record_in_tension_is_selected(self) -> None:
        picked = probe.select_units(_state())
        assert picked == [
            {
                "record": "fallacy_1",
                "unit": "arg_1",
                "stored": "reported",
                "stated": "speaker",
            }
        ]

    def test_a_guided_record_is_not(self) -> None:
        # The walk's guided sites set taxonomy_path: not the one-shot.
        assert probe.select_units(_state(guided=True)) == []

    def test_a_one_shot_record_carrying_a_family_is_still_the_one_shot(self) -> None:
        # #3962 — the signature used to require no ``family`` too, and #3786
        # then gave the one-shot's records a family: on c25 the probe selected
        # 0 of the 21 records. A family alone is not the guided mark.
        state = _state()
        state["identified_fallacies"]["fallacy_1"]["family"] = "Appel à l'autorité"
        assert [p["record"] for p in probe.select_units(state)] == ["fallacy_1"]

    def test_the_taxonomy_path_alone_says_guided(self) -> None:
        state = _state()
        state["identified_fallacies"]["fallacy_1"]["taxonomy_path"] = "appel > autorite"
        assert probe.select_units(state) == []

    def test_a_record_outside_the_walk_is_not(self) -> None:
        assert probe.select_units(_state(walk=False)) == []

    def test_a_record_storing_speaker_is_not(self) -> None:
        assert probe.select_units(_state(stored="speaker")) == []

    def test_a_unit_stated_reported_is_not(self) -> None:
        # Reported on both sides: no tension, nothing to ask again.
        assert probe.select_units(_state(stated="reported")) == []

    def test_a_unit_with_no_stated_author_is_not(self) -> None:
        state = _state()
        state["argument_provenance"] = {}
        assert probe.select_units(state) == []

    def test_the_unit_id_alone_is_no_key(self) -> None:
        # Two documents can hold the same unit id: the pair (document, unit) is.
        first, second = _state(), _state(stated="reported")
        assert len(probe.select_units(first)) == 1
        assert probe.select_units(second) == []
        assert probe.label_of(0) != probe.label_of(9)

    def test_a_malformed_record_does_not_sink_the_census(self) -> None:
        state = _state()
        state["identified_fallacies"].update(
            {
                "fallacy_0": "not a record",
                "fallacy_2": {"detection_paths": "fallacy_per_argument"},
            }
        )
        state["identified_fallacies"]["fallacy_2"].update(
            {"move_author": "reported", "target_argument_id": None}
        )
        assert [p["record"] for p in probe.select_units(state)] == ["fallacy_1"]


class TestTheProbeHandsTheStatedAuthorWhenTheArmProvidesIt:
    """#3747 — the arm's own wrapper reads the author; the probe retypes nothing."""

    def test_an_arm_that_predates_the_lever_is_handed_nothing(self) -> None:
        # Arm ``a``'s package holds no ``_stated_author_for_unit``: the probe
        # must hand nothing, or it would ask a prompt the arm never builds.
        assert (
            probe.stated_author_of(SimpleNamespace(), SimpleNamespace(), "arg_1")
            is None
        )

    def test_the_arms_own_wrapper_reads_the_recorded_author(self) -> None:
        import argumentation_analysis.orchestration.invoke_callables as ic

        state = SimpleNamespace(
            argument_provenance={"arg_1": {"move_author": "speaker"}}
        )
        assert probe.stated_author_of(ic, state, "arg_1") == "speaker"
        # No entry, no author: nothing handed, never a default (#1019).
        assert probe.stated_author_of(ic, state, "arg_2") is None


# ---------------------------------------------------------------------------
# The plan's arithmetic and the refusals
# ---------------------------------------------------------------------------


class TestPlanArithmetic:
    def test_seven_units_three_draws_two_arms_is_42(self) -> None:
        assert probe.plan_calls([1] * 7, 3) == 42
        assert probe.plan_calls([1] * 7, 3) != 21

    def test_a_unit_needing_two_calls_counts_twice(self) -> None:
        assert probe.plan_calls([1, 1, 2], 3) == 24

    def test_the_estimate_errs_on_the_high_side(self) -> None:
        assert probe.CHARS_PER_TOKEN <= 4  # French prose runs nearer 4
        assert probe.tokens_estimate(57_000) == 19_000

    def test_the_bound_refuses_above_and_lets_through_below(self) -> None:
        assert probe.bound_refusal(0.094, 1.0) is None
        why = probe.bound_refusal(1.2, 1.0)
        assert (
            why is not None and "exceeds" in why and "1.200" in why and "1.000" in why
        )

    def test_an_unpriced_model_is_refused(self) -> None:
        # An estimate nobody can price is no bound at all.
        why = probe.bound_refusal(None, 1.0)
        assert why is not None and "not in the price table" in why

    def test_an_unknown_model_has_no_price(self) -> None:
        assert probe.call_price(NO_SUCH_MODEL, 19_000, 600) is None

    def test_haiku_is_priced_as_the_recorded_cycle_bills_it(self) -> None:
        # The table's row, verified against a Console bill: 0.10 $/M in,
        # 0.50 $/M out. A call above 100k prompt tokens is the long-prompt
        # tier, priced higher — a probe call is far below it.
        assert probe.call_price("claude-haiku-5-5", 19_000, 0) == pytest.approx(0.0019)
        assert probe.call_price("claude-haiku-5-5", 19_000, 600) == pytest.approx(
            0.0022
        )
        assert probe.call_price("claude-haiku-5-5", 200_000, 0) == pytest.approx(0.1)


class TestArmsAreComparable:
    KEYS = ["doc_A/arg_1", "doc_B/arg_2", "doc_C/arg_3"]

    def test_differing_prompts_on_the_same_units_pass(self) -> None:
        a = _arm("a", [_unit(k, f"a-{k}") for k in self.KEYS])
        b = _arm("b", [_unit(k, "b") for k in self.KEYS])
        assert probe.arms_refusal(a, b) is None

    def test_the_same_prompt_everywhere_is_refused(self) -> None:
        a = _arm("a", [_unit(k, "same") for k in self.KEYS])
        b = _arm("b", [_unit(k, "same") for k in self.KEYS])
        why = probe.arms_refusal(a, b)
        assert why is not None and "SAME prompt on every unit" in why and "#3753" in why

    def test_one_prompt_differing_is_enough_to_measure(self) -> None:
        units = [_unit(k, "same") for k in self.KEYS]
        units[1] = _unit(self.KEYS[1], "differs")
        assert (
            probe.arms_refusal(
                _arm("a", units), _arm("b", [_unit(k, "same") for k in self.KEYS])
            )
            is None
        )

    def test_arms_reading_different_units_are_refused(self) -> None:
        a = _arm("a", [_unit(k, "x") for k in self.KEYS])
        b = _arm("b", [_unit(k, "y") for k in self.KEYS[:2]])
        why = probe.arms_refusal(a, b)
        assert why is not None and "do not read the same units" in why

    def test_arms_building_different_inputs_are_refused(self) -> None:
        a = _arm("a", [_unit(k, "x") for k in self.KEYS])
        b = _arm(
            "b",
            [
                _unit(self.KEYS[0], "y"),
                _unit(self.KEYS[1], "y", "other"),
                _unit(self.KEYS[2], "y"),
            ],
        )
        why = probe.arms_refusal(a, b)
        assert why is not None and "statements and frame" in why and self.KEYS[1] in why

    def test_no_unit_is_refused(self) -> None:
        why = probe.arms_refusal(_arm("a", []), _arm("b", []))
        assert why is not None and "nothing to measure" in why


# ---------------------------------------------------------------------------
# The reading
# ---------------------------------------------------------------------------


def _raw(**fallacy: Any) -> str:
    return json.dumps({"fallacies": [fallacy], "exploration_method": "one_shot"})


class TestReading:
    def test_the_author_of_the_fallacy_is_read(self) -> None:
        for author in ("speaker", "reported", "character"):
            reading = probe.read_one_shot(
                _raw(move_author=author, fallacy_type="Appel à l'autorité")
            )
            assert reading["outcome"] == "detection"
            assert reading["move_author"] == author

    def test_a_draw_without_a_detection_has_no_author(self) -> None:
        reading = probe.read_one_shot(
            json.dumps(
                {"exploration_method": "one_shot_no_proposition", "fallacies": []}
            )
        )
        assert reading["move_author"] is None
        assert reading["outcome"] == "one_shot_no_proposition"

    def test_an_empty_author_is_no_author(self) -> None:
        assert probe.read_one_shot(_raw(move_author=""))["move_author"] is None

    def test_prose_is_unparsable_not_an_author(self) -> None:
        for raw in ("Voici mon analyse.", "[1, 2]", ""):
            reading = probe.read_one_shot(raw)
            assert reading == {"outcome": "unparsable", "move_author": None}

    def test_the_tally_counts_four_buckets(self) -> None:
        draws = [
            {"move_author": a}
            for a in ("speaker", "reported", "reported", "character", None)
        ]
        assert probe.tally(draws) == {
            "speaker": 1,
            "reported": 2,
            "other": 1,
            "none": 1,
        }
        assert probe.tally([]) == {"speaker": 0, "reported": 0, "other": 0, "none": 0}


# ---------------------------------------------------------------------------
# The spend, and the refusals that keep a draw a live call
# ---------------------------------------------------------------------------


class TestSpendIsMeasured:
    def test_the_totals_sum_every_phase(self) -> None:
        stats = {
            "move_author_probe": {
                "calls": 1,
                "prompt_tokens": 100,
                "completion_tokens": 20,
            },
            "(unattributed)": {
                "calls": 2,
                "prompt_tokens": 300,
                "completion_tokens": 30,
            },
            "cost_usd": 0.0,
            "computed_cost_usd": 0.0012,
            "unpriced_calls": {},
        }
        totals = probe.usage_totals(stats)
        assert totals["calls"] == 3
        assert totals["prompt_tokens"] == 400
        assert totals["completion_tokens"] == 50
        assert abs(totals["cost_usd"] - 0.0012) < 1e-12

    def test_a_run_with_nothing_priced_is_zero_measured_not_zero_spent(self) -> None:
        # ``computed_cost_usd`` is None until a call prices: the reading says
        # so through calls == 0, and the cost reads 0 only because none ran.
        totals = probe.usage_totals({"computed_cost_usd": None})
        assert totals["calls"] == 0 and totals["cost_usd"] == 0.0

    def test_a_call_without_usage_is_its_own_line_never_zero_tokens(self) -> None:
        totals = probe.usage_totals({"p": {"calls": 1, "calls_without_usage": 1}})
        assert totals["calls_without_usage"] == 1 and totals["prompt_tokens"] == 0

    def test_the_delta_is_the_difference(self) -> None:
        before = probe.usage_totals({"p": {"calls": 1}, "computed_cost_usd": 0.002})
        after = probe.usage_totals(
            {"p": {"calls": 2, "prompt_tokens": 50}, "computed_cost_usd": 0.004}
        )
        delta = probe.usage_delta(before, after)
        assert delta["calls"] == 1 and delta["prompt_tokens"] == 50
        assert abs(delta["cost_usd"] - 0.002) < 1e-12


def _run(
    *argv: str, env: Optional[Dict[str, str]] = None
) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *argv],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        cwd=REPO_ROOT,
    )


def _empty_arm(tmp_path: Path, leak: bool = False) -> Path:
    """An arm whose package is an empty ``__init__.py``: every child is absent.

    With ``leak``, the package is given the checkout's own directory in its
    path: from then on the standard importer itself answers, for a child the
    arm lacks, with the checkout's file.
    """
    tree = tmp_path / "tree"
    (tree / probe.PACKAGE).mkdir(parents=True)
    init = tree / probe.PACKAGE / "__init__.py"
    if leak:
        init.write_text(
            f"__path__.append({str(REPO_ROOT / probe.PACKAGE)!r})\n", encoding="utf-8"
        )
    else:
        init.write_text("", encoding="utf-8")
    return tree


def _seat_offers_the_checkout() -> bool:
    """True when this seat answers the package outside the checkout itself.

    An editable install does; CI holds none. Measured, never presumed: the
    child is asked from a directory that holds no such package.
    """
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    proc = subprocess.run(
        [sys.executable, "-c", f"import {probe.PACKAGE}"],
        capture_output=True,
        text=True,
        env=env,
        cwd=tempfile.gettempdir(),
    )
    return proc.returncode == 0


class TestNothingIsPaidOrReplayedInSilence:
    def test_the_child_environment_names_the_model_and_drops_the_path(self) -> None:
        saved = dict(os.environ)
        try:
            os.environ["PYTHONPATH"] = "somewhere"
            os.environ.pop("LLM_CACHE_MODE", None)
            env = probe.child_env("claude-haiku-5-5")
            assert "PYTHONPATH" not in env
            assert env["ANTHROPIC_CHAT_MODEL_ID"] == "claude-haiku-5-5"
            assert "LLM_CACHE_MODE" not in env
        finally:
            os.environ.clear()
            os.environ.update(saved)

    def test_the_cache_mode_is_never_flipped(self) -> None:
        saved = os.environ.get("LLM_CACHE_MODE")
        try:
            os.environ["LLM_CACHE_MODE"] = "replay"
            # A seat on replay stays on replay: the child refuses, it is not
            # silently turned into a pass that bills.
            assert probe.child_env("m")["LLM_CACHE_MODE"] == "replay"
        finally:
            if saved is None:
                os.environ.pop("LLM_CACHE_MODE", None)
            else:
                os.environ["LLM_CACHE_MODE"] = saved

    def test_paid_without_consent_is_a_usage_error(self, tmp_path: Path) -> None:
        proc = _run("paid", "--states-dir", str(tmp_path))
        assert proc.returncode == probe.EXIT_USAGE
        assert "--confirm-spend" in proc.stderr

    def test_a_missing_states_dir_is_a_usage_error(self, tmp_path: Path) -> None:
        proc = _run("plan", "--out-dir", str(tmp_path))
        assert proc.returncode == probe.EXIT_USAGE
        assert "--states-dir" in proc.stderr

    def test_a_null_bound_or_no_draw_is_a_usage_error(self, tmp_path: Path) -> None:
        for extra in (["--max-cost-usd", "0"], ["--draws", "0"]):
            proc = _run(
                "plan",
                "--states-dir",
                str(tmp_path),
                "--out-dir",
                str(tmp_path),
                *extra,
            )
            assert proc.returncode == probe.EXIT_USAGE, extra

    def test_an_abbreviated_flag_is_not_accepted(self, tmp_path: Path) -> None:
        # ``--arm`` was read as an abbreviation of --arm-a / --arm-b.
        proc = _run(
            "plan",
            "--states-dir",
            str(tmp_path),
            "--out-dir",
            str(tmp_path),
            "--arm",
            "x",
        )
        assert proc.returncode == probe.EXIT_USAGE

    def test_an_arm_on_no_package_is_refused_before_any_import(
        self, tmp_path: Path
    ) -> None:
        result = tmp_path / "result.json"
        proc = _run(
            probe.ARM_COMMAND,
            "--mode",
            "plan",
            "--arm",
            "a",
            "--tree",
            str(tmp_path / "empty"),
            "--states-dir",
            str(tmp_path),
            "--result",
            str(result),
        )
        assert proc.returncode == probe.EXIT_REFUSED
        assert "holds no" in json.loads(result.read_text(encoding="utf-8"))["refused"]

    def test_a_live_arm_on_a_cassette_is_refused_before_any_import(
        self, tmp_path: Path
    ) -> None:
        result = tmp_path / "result.json"
        env = dict(os.environ, LLM_CACHE_MODE="replay")
        proc = _run(
            probe.ARM_COMMAND,
            "--mode",
            "live",
            "--arm",
            "a",
            "--tree",
            str(tmp_path / "empty"),
            "--states-dir",
            str(tmp_path),
            "--result",
            str(result),
            env=env,
        )
        assert proc.returncode == probe.EXIT_REFUSED
        assert "cassette" in json.loads(result.read_text(encoding="utf-8"))["refused"]

    def test_a_child_of_the_package_absent_from_the_arm_is_never_read_from_the_checkout(
        self, tmp_path: Path
    ) -> None:
        # A seat with an editable install holds a finder that answers, for a
        # direct child of the package, the checkout's own file when the arm
        # has none — measured on the worker's seat: an empty package in the
        # arm and ``orchestration`` came from the working tree, without a
        # word. CI holds no such install, and there the same empty arm fails
        # at its import (the next test). Borrowed from the seat, the read made
        # this witness pass on one seat and fail on the other (the gate's run
        # on this PR's first head). It is built here instead: the arm's
        # package is given the checkout's directory in its path, and the
        # standard importer answers with the checkout's file — on every seat.
        result = tmp_path / "result.json"
        tree = _empty_arm(tmp_path, leak=True)
        states = tmp_path / "states"
        states.mkdir()
        (states / f"state_full_{DOC_ID}.json").write_text(
            json.dumps({"state": _state()}, ensure_ascii=False), encoding="utf-8"
        )
        proc = _run(
            probe.ARM_COMMAND,
            "--mode",
            "plan",
            "--arm",
            "a",
            "--tree",
            str(tree),
            "--states-dir",
            str(states),
            "--result",
            str(result),
        )
        payload = json.loads(result.read_text(encoding="utf-8"))
        assert proc.returncode == probe.EXIT_REFUSED, payload
        assert "from outside its tree" in payload["refused"]
        # The whole census rides with the refusal: what was read, and from where.
        strays = payload["isolation"]["strays"]
        assert len(strays) > 1  # not one odd module: the package's import graph
        assert any(s.startswith(f"{probe.PACKAGE}.orchestration <-") for s in strays)
        # Each stray names where it was read: the checkout's package, never the arm.
        checkout = str(REPO_ROOT / probe.PACKAGE)
        assert all(s.split(" <- ", 1)[1].startswith(checkout) for s in strays)
        assert all(str(tree) not in s for s in strays)

    def test_an_arm_lacking_a_module_fails_loud_where_nothing_offers_the_checkout(
        self, tmp_path: Path
    ) -> None:
        # The other seat: nothing answers for the package outside the arm. The
        # empty arm then fails at its import — exit 5, the missing module
        # named, no refusal: the guard has nothing to census, and nothing was
        # read from the checkout. On a seat that holds an install of the
        # checkout the leak exists, and its refusal is the previous test's.
        if _seat_offers_the_checkout():
            pytest.skip("this seat holds an install of the checkout")
        result = tmp_path / "result.json"
        proc = _run(
            probe.ARM_COMMAND,
            "--mode",
            "plan",
            "--arm",
            "a",
            "--tree",
            str(_empty_arm(tmp_path)),
            "--states-dir",
            str(tmp_path),
            "--result",
            str(result),
        )
        payload = json.loads(result.read_text(encoding="utf-8"))
        assert proc.returncode == probe.EXIT_ARM_FAILED, payload
        assert payload["refused"] is None
        assert payload["error"].startswith("ModuleNotFoundError"), payload
        assert payload["error"].endswith(f"'{probe.PACKAGE}.orchestration'"), payload

    def test_an_arm_failure_names_its_error(
        self, tmp_path: Path, recorded: Path, head_tree: Path, out_dir: Path
    ) -> None:
        # A state that is not JSON: the failure is a message in the result and
        # the exit is 5 — never a traceback on the parent's report stream.
        states = tmp_path / "states"
        states.mkdir()
        (states / f"state_full_{DOC_ID}.json").write_text("{not json", encoding="utf-8")
        result = out_dir / "child_broken.json"
        proc = _run(
            probe.ARM_COMMAND,
            "--mode",
            "plan",
            "--arm",
            "a",
            "--tree",
            str(head_tree),
            "--states-dir",
            str(states),
            "--result",
            str(result),
        )
        payload = json.loads(result.read_text(encoding="utf-8"))
        assert proc.returncode == probe.EXIT_ARM_FAILED
        assert payload["error"] and "JSONDecodeError" in payload["error"]
        assert payload["refused"] is None

    def test_an_output_dir_git_would_track_is_refused(self) -> None:
        arms, why, code = probe.prepare(
            _args(states_dir=Path("s"), out_dir=REPO_ROOT / "docs" / "reports")
        )
        assert arms == {} and code == probe.EXIT_REFUSED
        assert why is not None and "not gitignored" in why


def _args(**overrides: Any) -> Any:
    from argparse import Namespace

    base = dict(
        states_dir=Path("states"),
        panel_file=None,
        out_dir=probe.DEFAULT_OUT_DIR,
        arm_a=probe.ARM_A_REV,
        arm_b=probe.ARM_B_REV,
        model=probe.DEFAULT_MODEL,
        draws=probe.DEFAULT_DRAWS,
        max_cost_usd=probe.DEFAULT_BOUND_USD,
        watch=probe.WATCHED,
        confirm_spend=False,
    )
    return Namespace(**{**base, **overrides})


# ---------------------------------------------------------------------------
# End to end — one real package, read with git archive, a stub at the model's seat
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def recorded(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A synthetic recorded cycle: one document, one unit in tension."""
    root = tmp_path_factory.mktemp("probe3747-states")
    (root / "states").mkdir()
    (root / "states" / f"state_full_{DOC_ID}.json").write_text(
        json.dumps({"state": _state()}, ensure_ascii=False), encoding="utf-8"
    )
    (root / "panel.txt").write_text(f"# synthetic\n{DOC_ID}\n", encoding="utf-8")
    return root


@pytest.fixture(scope="module")
def head_tree(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """HEAD's package, materialised once: no checkout, the tree is not touched."""
    tree = tmp_path_factory.mktemp("probe3747-arm")
    probe.materialise("HEAD", tree)
    return tree


@pytest.fixture(scope="module")
def out_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Outside the repository: git cannot track it, and the guard accepts it."""
    return tmp_path_factory.mktemp("probe3747-out")


def test_the_child_builds_one_real_prompt_and_reads_the_author_back(
    recorded: Path, head_tree: Path, out_dir: Path
) -> None:
    result = out_dir / "child_plan.json"
    proc = _run(
        probe.ARM_COMMAND,
        "--mode",
        "plan",
        "--arm",
        "a",
        "--tree",
        str(head_tree),
        "--states-dir",
        str(recorded / "states"),
        "--panel-file",
        str(recorded / "panel.txt"),
        "--result",
        str(result),
    )
    payload = json.loads(result.read_text(encoding="utf-8"))
    assert proc.returncode == probe.EXIT_OK, payload
    assert payload["error"] is None and payload["refused"] is None
    [unit] = payload["units"]
    assert unit["key"] == "doc_A/arg_1" and unit["record"] == "fallacy_1"
    assert unit["calls"] == 1
    # The one-shot's ask is a taxonomy's breadth long: not a two-line prompt.
    assert unit["prompt_chars"] > 10_000
    assert unit["reader_control"] == "reported"
    assert UNIT_TEXT not in json.dumps(
        payload, ensure_ascii=False
    )  # no unit text in a result
    # Every module of the package the arm loaded came from the arm's tree.
    assert payload["isolation"]["strays"] == []
    assert payload["isolation"]["checkout_packages"] == sorted(
        payload["isolation"]["checkout_packages"]
    )
    # What a report's provenance names (#2353): a shape and versions. The
    # route is the seat's own — None on a seat with no key, never more than
    # a host and a model on one with a key.
    assert unit["words"] == len(UNIT_TEXT.split())
    assert payload["documents"] == ["doc_A"]
    assert payload["python"] == sys.version.split()[0]
    assert payload["sdk"]["semantic-kernel"]  # read from the install
    assert set(payload["sdk"]) <= set(probe.SDK_DISTRIBUTIONS)
    assert payload["route"] is None or set(payload["route"]) == {"provider", "model"}


def test_a_live_arm_whose_route_is_not_the_model_asked_stops_before_any_call(
    recorded: Path, head_tree: Path, out_dir: Path
) -> None:
    # The child is handed a route on purpose — a key that opens nothing and a
    # model that is not the one asked — so the outcome is this on every seat,
    # with or without a real key. The arm is refused on the route, before the
    # plan builds a prompt: never let through to a first call.
    result = out_dir / "child_live.json"
    env = dict(os.environ)
    env.pop("LLM_CACHE_MODE", None)
    env["ANTHROPIC_API_KEY"] = "not-a-key-" + NO_SUCH_MODEL
    env["ANTHROPIC_CHAT_MODEL_ID"] = "another-" + NO_SUCH_MODEL
    proc = _run(
        probe.ARM_COMMAND,
        "--mode",
        "live",
        "--arm",
        "b",
        "--tree",
        str(head_tree),
        "--states-dir",
        str(recorded / "states"),
        "--panel-file",
        str(recorded / "panel.txt"),
        "--result",
        str(result),
        "--model",
        NO_SUCH_MODEL,
        env=env,
    )
    payload = json.loads(result.read_text(encoding="utf-8"))
    assert proc.returncode == probe.EXIT_REFUSED, payload
    assert payload["refused"] and NO_SUCH_MODEL in payload["refused"]
    assert "another-" + NO_SUCH_MODEL in payload["refused"]
    assert not payload.get("units")  # the plan part built nothing: refused first
    assert "not-a-key-" not in json.dumps(payload)  # the key is never reported


def test_two_arms_at_one_revision_are_refused(recorded: Path, out_dir: Path) -> None:
    # The probe's born-red shape: on a main that does not carry #3753, the
    # two default arms are one and the same ask.
    proc = _run(
        "plan",
        "--states-dir",
        str(recorded / "states"),
        "--panel-file",
        str(recorded / "panel.txt"),
        "--out-dir",
        str(out_dir / "parent"),
        "--arm-a",
        "HEAD",
        "--arm-b",
        "HEAD",
    )
    assert proc.returncode == probe.EXIT_NOTHING
    assert "REFUSED" in proc.stdout and "SAME prompt on every unit" in proc.stdout
    assert "READY" not in proc.stdout
    for arm in probe.ARM_NAMES:  # both arms ran, both read their author back
        payload = json.loads(
            (out_dir / "parent" / f"plan_{arm}.json").read_text(encoding="utf-8")
        )
        [unit] = payload["units"]
        assert unit["calls"] == 1 and unit["reader_control"] == "reported"
    assert UNIT_TEXT not in proc.stdout
    # The materialised packages are gone once read: nothing of an arm stays.
    assert not list((out_dir / "parent" / "arms").glob("*/" + probe.PACKAGE))


def test_the_paid_command_carries_nothing_of_the_seat_that_planned(
    recorded: Path, out_dir: Path
) -> None:
    command = probe.paid_command(
        _args(
            states_dir=Path("argumentation_analysis/evaluation/results/x/states"),
            panel_file=Path("argumentation_analysis/evaluation/results/x/panel.txt"),
            out_dir=out_dir,
        )
    )
    assert "--confirm-spend" in command
    assert "--states-dir argumentation_analysis/evaluation/results/x/states" in command
    assert (
        "--panel-file argumentation_analysis/evaluation/results/x/panel.txt" in command
    )
    assert (
        f"--out-dir {out_dir.as_posix()}" in command
    )  # given: printed; a default: not
    assert "D:" not in command.replace(out_dir.as_posix(), "")
    default = probe.paid_command(_args(states_dir=Path("s")))
    assert (
        "--out-dir" not in default and "--draws" not in default
    )  # defaults are not restated
    assert "paid" in default


def test_the_paid_command_restates_what_was_named(
    recorded: Path, out_dir: Path
) -> None:
    command = probe.paid_command(
        _args(
            states_dir=Path("s"),
            arm_b="origin/fix/attribution-walk-definition-3747",
            draws=5,
            max_cost_usd=0.5,
        )
    )
    assert "--arm-b origin/fix/attribution-walk-definition-3747" in command
    assert "--draws 5" in command and "--max-cost-usd 0.5" in command
    assert "--arm-a" not in command


def test_a_revision_that_does_not_exist_is_refused() -> None:
    with pytest.raises(probe.Refused) as caught:
        probe.resolve_rev("no-such-revision-3747")
    assert "not a commit" in str(caught.value)


def test_clear_arm_touches_only_what_the_probe_made(tmp_path: Path) -> None:
    made = tmp_path / "made"
    (made / probe.PACKAGE).mkdir(parents=True)
    (made / probe.PACKAGE / "__init__.py").write_text("", encoding="utf-8")
    other = tmp_path / "other"  # a directory that is not a materialised arm
    other.mkdir()
    (other / "notes.txt").write_text("keep", encoding="utf-8")
    probe.clear_arm(made)
    probe.clear_arm(other)
    assert not made.exists()
    assert (other / "notes.txt").is_file()


def test_materialise_refuses_a_member_outside_the_package(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import io
    import tarfile

    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        info = tarfile.TarInfo("../escape.py")
        info.size = 4
        tar.addfile(info, io.BytesIO(b"x=1\n"))
    monkeypatch.setattr(probe, "resolve_rev", lambda rev: "0" * 40)
    monkeypatch.setattr(
        probe.subprocess,
        "run",
        lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=buffer.getvalue()),
    )
    with pytest.raises(probe.Refused) as caught:
        probe.materialise("x", tmp_path / "arm")
    assert "unexpected member" in str(caught.value)
    assert not (tmp_path / "escape.py").exists()


# ---------------------------------------------------------------------------
# The paired reading
# ---------------------------------------------------------------------------


def _live(reported: int, speaker: int = 0) -> Dict[str, Any]:
    draws = [{"move_author": "reported"}] * reported + [
        {"move_author": "speaker"}
    ] * speaker
    draws += [{"move_author": None}] * (probe.DEFAULT_DRAWS - len(draws))
    return {
        "rev": "b000000000",
        "units": [{"key": "doc_J/arg_9", "record": "fallacy_13", "draws": draws}],
    }


def test_the_reading_prints_the_counts_and_never_a_unit_text(
    capsys: pytest.CaptureFixture,
) -> None:
    arms = {"a": _live(3), "b": _live(1, 2)}
    assert probe.report(arms, _args()) == probe.EXIT_OK
    out = capsys.readouterr().out
    assert "doc_J/arg_9" in out
    assert "a: reported 3" in out and "b: speaker 2, reported 1" in out
    assert "`reported` on 1 of 3 draws under arm b" in out
    assert "does not hold" in out  # the dispatch's rule: 2 or more of 3
    assert UNIT_TEXT not in out


def test_the_rule_holds_on_two_of_three(capsys: pytest.CaptureFixture) -> None:
    assert probe.report({"a": _live(0), "b": _live(2, 1)}, _args()) == probe.EXIT_OK
    tail = capsys.readouterr().out.split("the dispatch's rule")[1]
    assert tail.startswith(" (2 or more of 3 draws `reported` under arm b) holds")


def test_the_rule_is_not_read_on_another_number_of_draws(
    capsys: pytest.CaptureFixture,
) -> None:
    arms = {"a": _live(0), "b": _live(2, 1)}
    arms["b"]["units"][0]["draws"] = arms["b"]["units"][0]["draws"][:2]
    probe.report(arms, _args(draws=2))
    assert "is not readable on these draws" in capsys.readouterr().out


def test_a_watched_document_without_exactly_one_unit_says_so(
    capsys: pytest.CaptureFixture,
) -> None:
    probe.report({"a": _live(0), "b": _live(0)}, _args(watch="doc_A"))
    assert "the rule is read on one" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# The render names what produced it (#2353)
# ---------------------------------------------------------------------------

MARKER = "NOT-A-KEY-3747"  # stands where a secret would travel if one leaked


def _paid_arms(costs: List[Optional[float]]) -> Dict[str, Dict[str, Any]]:
    """Two arms as the paid pass holds them: one unit, three draws, own spend."""
    arms: Dict[str, Dict[str, Any]] = {}
    for arm, cost in zip(probe.ARM_NAMES, costs):
        arms[arm] = {
            "rev": arm + "0" * 39,
            "asked": arm,
            "units": [
                {
                    "key": "doc_J/arg_9",
                    "record": "fallacy_13",
                    "words": 31,
                    "chars": 190,
                    "calls": 1,
                    "prompt_chars": 57_000,
                    "prompt_sha": arm,  # the two arms do not ask the same words
                    "inputs_sha": "same-inputs",
                    "reader_control": "reported",
                    "text": MARKER,  # what no header may carry
                    "draws": [{"move_author": "reported", "calls": 1}] * 3,
                }
            ],
            "usage": {
                "move_author_probe": {
                    "calls": 3,
                    "prompt_tokens": 57_000,
                    "completion_tokens": 600,
                },
                "computed_cost_usd": cost,
            },
            "route": {"provider": "api.anthropic.com", "model": probe.DEFAULT_MODEL},
            "python": "3.10.18",
            "sdk": {"semantic-kernel": "1.34.0"},
            "documents": ["doc_A", "doc_J"],
        }
    return arms


class TestTheRenderNamesWhatProducedIt:
    """A render opens with its provenance; a unit is a shape, never a text."""

    def test_the_report_opens_with_its_provenance(self) -> None:
        args = _args(states_dir=Path("states"))
        arms = _paid_arms([0.04, 0.05])
        tokens = ["paid", "--states-dir", "states", "--confirm-spend"]
        header = probe.provenance(args, arms, tokens)
        document = probe.report_document(args, arms, header)
        assert list(document)[0] == "provenance"
        assert document["provenance"] is header and document["arms"] is arms
        for key in (
            "instrument",
            "command",
            "code",
            "arms",
            "route",
            "python",
            "sdk",
            "llm_requests",
            "units",
            "unit_shapes",
        ):
            assert key in header, key
        # The exact command, the two arms, the resolved route by host.
        assert header["command"] == [
            "python",
            "scripts/panel/move_author_probe.py",
            *tokens,
        ]
        assert header["arms"] == {
            "a": {"asked": "a", "rev": "a" + "0" * 39},
            "b": {"asked": "b", "rev": "b" + "0" * 39},
        }
        assert header["route"]["resolved"] == {
            "provider": "api.anthropic.com",
            "model": probe.DEFAULT_MODEL,
        }
        assert header["route"]["documents"] == ["doc_A", "doc_J"]
        assert header["python"] == "3.10.18"
        assert header["sdk"] == {"semantic-kernel": "1.34.0"}
        assert header["llm_requests"] == 6  # 3 a draw on the accounting, two arms
        assert header["unit_shapes"] == [
            {
                "key": "doc_J/arg_9",
                "record": "fallacy_13",
                "words": 31,
                "chars": 190,
                "calls": 1,
            }
        ]
        assert MARKER not in json.dumps(header)  # a shape is a projection

    def test_the_measured_spend_is_the_sum_of_both_arms(self) -> None:
        args = _args(states_dir=Path("states"))
        arms = _paid_arms([0.04, 0.05])
        document = probe.report_document(
            args, arms, probe.provenance(args, arms, ["paid"])
        )
        # Each arm's child counts from zero: the pass spent 0.09, not the
        # last arm's 0.05.
        assert abs(document["measured_spend_usd"] - 0.09) < 1e-12
        assert abs(document["measured_spend_usd"] - 0.05) > 1e-9
        unpriced_arms = _paid_arms([0.04, None])
        unpriced = probe.report_document(
            args, unpriced_arms, probe.provenance(args, unpriced_arms, ["paid"])
        )
        assert unpriced["measured_spend_usd"] is None  # an unpriced arm is no zero
        assert probe.requests_of({}) == 0  # a plan made no request

    def test_the_header_reads_the_checkout_it_is_asked_about(
        self, tmp_path: Path
    ) -> None:
        repo = tmp_path / "repo"
        repo.mkdir()

        def git(*query: str) -> str:
            done = subprocess.run(
                ["git", "-C", str(repo), *query], capture_output=True, text=True
            )
            assert done.returncode == 0, done.stderr
            return done.stdout.strip()

        git("init", "-q")
        git(
            "-c",
            "user.name=probe",
            "-c",
            "user.email=probe@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "init",
        )
        head = git("rev-parse", "HEAD")
        args = _args(states_dir=Path("states"))
        arms = _paid_arms([0.0, 0.0])
        header = probe.provenance(args, arms, ["plan"], root=repo)
        assert header["code"]["head"] == head and header["code"]["dirty"] is False
        (repo / "untracked.txt").write_text("x", encoding="utf-8")
        header = probe.provenance(args, arms, ["plan"], root=repo)
        assert header["code"]["head"] == head and header["code"]["dirty"] is True
        # Not a repository: unknown is written as unknown, never as clean.
        header = probe.provenance(args, arms, ["plan"], root=tmp_path / "elsewhere")
        assert header["code"]["head"] is None and header["code"]["dirty"] is None
        assert "none" in probe.provenance_line(header)

    def test_a_route_is_named_by_its_host_and_never_by_what_it_carries(self) -> None:
        url = f"https://user:{MARKER}@api.anthropic.com/v1?api_key={MARKER}#{MARKER}"
        named = probe.route_name(url)
        assert named == "api.anthropic.com"
        assert MARKER not in named
        assert probe.route_name("https://openrouter.ai/api/v1") == "openrouter.ai"
        assert probe.route_name("") == "no-host"
        assert probe.route_name("not a url") == "no-host"

    def test_the_line_carries_the_header_and_no_unit_text(self) -> None:
        args = _args(states_dir=Path("states"))
        line = probe.provenance_line(
            probe.provenance(args, _paid_arms([0.04, 0.05]), ["paid"])
        )
        assert line.startswith("provenance: HEAD ")
        assert "instrument " in line and "python 3.10.18" in line
        assert "semantic-kernel 1.34.0" in line
        assert "arms a00000000 / b00000000" in line
        assert "api.anthropic.com answers as claude-haiku-5-5" in line
        assert "6 LLM request(s), 2 document(s), 1 unit(s) by word counts only" in line
        assert MARKER not in line
        none = probe.provenance_line(probe.provenance(args, {"a": {}}, ["plan"]))
        assert "no route configured" in none and "0 LLM request(s)" in none
        assert "no SDK read" in none

    def test_no_route_and_a_route_answering_as_another_model_are_refused(
        self,
    ) -> None:
        assert probe.route_refusal(None, NO_SUCH_MODEL) is not None
        assert "no LLM route" in probe.route_refusal(None, NO_SUCH_MODEL)
        other = {"provider": "api.anthropic.com", "model": "another-" + NO_SUCH_MODEL}
        why = probe.route_refusal(other, NO_SUCH_MODEL)
        assert why is not None and "answers as" in why
        assert (
            probe.route_refusal(
                {"provider": "api.anthropic.com", "model": NO_SUCH_MODEL}, NO_SUCH_MODEL
            )
            is None
        )

    def test_a_route_declared_without_its_key_is_no_route(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The resolver raises when a model is named without its key (#2322).
        # For the probe that is a seat without the route — a refusal naming
        # what is missing — never an arm that failed.
        import argumentation_analysis.core.llm_service as llm_service

        def raising() -> Any:
            raise ValueError(
                "ANTHROPIC_CHAT_MODEL_ID is set but ANTHROPIC_API_KEY is not"
            )

        monkeypatch.setattr(llm_service, "resolve_chat_endpoint", raising)
        assert probe.read_route() is None
        monkeypatch.setattr(
            llm_service,
            "resolve_chat_endpoint",
            lambda: ("", "https://api.anthropic.com/v1", "m"),
        )
        assert probe.read_route() is None  # an empty key is no key (#2281)
        monkeypatch.setattr(
            llm_service,
            "resolve_chat_endpoint",
            lambda: (MARKER, "https://api.anthropic.com/v1?x=" + MARKER, "m"),
        )
        route = probe.read_route()
        assert route == {"provider": "api.anthropic.com", "model": "m"}
        assert MARKER not in json.dumps(route)  # the key leaves the resolver here

    def test_a_plan_on_a_seat_without_the_route_is_refused(
        self, capsys: pytest.CaptureFixture, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The dry run says what the paid pass would be refused for — before
        # anything is materialised for it, not after.
        args = _args(states_dir=Path("states"))
        arms = _paid_arms([0.0, 0.0])
        monkeypatch.setattr(probe, "prepare", lambda args: (arms, None, probe.EXIT_OK))
        for route, expected in (
            (None, "REFUSED — no LLM route"),
            (
                {
                    "provider": "api.anthropic.com",
                    "model": "another-" + NO_SUCH_MODEL,
                },
                "REFUSED — the route answers as",
            ),
        ):
            arms["a"]["route"] = route
            code = probe.cmd_plan(args, ["plan", "--states-dir", "states"])
            out = capsys.readouterr().out
            assert code == probe.EXIT_REFUSED, out
            assert expected in out and "READY" not in out
            assert "provenance: " in out  # said after what the free run measured
        # The route the probe asks for: the dry run is ready.
        arms["a"]["route"] = {
            "provider": "api.anthropic.com",
            "model": probe.DEFAULT_MODEL,
        }
        assert probe.cmd_plan(args, ["plan", "--states-dir", "states"]) == probe.EXIT_OK
        assert "READY" in capsys.readouterr().out
