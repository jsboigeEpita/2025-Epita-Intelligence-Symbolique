"""The free Act III re-render tag — witnesses (#3560, item 104).

``scripts/panel/act3_rerender_tag.py`` derives a judgeable tag from a
recorded cycle by applying the production post-processing to each recorded
Act III: no model call, no new draw. These witnesses read what the tag holds
through the cycle's and the judge's own entry points — the preflight, the
pipeline record rule, the harvest, the judged text, the arm's health, the
arm's model, the pins — never an internal flag alone.

The evidence bundle is replaced by a fixed one: what is under witness is what
the instrument does with a finding, not how a state's formal axes are read
(that is ``act3_conclusion_plugin``'s own suite). The render contract and the
§4 gate are the real ones, and the fixture is built with them — so a
witness that says « the act is the recorded act followed by the section »
means what it says.

The corpus is never in a witness: the documents are opaque ids and the acts
are written here.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

import pytest

from argumentation_analysis.evaluation.sanitize_state import sanitize_state
from argumentation_analysis.reporting.restitution.act3_render_contract import (
    UNCOUNTED_SECTION_HEADING,
    apply_act3_render_contract,
    read_act3_render_contract,
    render_act3_count_line,
)
from scripts.panel import act3_rerender_tag as tag_mod
from scripts.panel import act_pins
from scripts.panel import act_replay_preflight as preflight_module
from scripts.panel import run_cycle

ARM_MODEL = "arm-model-of-the-source"
LENS = "le cadre de test"
CAPABILITY = "test_lens"
SOURCE_TAG = "src1"
TAG = "rerendered"

PROSE = (
    "Le discours tient sa conclusion sur un enchaînement de trois prémisses. "
    "La première est admise sans être défendue ; la seconde contredit la "
    "troisième. Le récit qui en sort est donc soutenu par ce que le texte ne "
    "dit pas, et l'auditoire lit cette réserve comme une méthode."
)
STATEMENT = "Retirer la première prémisse laisserait la conclusion sans justification."


def _evidence(raw: Any = None) -> SimpleNamespace:
    """One finding of one lens — the shape ``build_act3_evidence`` returns."""
    return SimpleNamespace(
        structured_findings=[
            SimpleNamespace(capability=CAPABILITY, label=LENS, statement=STATEMENT)
        ]
    )


COUNT_LINE = render_act3_count_line(read_act3_render_contract(PROSE, _evidence()))
#: An act recorded before #4115 ends with this line; the re-render drops it.
RECORDED = PROSE + "\n" + COUNT_LINE
SECTION = "\n\n" + UNCOUNTED_SECTION_HEADING + "\n\n" + f"- **{LENS}** — {STATEMENT}"
#: The act the tag holds: the recorded prose, then the section.
RE_RENDERED = PROSE + SECTION
#: A count line that no longer describes the evidence — the act the reader
#: received, and not the act today's contract would write.
STALE_LINE = COUNT_LINE.replace("1 constat formel", "2 constats formels")
STALE = PROSE + "\n" + STALE_LINE


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, obj: Any, newline: str = "\n") -> None:
    text = json.dumps(obj, ensure_ascii=False, indent=2)
    path.write_bytes(text.replace("\n", newline).encode("utf-8"))


def _usage() -> Dict[str, Any]:
    return {"models": {ARM_MODEL: 4}, "act3": {"calls": 4}}


def _inner_state(act3: str, notes: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    state: Dict[str, Any] = {
        # A nominative field: the sanitiser needs its salt to opacify it.
        "source_id": "source-de-test",
        "act1_framing": "Acte I de test : le cadrage du discours.",
        "act2_narrative": "Acte II de test : le récit de l'analyse.",
        "act3_conclusion": act3,
        "narrative_synthesis": "",
        "final_conclusion": "",
        "interpretive_question": "Quelle question de test poser ?",
        "identified_arguments": {},
        "llm_usage": _usage(),
        "errors": [],
    }
    if notes is not None:
        state["restitution_acts_degraded"] = {"act3_conclusion": dict(notes)}
    return state


class Cycle:
    """A recorded cycle, in ``tmp_path``: what the readers need, nothing more."""

    def __init__(self, root: Path, name: str = SOURCE_TAG) -> None:
        self.root = root / "results"
        self.name = name
        self.dir = self.root / "panel_cycles" / name
        (self.dir / "states").mkdir(parents=True)
        (self.dir / "signatures").mkdir(parents=True)
        self.docs: List[str] = []
        self.newline = "\n"

    def add(
        self,
        doc: str,
        act3: str = RECORDED,
        *,
        notes: Optional[Dict[str, str]] = None,
        nested: bool = False,
        mode: Optional[str] = None,
        classification: Optional[str] = None,
    ) -> "Cycle":
        inner = _inner_state(act3, notes)
        state: Dict[str, Any] = {"state": inner} if nested else dict(inner)
        signature: Dict[str, Any] = {
            "opaque_id": doc,
            "llm_usage": _usage(),
            "state": sanitize_state(inner),
            "outcome": {"status": "ok"},
        }
        if classification is not None:
            signature["document_classification"] = classification
        if mode is not None:
            signature["provenance"] = {"mode": mode}
        _write(self.dir / "states" / f"state_full_{doc}.json", state, self.newline)
        _write(
            self.dir / "signatures" / f"signature_{doc}.json", signature, self.newline
        )
        self.docs.append(doc)
        return self

    def finish(self, replay: Optional[Dict[str, Any]] = None) -> "Cycle":
        """The harvest record the cycle's readers require."""
        _write(
            self.dir / "pipeline.json",
            {
                "rc": 0,
                "stage": "pipeline",
                "head": "a" * 40,
                "head_after": "a" * 40,
                "harvest": {"copied": len(self.docs), "missing": 0, "stale": 0},
                "model_calls": 3,
            },
            self.newline,
        )
        if replay is not None:
            _write(self.dir / act_pins.REPORT, replay, self.newline)
        return self

    def snapshot(self) -> Dict[str, bytes]:
        """Every file the cycle holds, byte for byte."""
        return {
            path.relative_to(self.dir).as_posix(): path.read_bytes()
            for path in sorted(self.dir.rglob("*"))
            if path.is_file()
        }

    def run(self, tag: str = TAG, *, dry_run: bool = False) -> int:
        return tag_mod.run(
            self.dir,
            tag,
            self.root,
            [str(self.dir), "--tag", tag],
            dry_run=dry_run,
        )

    def tag_dir(self, tag: str = TAG) -> Path:
        return self.root / "panel_cycles" / tag


