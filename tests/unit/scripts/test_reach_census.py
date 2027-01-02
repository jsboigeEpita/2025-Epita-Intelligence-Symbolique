"""Synthetic witnesses for the contribution reach census (#3549)."""

import json
import subprocess
import sys

JTMS = "1.4.1-JTMS"
GOVERNANCE = "2.1.6_multiagent_governance_prototype"


def _census(cycle_dir):
    return subprocess.run(
        [
            sys.executable,
            "scripts/audit/reach_census.py",
            "--cycle-dir",
            str(cycle_dir),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def _write_cycle(cycle_dir, state_list, cycle_text='{"head": "synthetic"}'):
    states = cycle_dir / "states"
    states.mkdir()
    (cycle_dir / "cycle.json").write_text(cycle_text, encoding="utf-8")
    for i, state in enumerate(state_list):
        (states / f"state_full_{i}.json").write_text(
            json.dumps(state) if isinstance(state, dict) else state, encoding="utf-8"
        )


def _row(stdout, project):
    return next(
        line for line in stdout.splitlines() if line.startswith(f"| {project} |")
    )


def _cells(stdout, project):
    """The row's cells: project, fields filled, Act III prompt, named, regex."""
    return [c.strip() for c in _row(stdout, project).split("|")[1:-1]]


def test_synthetic_cycle_counts_filled_named_and_channels(tmp_path):
    _write_cycle(
        tmp_path,
        [
            {
                "jtms_retraction_chain": [{"reason": "synthetic"}],
                "jtms_counterfactual_withdrawals": [
                    {
                        "text": "premise synthétique",
                        "falls": [{"text": "conséquence synthétique"}],
                    }
                ],
                "act3_conclusion": "Une rétractation est constatée.",
            },
            {},
        ],
    )
    result = _census(tmp_path)
    assert result.returncode == 0, result.stderr[-800:]
    jtms = _row(result.stdout, JTMS)
    mobile = _row(result.stdout, "3.1.5_Interface_Mobile")
    # #4060 — JTMS emits no Act III reader sentence: the fields are still
    # filled and the act is still named, but the prompt column says the
    # project has no Act III projector.
    assert jtms.count("1 of 2") == 2  # filled, named
    assert "| 1 of 2 | no Act III projector | 1 of 2 |" in jtms
    assert "n/a (channel)" in mobile
    # Positive control of the zeros: a project whose field this cycle never
    # fills reads 0 on the three counted columns, not an excuse.
    assert (
        _cells(result.stdout, "1_2_7_argumentation_dialogique")[1:4] == ["0 of 2"] * 3
    )
    assert "state_full_" not in result.stdout
    assert str(tmp_path) not in result.stdout
    assert r"\|" in jtms  # regex alternatives do not create table columns

    first = tmp_path / "states" / "state_full_0.json"
    original = json.loads(first.read_text(encoding="utf-8"))
    del original["act3_conclusion"]
    first.write_text(json.dumps(original), encoding="utf-8")
    without_sentence = _census(tmp_path)
    assert without_sentence.returncode == 0, without_sentence.stderr[-800:]
    # Mutation control: the sentence gone, "named" drops, the others hold.
    assert "| 1 of 2 | no Act III projector | 0 of 2 |" in _row(
        without_sentence.stdout, JTMS
    )

    # The projected counterfactual is itself a filled JTMS field, even
    # without a separate retraction chain or stored belief: the filled
    # column holds, the prompt column still names no projector.
    del original["jtms_retraction_chain"]
    first.write_text(json.dumps(original), encoding="utf-8")
    only_counterfactual = _census(tmp_path)
    assert "| 1 of 2 | no Act III projector | 0 of 2 |" in _row(
        only_counterfactual.stdout, JTMS
    )

    # Negative control of the field count: the counterfactual gone, the
    # filled column drops with it. A column that stays at 1 measures nothing.
    first.write_text(
        json.dumps({"jtms_retraction_chain": [{"reason": "synthetic"}]}),
        encoding="utf-8",
    )
    changed = _census(tmp_path)
    changed_cells = _cells(changed.stdout, JTMS)
    assert changed_cells[1:4] == [
        "1 of 2",
        "no Act III projector",
        "0 of 2",
    ], changed_cells


# One minimal synthetic state per Act III projector. Each was derived by
# starting from a real recorded state, dropping every top-level key the
# projector does not need, then replacing every string leaf AND every dict key
# by a placeholder until only what still fires remained. No corpus string
# survives: the non-placeholder tokens are the pipeline's own published
# vocabulary ("verification_naive", the framework label; "clarte", one of the
# nine virtue names of the quality axis).
_PROJECTOR_FIXTURES = [
    # #4060 — 1.4.1-JTMS has no Act III projector: its counterfactual finding
    # is gone. Its recorded fields still count in the filled column.
    (
        "1_2_7_argumentation_dialogique",
        {
            "debate_transcripts": [
                {"exchanges": [{"point": "synthetic_p", "rebuttal": "synthetic_r"}]}
            ]
        },
    ),
    # #4322 — nor has 2.1.6_multiagent_governance_prototype: the vote of the
    # deliberation is in the annex.
    (
        "2.3.2-detection-sophismes",
        {
            "identified_fallacies": {
                "synthetic_label": {"target_argument_id": "synthetic_t"}
            }
        },
    ),
    (
        "2.3.3-generation-contre-argument",
        {"counter_arguments": [{"counter_content": "synthetic_c"}]},
    ),
    (
        "2.3.5_argument_quality",
        {"argument_quality_scores": {"synthetic_a": {"scores": {"clarte": 1.0}}}},
    ),
    (
        "abs_arg_dung",
        {
            "raw_text": "Synthetic target. Synthetic attacker.",
            "argument_provenance": {
                "synthetic_arg": {"source_quote": "Synthetic target."},
                "synthetic_attacker": {"source_quote": "Synthetic attacker."},
            },
            "dung_frameworks": {
                "synthetic_f": {
                    "name": "verification_naive",
                    "arguments": ["synthetic_arg", "synthetic_attacker"],
                    "attacks": [["synthetic_attacker", "synthetic_arg"]],
                    "extensions": {"all_members": ["synthetic_attacker"]},
                }
            },
        },
    ),
]


def test_every_ported_projector_is_measured_through_the_real_prompt(tmp_path):
    """The reach column is measured for every project that has an Act III
    projector. ONE cycle carries the empty state and the five single-field
    states: a projector is proven when its row reads exactly ``1 of 6`` — it
    fires for its own state (reach), for no other fixture's state
    (specificity), and for neither the empty state nor its neighbours (no
    constant column). The prompt is the pipeline's own render, never a string
    typed here with the predicate's format."""
    _write_cycle(tmp_path, [{}] + [state for _, state in _PROJECTOR_FIXTURES])
    result = _census(tmp_path)
    assert result.returncode == 0, result.stderr[-800:]
    for project, _ in _PROJECTOR_FIXTURES:
        cells = _cells(result.stdout, project)
        assert cells[1:3] == ["1 of 6", "1 of 6"], (project, cells)
    # Projects with no Act III projector say so: a 0 there would be a number
    # the instrument cannot turn non-zero, whatever the state holds. JTMS
    # joined them in #4060: it has no Act III reader sentence; the vote of the
    # deliberation in #4322.
    for project in (JTMS, GOVERNANCE, "2.3.6_local_llm", "Arg_Semantic_Index"):
        cells = _cells(result.stdout, project)
        assert cells[1] == "0 of 6", cells
        assert cells[2] == "no Act III projector", cells
    for project in ("3.1.5_Interface_Mobile", "speech-to-text"):
        assert _cells(result.stdout, project)[1:4] == ["n/a (channel)"] * 3
    assert _cells(result.stdout, "CaseAI")[1:4] == ["not ported"] * 3


def test_an_unreadable_input_stops_the_census_and_names_it_by_rank(tmp_path):
    """A census that skipped an unreadable state would print N-1 of N and read
    as a result; one that printed the file's name would put a document
    identifier on a GitHub-indexed surface. It must stop before any table,
    exit 2, and name the input by its rank only."""
    cases = []
    for i, (state_texts, cycle_text) in enumerate(
        [
            (["{}", "{not json"], '{"head": "synthetic"}'),
            (["[1, 2]"], '{"head": "synthetic"}'),
            (["{}"], "{not json"),
        ]
    ):
        cycle_dir = tmp_path / f"case_{i}"
        cycle_dir.mkdir()
        _write_cycle(cycle_dir, state_texts, cycle_text)
        cases.append(_census(cycle_dir))
    broken_state, not_an_object, broken_cycle = cases
    assert broken_state.returncode == 2, broken_state.stderr[-800:]
    assert broken_state.stdout == ""  # no partial table
    assert "state file #1" in broken_state.stderr
    assert "Traceback" not in broken_state.stderr

    assert not_an_object.returncode == 2, not_an_object.stderr[-800:]
    assert not_an_object.stdout == ""
    assert "state file #0" in not_an_object.stderr
    assert "Traceback" not in not_an_object.stderr

    assert broken_cycle.returncode == 2, broken_cycle.stderr[-800:]
    assert broken_cycle.stdout == ""
    assert "cycle file" in broken_cycle.stderr
    assert "Traceback" not in broken_cycle.stderr

    for result in cases:
        # The rank is the only identifier: no file name, no path.
        assert "state_full_" not in result.stderr
        assert str(tmp_path) not in result.stderr
        assert "cycle.json" not in result.stderr


def test_a_ranked_error_names_the_recorded_index(tmp_path):
    """Beyond nine states a lexical sort reads state_full_10 BEFORE
    state_full_2: the counts are the same, but a rank in a diagnostic would
    point at the wrong input. The malformed file is the ELEVENTH recorded
    one, at lexical position 2: the error must name #10."""
    states = tmp_path / "states"
    states.mkdir()
    (tmp_path / "cycle.json").write_text('{"head": "synthetic"}', encoding="utf-8")
    for i in range(10):
        (states / f"state_full_{i}.json").write_text("{}", encoding="utf-8")
    (states / "state_full_10.json").write_text("{not json", encoding="utf-8")
    result = _census(tmp_path)
    assert result.returncode == 2, result.stderr[-800:]
    assert "state file #10" in result.stderr, result.stderr[-600:]
    assert result.stdout == ""  # no partial table, on an 11-state cycle
    assert "state_full_" not in result.stderr
