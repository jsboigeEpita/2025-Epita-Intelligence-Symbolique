"""#4040 — the replay that shows the acts do not read the neural fallacy phase."""

import json

from scripts.panel import neural_phase_removal_replay as replay

#: Invented text: nothing here comes from any corpus.
STATE = {
    "raw_text": "Les horaires doivent changer. Ceux qui refusent ne lisent rien.",
    "identified_arguments": {"arg_1": "Les horaires doivent changer."},
    "identified_fallacies": {
        "fallacy_1": {
            "type": "Attaque personnelle",
            "justification": "vise les opposants",
            "target_argument_id": "arg_1",
        }
    },
    "neural_fallacy_scores": [{"id": "nf_1", "label": "ad_hominem"}],
    "neural_phase_status": "ran",
    "formal_synthesis_reports": [
        {"summary": "neural: 1", "phase_results": {"neural_detect": {"n": 1}}}
    ],
    "workflow_results": {
        "spectacular_analysis": {
            "phases": {"neural_detect": {"status": "completed"}},
            "degraded_phases": ["neural_detect"],
        }
    },
    "llm_usage": {"neural_detect": {"calls": 1}},
}


def test_every_trace_of_the_phase_is_removed():
    state = replay.without_neural_phase(STATE)

    assert state["neural_fallacy_scores"] == []
    assert state["neural_phase_status"] is None
    assert state["formal_synthesis_reports"][0]["phase_results"] == {}
    assert state["formal_synthesis_reports"][0]["summary"] == replay.SUMMARY_SENTINEL
    record = state["workflow_results"]["spectacular_analysis"]
    assert record == {"phases": {}, "degraded_phases": []}
    assert state["llm_usage"] == {}
    assert STATE["neural_phase_status"] == "ran", "the source state is not touched"


def test_the_acts_read_the_control_and_not_the_neural_phase():
    recorded = replay.act_inputs(STATE)

    assert not replay.differing_acts(
        recorded, replay.act_inputs(replay.without_neural_phase(STATE))
    )
    assert replay.differing_acts(
        recorded, replay.act_inputs(replay.without_fallacies(STATE))
    )


def test_the_command_counts_and_refuses_an_empty_folder(tmp_path, capsys):
    assert replay.main([str(tmp_path)]) == 2

    (tmp_path / "state_full_doc_x.json").write_text(json.dumps(STATE), encoding="utf-8")

    assert replay.main([str(tmp_path)]) == 0
    printed = capsys.readouterr().out
    assert "states read: 1; with neural detections: 1" in printed
    assert "control (hierarchical fallacies removed): an act differs on 1" in printed
    assert "doc_x" not in printed