@pytest.fixture(autouse=True)
def seat(monkeypatch: pytest.MonkeyPatch) -> None:
    """A salt for the sanitiser's control, and one fixed finding to carry."""
    monkeypatch.setenv("OPAQUE_ID_SALT", "witness-salt-3560")
    monkeypatch.setattr(tag_mod, "build_act3_evidence", _evidence)


# ---------------------------------------------------------------------------
# The fixture itself
# ---------------------------------------------------------------------------


def test_the_fixture_carries_a_finding_the_gate_admits() -> None:
    """The section exists: without it, every witness below would pass on a
    re-render that added nothing."""
    after, motif = apply_act3_render_contract(RECORDED, _evidence())
    assert after == RE_RENDERED
    assert STATEMENT in after
    assert motif


# ---------------------------------------------------------------------------
# What the tag holds
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("nested", [False, True])
def test_the_tag_act_is_the_recorded_prose_followed_by_the_section(
    tmp_path: Path, nested: bool
) -> None:
    cycle = Cycle(tmp_path).add("doc_A", nested=nested).finish()
    before = cycle.snapshot()

    assert cycle.run() == 0

    tag_state = _json(cycle.tag_dir() / "states" / "state_full_doc_A.json")
    inner = tag_state["state"] if nested else tag_state
    assert inner[tag_mod.ACT] == RE_RENDERED
    # The source is never written to.
    assert cycle.snapshot() == before


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_the_tag_files_keep_the_format_they_were_recorded_in(
    tmp_path: Path, newline: str
) -> None:
    cycle = Cycle(tmp_path)
    cycle.newline = newline
    cycle.add("doc_A").finish()

    assert cycle.run() == 0

    source = (cycle.dir / "states" / "state_full_doc_A.json").read_bytes()
    tag = (cycle.tag_dir() / "states" / "state_full_doc_A.json").read_bytes()
    assert b"\r\n" in source if newline == "\r\n" else b"\r\n" not in source
    assert b"\r\n" in tag if newline == "\r\n" else b"\r\n" not in tag


