"""#341 — the live act replay rewrites the transverse synthesis, on demand.

The replay of ``scripts/panel/act_replay_live.py`` re-ran the three acts and
left the run's transverse synthesis (``deep_synthesis`` →
``state.narrative_synthesis``) as the record had it: the judged text then
carried the synthesis of the recorded run, and a c29b that rewrote the acts
kept the phrases the synthesis had already removed.

The option this file witnesses is **off by default** and, when on, rewrites
the synthesis **by the same call as the run** — the phase is kept in the
subset, it is paid for by the same provider, and the judged text takes the
new one.

Five claims, each with its control:

* **Off by default.** The synthesis's provider is never called and the tag
  keeps the record's synthesis byte for byte.
* **On, the phase is paid for.** The provider is called once per document,
  and the tag carries the new synthesis.
* **The judged text takes the new one.** The text the judge reads is built
  from the tag's state, and it prints the new synthesis, not the record's.
* **The instrument still gives the record back.** The identity control
  answers the phase with the record's own synthesis, so the bytes come back
  equal with the option on.
* **The bound announces it.** The synthesis's calls join the announced bound
  instead of being spent behind it, and the recorded path (the free one)
  refuses the flag rather than ignoring it.

Invented record, in-process providers, no key, no corpus, no model call.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any, Dict

import pytest

from scripts.panel import _common as c
from scripts.panel import act_replay_live as live
from tests.unit.scripts.panel import test_act_replay_live_3658 as harness

DOCS = harness.DOCS
MARK = harness.MARK
REPLAYED_MARK = harness.REPLAYED_MARK
WORKFLOW = harness.WORKFLOW

#: What the synthesis's provider answers when the replay runs it.
NEW_SYNTHESIS = f"{REPLAYED_MARK} : synthèse rejouée par le témoin."


class _Rig(harness._Rig):
    """The #3658 rig, with the synthesis's provider added.

    The provider exists even when the option is off: a witness that a phase
    was NOT called is only worth something if the phase could have been.
    """

    def __init__(self, payloads: Dict[str, Dict[str, Any]]) -> None:
        payloads = dict(payloads)
        # the registry copies the providers it is given: the synthesis's
        # provider has to be in the payloads, not added afterwards.
        payloads[live.SYNTHESIS_PHASE] = {
            "grounded_synthesis": NEW_SYNTHESIS,
            "status": "completed",
            "degraded": False,
            "degraded_reasons": {},
        }
        super().__init__(payloads)


@pytest.fixture(scope="module")
def base() -> live.Runtime:
    """The real pipeline objects, re-pointed at in-process providers."""
    return dataclasses.replace(
        live.build_runtime(WORKFLOW),
        registry=harness._Registry({act: harness._Provider() for act in c.ACTS}),
    )


@pytest.fixture()
def rig(base: live.Runtime) -> tuple:
    harness_rig = _Rig(harness.live_payloads())
    runtime = dataclasses.replace(
        base,
        registry=harness_rig.registry,
        usage_reset=harness_rig.reset,
        usage_read=harness_rig.usage,
    )
    return runtime, harness_rig


@pytest.fixture(autouse=True)
def salt(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPAQUE_ID_SALT", harness.SALT)


def _replay(
    runtime: live.Runtime,
    cycle: Path,
    tag: Path,
    tmp_path: Path,
    **kwargs: Any,
) -> Dict[str, Any]:
    return live.run(
        cycle,
        tag,
        list(DOCS),
        ["--acts", "live"],
        observed=harness.seat(),
        runtime=runtime,
        results_root=tmp_path,
        **kwargs,
    )


def _state(tag: Path, doc: str) -> Dict[str, Any]:
    return json.loads(
        (tag / "states" / f"state_full_{doc}.json").read_text(encoding="utf-8")
    )


def _signature(tag: Path, doc: str) -> Dict[str, Any]:
    return json.loads(
        (tag / "signatures" / f"signature_{doc}.json").read_text(encoding="utf-8")
    )


# ---------------------------------------------------------------------------
# 1. Off by default: the synthesis is the record's
# ---------------------------------------------------------------------------


def test_the_synthesis_is_left_alone_by_default(tmp_path: Path, rig: tuple) -> None:
    runtime, harness_rig = rig
    cycle = harness.build_cycle(tmp_path)
    tag = tmp_path / "panel_cycles" / "tag1"

    report = _replay(runtime, cycle, tag, tmp_path)

    assert report["ok"] is True, report.get("refused")
    assert report["synthesis"] is False
    # the witness: the phase could have been called, and was not
    assert harness_rig.providers[live.SYNTHESIS_PHASE].total == 0
    for doc in DOCS:
        state = _state(tag, doc)
        assert state["narrative_synthesis"] == f"{MARK} : synthèse inventée pour {doc}."


# ---------------------------------------------------------------------------
# 2. On: the phase runs again, by the same call as the run
# ---------------------------------------------------------------------------


def test_the_option_rewrites_the_synthesis_by_the_same_call(
    tmp_path: Path, rig: tuple
) -> None:
    runtime, harness_rig = rig
    cycle = harness.build_cycle(tmp_path)
    tag = tmp_path / "panel_cycles" / "tag1"

    report = _replay(runtime, cycle, tag, tmp_path, synthesis=True)

    assert report["ok"] is True, report.get("refused")
    assert report["synthesis"] is True
    # one call per document, by the provider that serves the phase
    assert harness_rig.providers[live.SYNTHESIS_PHASE].total == len(DOCS)
    for doc in DOCS:
        state = _state(tag, doc)
        assert state["narrative_synthesis"] == NEW_SYNTHESIS


def test_the_judged_text_takes_the_new_synthesis(tmp_path: Path, rig: tuple) -> None:
    """The text the judge reads is built from the tag's state: the new
    synthesis is what it prints."""
    from scripts.dataset.render_campaign_reading_folder import arm_text_from_state

    runtime, _ = rig
    cycle = harness.build_cycle(tmp_path)
    tag = tmp_path / "panel_cycles" / "tag1"

    report = _replay(runtime, cycle, tag, tmp_path, synthesis=True)
    assert report["ok"] is True, report.get("refused")

    for doc in DOCS:
        state = _state(tag, doc)
        signature = _signature(tag, doc)
        text = arm_text_from_state(state, signature)
        assert NEW_SYNTHESIS in text
        assert f"{MARK} : synthèse inventée pour {doc}." not in text
        assert "### Synthèse narrative" in text


# ---------------------------------------------------------------------------
# 3. The instrument still gives the record back
# ---------------------------------------------------------------------------


def test_the_control_gives_the_record_back_with_the_synthesis_on(
    tmp_path: Path, rig: tuple
) -> None:
    """The identity control answers the phase with the record's own
    synthesis: the bytes come back equal, the option on."""
    runtime, _ = rig
    cycle = harness.build_cycle(tmp_path)
    tag = tmp_path / "panel_cycles" / "tag1"

    report = _replay(runtime, cycle, tag, tmp_path, synthesis=True)

    assert report["control"]["ok"] is True, report["control"]
    for row in report["control"]["rows"]:
        assert row["ok"] is True
        assert row["synthesis"]["changed"] is False
        assert row["synthesis"]["chars"] == row["synthesis"]["recorded_chars"]


# ---------------------------------------------------------------------------
# 4. The bound announces the synthesis's calls
# ---------------------------------------------------------------------------


def test_the_bound_announces_the_synthesis_calls(tmp_path: Path, rig: tuple) -> None:
    runtime, _ = rig
    cycle = harness.build_cycle(tmp_path)
    tag = tmp_path / "panel_cycles" / "tag1"

    report = _replay(runtime, cycle, tag, tmp_path, synthesis=True)

    assert report["ok"] is True, report.get("refused")
    assert report["counts"]["call_bound"] == len(DOCS) * (
        harness.CALLS_PER_DOCUMENT + live.SYNTHESIS_CALLS_PER_DOCUMENT
    )


def test_the_bound_is_the_one_of_the_acts_when_the_option_is_off(
    tmp_path: Path, rig: tuple
) -> None:
    runtime, _ = rig
    cycle = harness.build_cycle(tmp_path)
    tag = tmp_path / "panel_cycles" / "tag1"

    report = _replay(runtime, cycle, tag, tmp_path)

    assert report["counts"]["call_bound"] == len(DOCS) * harness.CALLS_PER_DOCUMENT


# ---------------------------------------------------------------------------
# 5. The recorded path refuses the flag
# ---------------------------------------------------------------------------


def test_the_recorded_path_refuses_the_option(tmp_path: Path) -> None:
    """The free path replays the recorded acts: it has no synthesis to
    rewrite, so it refuses the flag instead of ignoring it."""
    from scripts.panel import replay_acts

    with pytest.raises(SystemExit) as excinfo:
        replay_acts.main(
            [
                "--cycle-dir",
                str(tmp_path / "c1"),
                "--dest",
                str(tmp_path / "panel_cycles" / "tag1"),
                "--synthesis",
            ]
        )
    assert excinfo.value.code == 2


def test_the_live_path_accepts_the_option(tmp_path: Path) -> None:
    """The flag belongs to the live path, and it is carried to it: argparse
    does not refuse it, the run's own preflight does (there is no cycle
    here)."""
    from scripts.panel import replay_acts

    code = replay_acts.main(
        [
            "--cycle-dir",
            str(tmp_path / "c1"),
            "--dest",
            str(tmp_path / "panel_cycles" / "tag1"),
            "--acts",
            "live",
            "--synthesis",
            "--doc-ids",
            "doc_t1",
        ]
    )
    # a code, not argparse's SystemExit: the flag was accepted
    assert isinstance(code, int)
    assert code != 0
