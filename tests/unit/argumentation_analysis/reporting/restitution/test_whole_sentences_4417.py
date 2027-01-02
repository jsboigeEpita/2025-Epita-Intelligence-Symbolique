"""#4417 — what our instruments wrote reaches the writers to its last word.

Measured on the ten recorded states of c30, without a model: of the 165
reasons of a detection told to the writers of Acts II and III, ONE was whole,
and of the 236 objections, 20. The caps were at 200 characters. A recorded
reason also carries the walk's trace, which repeats the reason under an
English heading: the writer read the head of the reason, the tail of its copy,
and our taxonomy keys (303 of them in the twenty prompts).

Synthetic text only (privacy HARD): no corpus token, no LLM, no JVM.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from argumentation_analysis.agents.core.reading.coverage_review import (
    coverage_procede_lines,
)
from argumentation_analysis.reporting.restitution import act1_framing_plugin as act1
from argumentation_analysis.reporting.restitution import act3_conclusion_plugin as act3
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_evidence,
    build_act2_prompt,
)
from argumentation_analysis.reporting.restitution.cited_units import OWN_SENTENCE_CAP


def _long(head: str, last: str) -> str:
    """About 400 characters, its last words past the old caps."""
    middle = (
        "parce que le conseil tient ses séances à huis clos depuis le printemps, "
        "que le registre n'est plus affiché dans le couloir et que personne n'a "
        "répondu aux trois courriers envoyés par les habitants du quartier, ce "
        "que le passage ne dit à aucun moment alors qu'il en tire sa conclusion"
    )
    return f"{head} {middle} {last}"


_OBJECTION = _long("L'objection vise la promesse,", "et rien ne la fonde ici.")
_POINT = _long("Le premier soutient la mesure,", "voilà son seul motif.")
_REPLY = _long("Le second refuse la mesure,", "voilà sa vraie réponse.")
_REASON = _long("Le passage vise la personne,", "jamais son argument.")
_TRACE = (
    f" | Reasoning path: Explored Attaque from Influence; Confirmed Attaque at "
    f"depth 3: {_REASON} [taxonomy:184] [trace:175>177]"
)
_RECORDED = _REASON + _TRACE


def _state(**over) -> SimpleNamespace:
    base = dict(
        analysis_trace=[
            {
                "phase": "extract",
                "agent": "FactExtractionAgent",
                "reacts_to": ["arg_1"],
                "summary": "assert arg_1",
                "timestamp": "2026-10-24T00:00:00Z",
                "move": "assert",
                "anchor": {"offset": 40, "length": 5},
            }
        ],
        identified_arguments={"arg_1": "Le maire promet de rouvrir la salle."},
        identified_fallacies={
            "fallacy_1": {
                "type": "Attaque personnelle",
                "family": "Influence",
                "justification": _RECORDED,
                "target_argument_id": "arg_1",
                "confidence": 0.9,
            }
        },
        argument_quality_scores={},
        counter_arguments=[
            {
                "target_arg_id": "arg_1",
                "strategy": "distinction",
                "counter_content": _OBJECTION,
            }
        ],
        dung_frameworks={},
        fol_analysis_results=[],
        propositional_analysis_results=[],
        modal_analysis_results=[],
        governance_decisions=[],
        debate_transcripts=[{"exchanges": [{"point": _POINT, "rebuttal": _REPLY}]}],
        jtms_beliefs={},
        workflow_results={},
        raw_text="x" * 400,
    )
    base.update(over)
    return SimpleNamespace(**base)


def _act2(state) -> str:
    return build_act2_prompt(build_act2_evidence(state))


def _act3(state) -> str:
    return act3.build_act3_prompt(act3.build_act3_evidence(state))


_ACTS = [pytest.param(_act2, id="Act II"), pytest.param(_act3, id="Act III")]


@pytest.mark.parametrize("prompt_of", _ACTS)
@pytest.mark.parametrize(
    "sentence",
    [
        pytest.param(_OBJECTION, id="an objection"),
        pytest.param(_REASON, id="the reason of a detection"),
        pytest.param(_POINT, id="a debate point"),
        pytest.param(_REPLY, id="a debate reply"),
    ],
)
def test_the_writer_reads_it_to_the_last_word(prompt_of, sentence):
    assert 300 < len(sentence) < OWN_SENTENCE_CAP, "longer than every old cap"
    assert sentence in prompt_of(_state())


@pytest.mark.parametrize("prompt_of", _ACTS)
@pytest.mark.parametrize(
    "recorded",
    [
        pytest.param(_RECORDED, id="trace and keys"),
        pytest.param(f"{_REASON} [taxonomy:184] [trace:175>177]", id="keys alone"),
    ],
)
def test_the_trace_of_the_walk_and_our_keys_stay_with_us(prompt_of, recorded):
    state = _state()
    state.identified_fallacies["fallacy_1"]["justification"] = recorded
    prompt = prompt_of(state)
    for ours in ("Reasoning path", "at depth 3", "[taxonomy:", "[trace:"):
        assert ours not in prompt
    assert prompt.count(_REASON) == 1, "the reason is told once, not with its copy"


def test_an_unattached_detection_gives_its_reason_whole_too():
    """A detection no unit carries reaches the writer when it quotes the
    document (#4322)."""
    passage = "Votre adversaire n'a jamais tenu une seule de ses promesses."
    loose = {
        "fallacy_1": {
            "type": "Attaque personnelle",
            "family": "Influence",
            "justification": _RECORDED,
            "problematic_quote": passage,
        }
    }
    prompt = _act2(_state(identified_fallacies=loose, raw_text=f"{passage} Fin."))
    assert f"raison du détecteur : {_REASON}" in prompt
    assert "[trace:" not in prompt


def test_the_line_of_the_coverage_review_carries_the_reason_alone():
    found = {"fallacy_type": "Attaque personnelle", "explanation": _RECORDED}
    item = {"routed": {"finding": {"fallacies": [found]}}}
    (line,) = coverage_procede_lines(item)
    assert line.endswith(f"Justification : {_REASON}")


def test_what_a_persona_says_reaches_act_one_whole():
    situation = _long("La ville vote au printemps,", "c'est le cadre.")
    claim = _long("Le conseil a changé de majorité,", "c'est le fait.")
    supports = _long("Cela éclaire la promesse,", "c'est le lien.")
    reading = _long("Le maire joue le premier,", "c'est son coup. " * 8).strip()
    assert len(reading) > 400, "longer than the old cap of the reading"
    block = act1._format_historical_block(
        {
            "situation": situation,
            "items": [{"claim": claim, "supports": supports, "confidence": 0.8}],
        }
    )
    for said in (situation, claim, supports):
        assert said in block
    assert reading in act1._format_strategic_block({"reading": reading})


@pytest.mark.parametrize("prompt_of", _ACTS)
def test_a_runaway_answer_is_still_bounded(prompt_of):
    """The cap is a guard: it holds when an instrument pours out text, and the
    cut is visible."""
    runaway = " ".join(["mot"] * 5000)  # 20,000 characters, whatever the cap
    prompt = prompt_of(
        _state(
            counter_arguments=[
                {
                    "target_arg_id": "arg_1",
                    "strategy": "distinction",
                    "counter_content": runaway,
                }
            ]
        )
    )
    assert "mot […]" in prompt
    assert 200 < prompt.count("mot ") < 1000


@pytest.mark.parametrize("truncate", [act1._truncate, act3._truncate])
def test_a_cut_falls_between_two_words(truncate):
    """#2967 had moved Act II alone to the shared cut."""
    text = "alphabet " * 20
    for cap in range(40, 60):
        cut = truncate(text, cap)
        assert cut.endswith(" […]")
        assert set(cut[: -len(" […]")].split()) == {"alphabet"}