def test_the_signature_keeps_the_arm_and_records_the_new_length(
    tmp_path: Path,
) -> None:
    cycle = Cycle(tmp_path).add("doc_A").finish()

    assert cycle.run() == 0

    source = _json(cycle.dir / "signatures" / "signature_doc_A.json")
    tag = _json(cycle.tag_dir() / "signatures" / "signature_doc_A.json")
    # The arm's model is the source's: the tag's acts ran under it (#3816).
    assert tag["llm_usage"] == source["llm_usage"]
    assert tag["opaque_id"] == source["opaque_id"]
    assert tag["state"]["act3_conclusion"] == {
        "length": len(RE_RENDERED),
        "stripped": True,
    }
    block = tag[tag_mod.BLOCK]
    assert block["model_calls"] == 0
    assert block["source_cycle"] == SOURCE_TAG
    assert block["fidelity"] == tag_mod.FIDELITY_OK
    assert block["status"] == tag_mod.RE_RENDERED


def test_the_pair_differs_by_the_act_and_its_notes_only(tmp_path: Path) -> None:
    cycle = Cycle(tmp_path).add("doc_A").finish()

    assert cycle.run() == 0

    source_state = _json(cycle.dir / "states" / "state_full_doc_A.json")
    tag_state = _json(cycle.tag_dir() / "states" / "state_full_doc_A.json")
    changed = {
        key
        for key in set(source_state) | set(tag_state)
        if source_state.get(key) != tag_state.get(key)
    }
    assert changed <= {tag_mod.ACT, tag_mod.DEGRADED}
    source_signature = _json(cycle.dir / "signatures" / "signature_doc_A.json")
    tag_signature = _json(cycle.tag_dir() / "signatures" / "signature_doc_A.json")
    changed = {
        key
        for key in set(source_signature) | set(tag_signature)
        if source_signature.get(key) != tag_signature.get(key)
    }
    assert changed == {"state", tag_mod.BLOCK}
    changed = {
        key
        for key in set(source_signature["state"]) | set(tag_signature["state"])
        if source_signature["state"].get(key) != tag_signature["state"].get(key)
    }
    assert changed == {tag_mod.ACT, tag_mod.DEGRADED}


def test_the_notes_are_filed_as_production_files_them(tmp_path: Path) -> None:
    """The contract's motif lands under the act's own notes, in the state and
    in the signature — the two places production writes it."""
    cycle = Cycle(tmp_path).add("doc_A").finish()

    assert cycle.run() == 0

    tag_state = _json(cycle.tag_dir() / "states" / "state_full_doc_A.json")
    notes = tag_state[tag_mod.DEGRADED]["act3_conclusion"]
    assert tag_mod.MOTIF_KEY in notes
    assert "constat formel" in notes[tag_mod.MOTIF_KEY]
    tag_signature = _json(cycle.tag_dir() / "signatures" / "signature_doc_A.json")
    assert tag_signature["state"][tag_mod.DEGRADED] == tag_state[tag_mod.DEGRADED]


# ---------------------------------------------------------------------------
# The judges stage reads it
# ---------------------------------------------------------------------------


def test_the_judges_stage_gates_read_the_tag(tmp_path: Path) -> None:
    cycle = Cycle(tmp_path).add("doc_A").add("doc_B").finish()

    assert cycle.run() == 0

    cfg = run_cycle.Config(
        tag=TAG,
        panel_file=cycle.tag_dir() / "unused-panel.txt",
        zeroshot_dir=cycle.tag_dir() / "unused-zeroshot",
        results_root=cycle.root,
        stage="judges",
    )
    record = run_cycle.recorded_pipeline(cfg)
    assert record is not None
    assert run_cycle.pipeline_problem(record) is None
    assert run_cycle.unharvested(cfg, ["doc_A", "doc_B"]) == []
    verdict = preflight_module.preflight(
        cycle.tag_dir(), cycle.tag_dir().parent / ".probe", ["doc_A", "doc_B"]
    )
    unexpected = [
        problem.as_dict()
        for problem in verdict.problems
        if not (
            problem.kind == preflight_module.RECORD_MISSING
            and problem.detail == preflight_module.CYCLE_RECORD
        )
    ]
    assert unexpected == []
    assert verdict.pairs_ok == 2


