"""#3987: computed spend reports its scope and missing prices."""

import json

from scripts.panel import run_cycle


def _state(directory, name, usage):
    path = directory / f"state_full_{name}.json"
    path.write_text(json.dumps({"llm_usage": usage}), encoding="utf-8")


def test_pipeline_cost_names_priced_and_unpriced_calls(tmp_path):
    for i, cost in enumerate((0.2, 0.3, 0.5)):
        _state(
            tmp_path,
            str(i),
            {"computed_cost_usd": cost, "unpriced_calls": {"local": 1}},
        )
    result = run_cycle.computed_pipeline_spend(tmp_path, ["0", "1", "2"])
    assert result["computed_spent_usd"] == 1.0
    assert result["states_summed"] == 3
    assert result["unpriced_calls"] == {"local": 3}
    assert result["states_without_cost"] == []


def test_pipeline_missing_cost_does_not_claim_total(tmp_path):
    _state(tmp_path, "0", {"computed_cost_usd": 1.0})
    _state(tmp_path, "1", {})
    result = run_cycle.computed_pipeline_spend(tmp_path, ["0", "1"])
    assert result["computed_spent_usd"] is None
    assert result["states_without_cost"] == ["1"]


def test_stale_file_not_counted_as_harvested(tmp_path):
    _state(tmp_path, "0", {"computed_cost_usd": 1.0})
    _state(tmp_path, "1", {"computed_cost_usd": 99.0})
    result = run_cycle.computed_pipeline_spend(tmp_path, ["0", "1"], ["0"])
    assert result["computed_spent_usd"] is None
    assert result["states_expected"] == 2
    assert result["states_without_cost"] == ["1"]


def test_judge_cost_missing_is_unmeasured(tmp_path):
    judge = run_cycle.Judge(name="test", model="model")
    cfg = run_cycle.Config(
        tag="cycle",
        panel_file=tmp_path / "panel",
        zeroshot_dir=tmp_path,
        judges=[judge],
        passes=1,
        results_root=tmp_path,
    )
    directory = cfg.pass_dir(judge, 1)
    directory.mkdir()
    (directory / "a.json").write_text(
        json.dumps({"judge_cost": None}), encoding="utf-8"
    )
    result = run_cycle.judge_stage_spend(cfg, ["a"])
    assert result["status"] == "unmeasured"
    assert result["computed_spent_usd"] is None
    assert result["unpriced_records"] == 1
    (directory / "a.json").write_text(json.dumps({"judge_cost": 0.1}), encoding="utf-8")
    result = run_cycle.judge_stage_spend(cfg, ["a"])
    assert result["stored_records_cost_usd"] == 0.1
    assert result["computed_spent_usd"] is None
    assert result["status"] == "unmeasured"


def test_partial_pipeline_records_missing_document(tmp_path):
    from tests.unit.scripts.test_panel_cycle_3374 import PANEL, World

    world = World(tmp_path, stage="pipeline")
    world.pipeline_writes = PANEL[:1]
    original = world.write_kb

    def write_priced(doc, age_seconds=0.0):
        original(doc, age_seconds)
        world.kb_files(doc)[0].write_text(
            json.dumps({"llm_usage": {"computed_cost_usd": 1.0}}), encoding="utf-8"
        )

    world.write_kb = write_priced
    summary = world.run()
    spend = summary["pipeline"]["computed_spend"]
    assert summary["exit_code"] != 0
    assert spend["computed_spent_usd"] is None
    assert spend["states_expected"] == len(PANEL)
    assert spend["states_without_cost"] == list(PANEL[1:])


def test_pipeline_cost_survives_judge_invocation(tmp_path):
    from tests.unit.scripts.test_panel_cycle_3374 import PANEL, SYNC, World

    world = World(tmp_path, judges=(SYNC,), passes=1, stage="pipeline")
    original = world.write_kb

    def write_priced(doc, age_seconds=0.0):
        original(doc, age_seconds)
        state = world.kb_files(doc)[0]
        state.write_text(
            json.dumps({"llm_usage": {"computed_cost_usd": 0.25}}), encoding="utf-8"
        )

    world.write_kb = write_priced
    pipeline = world.run()
    assert pipeline["pipeline"]["computed_spend"]["states_summed"] == len(PANEL)
    record = json.loads(
        (world.cfg.cycle_dir / "pipeline.json").read_text(encoding="utf-8")
    )
    assert record["computed_spend"]["computed_spent_usd"] == 0.5
    events = [
        json.loads(line)
        for line in (world.cfg.cycle_dir / "status.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    assert (
        next(event for event in events if event["event"] == "pipeline")[
            "computed_spend"
        ]
        == record["computed_spend"]
    )
    world.cfg.stage = "judges"
    judged = world.run()
    assert judged["pipeline"]["computed_spend"] == record["computed_spend"]
    cycle = json.loads((world.cfg.cycle_dir / "cycle.json").read_text(encoding="utf-8"))
    assert cycle["pipeline"]["computed_spend"] == record["computed_spend"]
    assert cycle["judge_spend"]["status"] == "unmeasured"
    del record["computed_spend"]
    (world.cfg.cycle_dir / "pipeline.json").write_text(
        json.dumps(record), encoding="utf-8"
    )
    _state(world.cfg.states_dir, PANEL[0], {"computed_cost_usd": 9.0})
    replay = world.run()
    assert "computed_spend" not in replay["pipeline"]
    assert replay["current_states_computed_spend"]["computed_spent_usd"] == 9.25
    assert "unverified" in replay["current_states_computed_spend"]["provenance"]
