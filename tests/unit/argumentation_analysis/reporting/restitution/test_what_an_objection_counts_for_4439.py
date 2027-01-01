"""#4439 — an objection is no second method, and it names what it answers.

Three sentences our code handed the writer of the conclusion on the ten
recorded states of c30: « N méthodes indépendantes convergent » where one of
the methods was an objection written from the other (35 lines), « Pour contrer
 : … » with an empty place (24 of 64), and « 4 sophismes 4 relevés ».

Synthetic states, no corpus text, no model call.
"""

import re
from types import SimpleNamespace

from argumentation_analysis.agents.core.counter_argument.objection_aim import (
    DEFENCE,
)
from argumentation_analysis.plugins.narrative_synthesis_plugin import (
    build_convergent_synthesis,
    compute_argument_convergence,
)
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    build_act3_evidence,
    build_act3_prompt,
)
from argumentation_analysis.reporting.restitution.global_projection import (
    project_global_findings,
)

DOCUMENT = (
    "Nous avons toujours agi ainsi, donc nous continuerons. "
    "Mon adversaire a échoué hier, il échouera demain. "
    "Les chiffres du port sont publiés chaque année."
)


def _state(counters, fallacies=None, sample=("arg_1", "arg_2")):
    return SimpleNamespace(
        raw_text=DOCUMENT,
        identified_arguments={
            "arg_1": "Nous avons toujours agi ainsi, donc nous continuerons.",
            "arg_2": "Les chiffres du port sont publiés chaque année.",
        },
        identified_fallacies=(
            {
                "fallacy_1": {
                    "type": "Appel à la tradition",
                    "family": "Influence",
                    "target_argument_id": "arg_1",
                    "move_author": "speaker",
                }
            }
            if fallacies is None
            else fallacies
        ),
        argument_quality_scores={},
        counter_arguments=counters,
        jtms_beliefs={},
        dung_frameworks={},
        analysis_coverage={"counter": {"unit_ids": list(sample)}},
    )


def _objection(target, source=None, **more):
    record = {"counter_content": "On peut objecter que rien ne le montre.", **more}
    if target:
        record["target_arg_id"] = target
    if source:
        record["source_fallacy_id"] = source
    return record


def _methods(state, unit="arg_1"):
    return [
        m for m, _ in compute_argument_convergence(state)[unit]["independent_signals"]
    ]


class TestAnObjectionIsNoSecondMethod:
    def test_an_objection_set_aside_does_not_open_the_gate(self):
        # Every sampled unit got its objection; the aim check set one aside.
        state = _state(
            [_objection("arg_1"), _objection("arg_2", objection_aim=DEFENCE)]
        )
        assert _methods(state) == ["sophisme"]
        assert project_global_findings(state) == []

    def test_a_unit_that_got_no_objection_still_opens_it(self):
        state = _state([_objection("arg_1")])
        assert _methods(state) == ["sophisme", "contre-argument"]
        assert len(project_global_findings(state)) == 1

    def test_an_objection_written_from_the_fallacy_is_the_same_reading(self):
        state = _state([_objection("arg_1", source="fallacy_1")])
        assert _methods(state) == ["sophisme"]
        reasons = dict(compute_argument_convergence(state)["arg_1"]["cited_signals"])
        assert "meme lecture" in reasons["contre-argument"]
        assert build_convergent_synthesis(state)["convergent_verdicts"] == {}

    def test_one_objection_of_its_own_is_enough(self):
        state = _state([_objection("arg_1", source="fallacy_1"), _objection("arg_1")])
        assert _methods(state) == ["sophisme", "contre-argument"]

    def test_an_objection_to_the_fallacy_of_another_unit_counts(self):
        state = _state(
            [_objection("arg_1", source="fallacy_2")],
            fallacies={
                "fallacy_1": {"type": "Appel", "target_argument_id": "arg_1"},
                "fallacy_2": {"type": "Autre", "target_argument_id": "arg_2"},
            },
        )
        assert _methods(state) == ["sophisme", "contre-argument"]


def _lines(state):
    prompt = build_act3_prompt(build_act3_evidence(state))
    return [
        line.strip()
        for line in prompt.splitlines()
        if "On peut objecter que rien ne le montre" in line
    ]


class TestAnObjectionNamesWhatItAnswers:
    PASSAGE = "Mon adversaire a échoué hier, il échouera demain."

    def _without_target(self, **finding):
        record = {
            "type": "Généralisation hâtive",
            "problematic_quote": self.PASSAGE,
            "move_author": "speaker",
            **finding,
        }
        return _state(
            [_objection("", source="fallacy_1")], fallacies={"fallacy_1": record}
        )

    def test_the_finding_and_its_passage_are_named(self):
        (line,) = _lines(self._without_target())
        assert line.startswith("- Pour contrer le sophisme « Généralisation hâtive »")
        assert f"« {self.PASSAGE} »" in line

    def test_words_the_document_does_not_hold_are_not_quoted(self):
        (line,) = _lines(self._without_target(problematic_quote="Nos propres mots."))
        assert "passage cité" not in line and "Généralisation hâtive" in line

    def test_a_character_s_move_is_not_the_speaker_s(self):
        (line,) = _lines(self._without_target(move_author="character"))
        assert "que le locuteur ne commet pas" in line

    def test_an_objection_that_names_nothing_says_so(self):
        (line,) = _lines(_state([_objection("")]))
        assert line.startswith("- Objection sans argument désigné")

    def test_no_place_is_ever_left_empty(self):
        for state in (
            self._without_target(),
            _state([_objection("")]),
            _state([_objection("arg_1")]),
        ):
            (line,) = _lines(state)
            assert not re.search(r"Pour contrer\s*:", line)


def test_the_number_is_printed_once():
    silent = {"type": "Appel à la peur", "move_author": "speaker"}
    quoting = {**silent, "problematic_quote": "il échouera demain."}
    for finding in (silent, quoting):
        for n in (1, 3):
            prompt = build_act3_prompt(
                build_act3_evidence(
                    _state(
                        [], fallacies={f"fallacy_{i}": dict(finding) for i in range(n)}
                    )
                )
            )
            expected = "1 sophisme relevé sur" if n == 1 else "3 sophismes relevés sur"
            assert expected in prompt, (finding, n)
            assert not re.search(r"sophismes? \d+ relevés?", prompt)