def test_the_judged_text_is_the_source_s_with_the_act_in_place(tmp_path: Path) -> None:
    from scripts.dataset import judge_panel as judged

    cycle = Cycle(tmp_path).add("doc_A").finish()

    assert cycle.run() == 0

    source_state = _json(cycle.dir / "states" / "state_full_doc_A.json")
    source_signature = _json(cycle.dir / "signatures" / "signature_doc_A.json")
    tag_state = _json(cycle.tag_dir() / "states" / "state_full_doc_A.json")
    tag_signature = _json(cycle.tag_dir() / "signatures" / "signature_doc_A.json")
    source_text = judged.pipeline_text_from_state(source_state, source_signature)
    tag_text = judged.pipeline_text_from_state(tag_state, tag_signature)
    # The act stands in its own block: the text is the source's, with the
    # section where the count line was, and nothing else.
    assert SECTION in tag_text
    assert SECTION not in source_text
    assert COUNT_LINE in source_text and COUNT_LINE not in tag_text
    assert tag_text.replace(RE_RENDERED, RECORDED, 1) == source_text


def test_the_arm_s_health_reads_as_the_source_s(tmp_path: Path) -> None:
    from scripts.dataset import judge_panel as judged

    cycle = Cycle(tmp_path).add("doc_A").finish()

    assert cycle.run() == 0

    source_state = _json(cycle.dir / "states" / "state_full_doc_A.json")
    source_signature = _json(cycle.dir / "signatures" / "signature_doc_A.json")
    tag_state = _json(cycle.tag_dir() / "states" / "state_full_doc_A.json")
    tag_signature = _json(cycle.tag_dir() / "signatures" / "signature_doc_A.json")
    source_health = judged.arm_health(source_state, source_signature)
    tag_health = judged.arm_health(tag_state, tag_signature)
    # The refusal threshold and the descriptive readings are the source's.
    assert tag_health["pipeline_degraded"] == source_health["pipeline_degraded"]
    assert tag_health["empty_acts"] == source_health["empty_acts"]
    assert tag_health["cut_acts"] == source_health["cut_acts"]
    # The act's own report is expected to appear: production files the motif.
    assert tag_health["acts_degraded_reported"] is True
    assert source_health["acts_degraded_reported"] is False


def test_the_arm_s_model_reads_as_the_source_s(tmp_path: Path) -> None:
    from scripts.dataset import judge_panel as judged

    cycle = Cycle(tmp_path).add("doc_A").finish()

    assert cycle.run() == 0

    assert judged.arm_model_reading(
        cycle.tag_dir() / "signatures", ["doc_A"]
    ) == judged.arm_model_reading(cycle.dir / "signatures", ["doc_A"])


def test_the_pin_rows_are_the_source_s_verbatim(tmp_path: Path) -> None:
    """The presence-only reading the c23a tags carry — the tag reads as the
    source's, and the source's record is not copied as a whole."""
    replay = {
        "instrument": "scripts/panel/replay_acts.py",
        "gate": {
            "notes": {
                "pins": {
                    act_pins.ACTING_PINS[0]: {"seat": True},
                    act_pins.ACTING_PINS[1]: {"seat": False},
                }
            }
        },
        "renders": [{"doc": "doc_A", "chars": 10}],
    }
    cycle = Cycle(tmp_path).add("doc_A").finish(replay=replay)

    assert cycle.run() == 0

    source_reading = act_pins.tag_pins(cycle.dir)
    tag_reading = act_pins.tag_pins(cycle.tag_dir())
    assert tag_reading.pins == source_reading.pins
    assert tag_reading.source == source_reading.source
    carrier = _json(cycle.tag_dir() / act_pins.REPORT)
    assert carrier["gate"]["notes"]["pins"] == replay["gate"]["notes"]["pins"]
    # Nothing else of the source's record travelled: no act was replayed here.
    assert "renders" not in carrier
    assert carrier["model_calls"] == 0


def test_a_by_value_pin_block_is_carried_verbatim(tmp_path: Path) -> None:
    block = act_pins.record(
        {name: act_pins.Pin(set=False) for name in act_pins.ACTING_PINS}
    )
    cycle = Cycle(tmp_path).add("doc_A").finish(replay={act_pins.FIELD: block})

    assert cycle.run() == 0

    carrier = _json(cycle.tag_dir() / act_pins.REPORT)
    assert carrier[act_pins.FIELD] == block
    assert act_pins.tag_pins(cycle.tag_dir()).pins == act_pins.tag_pins(cycle.dir).pins


# ---------------------------------------------------------------------------
# The record refuses first
# ---------------------------------------------------------------------------


def test_the_record_refuses_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The tag says rc 1 until it has been read back: the judges stage stops
    on it if the run dies."""
    cycle = Cycle(tmp_path).add("doc_A").finish()
    seen: Dict[str, Any] = {}
    original = tag_mod.self_check

    def spy(destination, source, docs, rows, candidate, results_root):  # type: ignore[no-untyped-def]
        seen["record"] = _json(destination / tag_mod.PIPELINE_RECORD)
        seen["pairs_on_disk"] = all(
            (destination / "states" / f"state_full_{doc}.json").is_file()
            and (destination / "signatures" / f"signature_{doc}.json").is_file()
            for doc in docs
        )
        return original(destination, source, docs, rows, candidate, results_root)

    monkeypatch.setattr(tag_mod, "self_check", spy)

    assert cycle.run() == 0

    at_check = seen["record"]
    assert at_check["rc"] == 1
    assert at_check["self_checked"] is False
    assert seen["pairs_on_disk"] is True
    final = _json(cycle.tag_dir() / tag_mod.PIPELINE_RECORD)
    assert final["rc"] == 0
    assert final["self_checked"] is True
    assert final["model_calls"] == 0


# ---------------------------------------------------------------------------
# What is refused, and named
# ---------------------------------------------------------------------------


def test_a_fidelity_failed_act_is_refused_named_and_copied_as_recorded(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cycle = Cycle(tmp_path).add("doc_A").add("doc_B", act3=STALE).finish()
    before = cycle.snapshot()

    assert cycle.run() == 0

    out = capsys.readouterr().out
    assert "refused, copied as recorded: s1" in out
    assert "fidelity FAILED" in out
    record = _json(cycle.tag_dir() / tag_mod.PIPELINE_RECORD)
    assert record["rerender"]["refused"] == 1
    assert record["rerender"]["re_rendered"] == 1
    # The refused document keeps the pair the reader received.
    assert _json(cycle.tag_dir() / "states" / "state_full_doc_B.json") == _json(
        cycle.dir / "states" / "state_full_doc_B.json"
    )
    assert _json(cycle.tag_dir() / "signatures" / "signature_doc_B.json") == _json(
        cycle.dir / "signatures" / "signature_doc_B.json"
    )
    assert cycle.snapshot() == before


def test_an_engine_record_is_copied_as_recorded_and_named(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A record another engine produced has no acts to re-render: the section
    would not reach the judge, so the pair is copied and the reason named."""
    cycle = Cycle(tmp_path).add("doc_A", mode="conversation_real").add("doc_B").finish()

    assert cycle.run() == 0

    out = capsys.readouterr().out
    assert "the judged text is not built from the acts" in out
    record = _json(cycle.tag_dir() / tag_mod.PIPELINE_RECORD)
    assert record["rerender"]["refused"] == 1
    assert record["rerender"]["re_rendered"] == 1
    assert tag_mod.BLOCK not in _json(
        cycle.tag_dir() / "signatures" / "signature_doc_A.json"
    )
    assert _json(cycle.tag_dir() / "states" / "state_full_doc_A.json") == _json(
        cycle.dir / "states" / "state_full_doc_A.json"
    )
    assert _json(cycle.tag_dir() / "signatures" / "signature_doc_A.json") == _json(
        cycle.dir / "signatures" / "signature_doc_A.json"
    )


def test_a_document_with_no_act_is_copied_unchanged(tmp_path: Path) -> None:
    cycle = Cycle(tmp_path).add("doc_A").add("doc_B", act3="").finish()

    assert cycle.run() == 0

    record = _json(cycle.tag_dir() / tag_mod.PIPELINE_RECORD)
    assert record["rerender"]["re_rendered"] == 1
    assert record["rerender"]["copied"] == 1
    assert record["rerender"]["refused"] == 0
    report = _json(cycle.tag_dir() / tag_mod.REPORT)
    rows = {row["doc"]: row for row in report["documents"]}
    assert rows["doc_B"]["fidelity"] == tag_mod.NO_ACT
    assert rows["doc_B"]["status"] == tag_mod.COPIED


def test_nothing_to_re_render_exits_2_and_writes_nothing(tmp_path: Path) -> None:
    """An act that already carries the section has nothing to add: the run
    says so and leaves no tag behind."""
    already, _motif = apply_act3_render_contract(RECORDED, _evidence())
    cycle = Cycle(tmp_path).add("doc_A", act3=already).finish()

    assert cycle.run() == 2

    assert not cycle.tag_dir().exists()


def test_an_existing_tag_is_never_overwritten(tmp_path: Path) -> None:
    cycle = Cycle(tmp_path).add("doc_A").finish()
    cycle.tag_dir().mkdir(parents=True)
    sentinel = cycle.tag_dir() / "kept.txt"
    sentinel.write_bytes(b"ce que la passe a laissee")

    assert cycle.run() == 1

    assert sentinel.read_bytes() == b"ce que la passe a laissee"


def test_a_head_that_moved_refuses_the_tag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cycle = Cycle(tmp_path).add("doc_A").finish()
    heads = iter(["b" * 40, "c" * 40])
    monkeypatch.setattr(tag_mod, "_head", lambda: next(heads))

    assert cycle.run() == 1

    record = _json(cycle.tag_dir() / tag_mod.PIPELINE_RECORD)
    assert record["rc"] == 1
    assert record["self_checked"] is False
    assert "HEAD moved during the re-render" in record["refused"]


def test_a_dry_run_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cycle = Cycle(tmp_path).add("doc_A").finish()
    before = cycle.snapshot()

    assert cycle.run(dry_run=True) == 0

    assert not cycle.tag_dir().exists()
    assert cycle.snapshot() == before
    out = capsys.readouterr().out
    assert "(dry run: nothing is written)" in out
    assert "acts re-rendered: 1" in out


# ---------------------------------------------------------------------------
# The controls that stop the run
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("nested", [False, True])
def test_a_signature_left_at_the_old_length_refuses_before_the_tag_exists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, nested: bool
) -> None:
    """The signature records what the sanitiser writes for the state: a
    signature that keeps the old length is not the signature of the new act,
    and the tag is refused before it exists."""
    cycle = Cycle(tmp_path).add("doc_A", nested=nested).finish()
    original = tag_mod.rewritten_pair

    def stale(state, signature, after, notes, row, **kwargs):  # type: ignore[no-untyped-def]
        new_state, new_signature = original(
            state, signature, after, notes, row, **kwargs
        )
        new_signature["state"] = dict(signature["state"])
        return new_state, new_signature

    monkeypatch.setattr(tag_mod, "rewritten_pair", stale)

    assert cycle.run() == 1

    assert not cycle.tag_dir().exists()


def test_a_control_that_cannot_run_stops_before_the_tag_exists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """No salt, no control: the run says the seat is at fault, and no
    document is refused for a reason that is not its own."""
    cycle = Cycle(tmp_path).add("doc_A").finish()
    monkeypatch.delenv("OPAQUE_ID_SALT", raising=False)

    assert cycle.run() == 1

    out = capsys.readouterr().out
    assert "a control could not run on this seat" in out
    assert not cycle.tag_dir().exists()


def test_a_judged_text_that_is_not_isolated_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A prose the contract never wrote, slipped into the act: the tag is
    refused and the reason named."""
    cycle = Cycle(tmp_path).add("doc_A").finish()
    original = tag_mod.rewritten_pair

    def drifting(state, signature, after, notes, row, **kwargs):  # type: ignore[no-untyped-def]
        new_state, new_signature = original(
            state, signature, after, notes, row, **kwargs
        )
        # The contract rewrites the prose the writer wrote.
        drifted = PROSE + " Une phrase de trop." + after[len(PROSE) :]
        inner = (
            new_state["state"]
            if isinstance(new_state.get("state"), dict)
            else new_state
        )
        inner[tag_mod.ACT] = drifted
        entry = new_signature["state"][tag_mod.ACT]
        new_signature["state"][tag_mod.ACT] = {**entry, "length": len(drifted)}
        return new_state, new_signature

    monkeypatch.setattr(tag_mod, "rewritten_pair", drifting)

    assert cycle.run() == 1

    record = _json(cycle.tag_dir() / tag_mod.PIPELINE_RECORD)
    assert record["rc"] == 1
    assert record["self_checked"] is False
    report = _json(cycle.tag_dir() / tag_mod.REPORT)
    assert any(
        "not the source's with the re-rendered act in place" in problem
        for problem in report["problems"]
    )


def test_an_output_path_git_would_track_is_refused(tmp_path: Path) -> None:
    """The tag carries corpus text: a path git would track is refused — and
    nothing is written there."""
    from scripts.panel import _common as c

    cycle = Cycle(tmp_path).add("doc_A").finish()
    results_root = c.REPO_ROOT / "docs" / "witness-3560"

    assert tag_mod.run(cycle.dir, TAG, results_root, [str(cycle.dir)]) == 1

    assert not (results_root / "panel_cycles" / TAG).exists()


# ---------------------------------------------------------------------------
# Privacy, and the usage faults
# ---------------------------------------------------------------------------


def test_the_output_and_the_report_carry_no_act_text(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cycle = Cycle(tmp_path).add("doc_A").finish()

    assert cycle.run() == 0

    out = capsys.readouterr().out
    report = json.dumps(_json(cycle.tag_dir() / tag_mod.REPORT), ensure_ascii=False)
    for text in (out, report):
        assert PROSE not in text
        assert STATEMENT not in text
        assert PROSE[10:60] not in text
        assert STATEMENT[10:40] not in text


def test_the_usage_faults_exit_2(tmp_path: Path) -> None:
    """A command line that cannot run says so and writes nothing. The results
    root is named on every call: the default is the checkout's own."""
    cycle = Cycle(tmp_path).add("doc_A").finish()
    root = ["--results-root", str(cycle.root)]
    existing = cycle.tag_dir()
    existing.mkdir(parents=True)

    assert tag_mod.main([]) == 2
    assert tag_mod.main([str(cycle.dir)]) == 2
    assert tag_mod.main([str(cycle.dir), "--tag"]) == 2
    assert tag_mod.main([str(cycle.dir / "states"), "--tag", TAG, *root]) == 2
    assert tag_mod.main([str(cycle.dir), "--tag", SOURCE_TAG, *root]) == 2
    assert sorted(path.name for path in existing.iterdir()) == []


# ---------------------------------------------------------------------------
# The mutation controls
# ---------------------------------------------------------------------------


def test_mutation_control_the_fidelity_refusal_neutralised_lets_the_stale_act_through(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The refusal witness above measures the rule: with the refusal
    neutralised, the stale act is re-rendered and the count of refusals
    drops to zero."""
    strict = tag_mod.read_one

    def lenient(raw, label, doc):  # type: ignore[no-untyped-def]
        row = strict(raw, label, doc)
        if row.gap != tag_mod.GAP_FIDELITY:
            return row
        after, motif = apply_act3_render_contract(str(raw[tag_mod.ACT]), _evidence())
        row.status, row.gap = tag_mod.RE_RENDERED, ""
        row.notes = tag_mod.production_notes(
            raw, motif, SimpleNamespace(band="PASS", reasons=[])
        )
        row.rendered = after
        return row

    cycle = Cycle(tmp_path).add("doc_A").add("doc_B", act3=STALE).finish()
    monkeypatch.setattr(tag_mod, "read_one", lenient)

    assert cycle.run() == 0

    record = _json(cycle.tag_dir() / tag_mod.PIPELINE_RECORD)
    assert record["rerender"]["refused"] == 0
    assert record["rerender"]["re_rendered"] == 2
    tag_state = _json(cycle.tag_dir() / "states" / "state_full_doc_B.json")
    assert tag_state[tag_mod.ACT] != STALE
