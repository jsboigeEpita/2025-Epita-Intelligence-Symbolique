"""#4093 — the ``blocks`` arm cuts the whole-text units where the text turns.

All texts here are invented.
"""

import json
import time

import pytest

from argumentation_analysis.orchestration import invoke_callables as ic
from argumentation_analysis.orchestration.unified_pipeline import _resolve_unit_cut
from argumentation_analysis.plugins.text_to_kb_plugin import (
    TextToKBPlugin,
    _heuristic_extract_arguments,
)
from argumentation_analysis.plugins.unit_cut import (
    UNIT_MAX_CHARS,
    cut_units,
    leans_on_previous,
    text_blocks,
    unit_cut_state_value,
)

ENV = "ARGUMENTATION_UNIT_CUT"

# « The harbour board … for the ferry » : no sentence opens on a connective,
# and three of them carry « for », « also » or « factor » in their first clause.
_IN_WORD = (
    "The harbour board met on Tuesday to close the northern quay. "
    "It asked for a second opinion on the pilings. "
    "The board also heard the ferry company on the winter timetable. "
    "The deciding factor was the price of the timber."
)


def _units(text):
    return [text[start:end] for start, end in cut_units(text)]


def _sentence(subject, words=12):
    return f"{subject} keeps " + " ".join(["steady"] * words) + "."


async def _extract(text, arm):
    return json.loads(await TextToKBPlugin(unit_cut=arm).extract_kb(text))["arguments"]


def test_the_control_arm_cuts_on_a_match_inside_a_word():
    """The defect, kept under the control: no connective, yet three cuts."""
    units = [a.text for a in _heuristic_extract_arguments(_IN_WORD)]
    assert len(units) == 4
    assert units[1].startswith("It asked for")


def test_the_blocks_arm_does_not_cut_a_short_paragraph():
    assert _units(_IN_WORD) == [_IN_WORD]


def test_a_unit_is_an_exact_span_and_no_sentence_is_lost():
    text = "\n\n".join(
        " ".join(_sentence(f"Clerk {n}{m}") for m in range(9)) for n in range(6)
    )
    spans = cut_units(text)
    assert len(spans) > 6
    kept = "".join(text[start:end] for start, end in spans)
    assert "".join(kept.split()) == "".join(text.split())
    assert all(end <= after for (_, end), (after, _) in zip(spans, spans[1:]))


def test_a_long_paragraph_is_cut_before_a_sentence_that_stands_alone():
    """Every second sentence leans on the one before: no unit opens on one."""
    text = " ".join(
        _sentence(f"Clerk {n}") + " " + _sentence("She", 14) for n in range(12)
    )
    units = _units(text)
    assert len(units) > 2
    assert all(unit.startswith("Clerk") for unit in units)


def test_a_paragraph_border_wins_over_a_border_inside_a_paragraph():
    first = " ".join(_sentence(f"Clerk {n}") for n in range(4))
    second = " ".join(_sentence(f"Warden {n}") for n in range(4))
    assert _units(f"{first}\n\n{second}") == [first, second]


def test_a_paragraph_border_wins_over_a_better_length():
    """Two units of four sentences are nearer the target than three and five."""
    first = " ".join(_sentence(f"Clerk {n}") for n in range(3))
    second = " ".join(_sentence(f"Warden {n}") for n in range(5))
    assert _units(f"{first}\n\n{second}") == [first, second]


def test_a_turn_opens_a_block_without_a_blank_line():
    text = (
        "MARTA: " + _sentence("The bridge") + "\n"
        "OSCAR: " + _sentence("The tunnel") + "\nIt has two lanes."
    )
    blocks = [text[start:end] for start, end in text_blocks(text)]
    assert [block.split(":")[0] for block in blocks] == ["MARTA", "OSCAR"]
    assert blocks[1].endswith("two lanes.")


def test_a_tag_alone_on_its_paragraph_names_the_next_speaker():
    text = "MARTA.\n\nThe bridge is closed.\n\nOSCAR.\n\nThe tunnel is open."
    assert [text[start:end] for start, end in text_blocks(text)] == [
        "MARTA.\n\nThe bridge is closed.",
        "OSCAR.\n\nThe tunnel is open.",
    ]


def test_a_tag_that_ends_the_text_joins_no_unit():
    """It names who speaks next, and nobody does."""
    assert _units("The bridge is closed.\n\nMARTA.") == ["The bridge is closed."]
    assert _units("MARTA.") == []


def test_a_blank_line_of_windows_separates_two_paragraphs():
    text = "The bridge closed.\r\n\r\nThe tunnel opened.\r\n \r\nThe ferry left."
    assert [text[start:end] for start, end in text_blocks(text)] == [
        "The bridge closed.",
        "The tunnel opened.",
        "The ferry left.",
    ]


@pytest.mark.parametrize("before", ["", "\n"], ids=["in-a-line", "line-start"])
def test_a_long_run_of_spaces_does_not_stall_the_blocks(before):
    """Squared work takes minutes here; the bound leaves a slow machine room."""
    text = f"The bridge closed.{before}{' ' * 200_000}The tunnel opened."
    started = time.perf_counter()
    text_blocks(text)
    assert time.perf_counter() - started < 10


def test_a_source_with_a_blank_line_after_every_line_keeps_its_paragraphs():
    text = (
        "The bridge was closed\n\nin the spring because\n\nthe deck was worn."
        "\n\n\n\n"
        "The tunnel stayed open\n\nfor the whole\n\nof the summer."
    )
    assert len(text_blocks(text)) == 2


def test_ordinary_paragraphs_are_not_read_as_double_spacing():
    text = "The bridge closed.\n\nThe tunnel opened.\n\n\nThe ferry stopped."
    assert len(text_blocks(text)) == 3


@pytest.mark.parametrize(
    "previous, sentence",
    [
        ("The mayor spoke.", "He refused the plan."),
        ("The mayor spoke.", "Therefore the plan fell."),
        ("Who refused the plan?", "The mayor did."),
        ("The mayor said this:", "Nobody will pay."),
        ("The report of J.", "Harrow was read."),
        ("The mayor refused the", "Northern plan."),
        ("The mayor spoke.", "(Applause.)"),
        ("The mayor spoke.", '"[Applause.] It fell."'),
        ("Le maire a parlé.", "C’est un refus."),
        ("Le maire a parlé.", "En effet, il refuse."),
    ],
)
def test_a_sentence_that_needs_the_one_before(previous, sentence):
    assert leans_on_previous(sentence, previous)


@pytest.mark.parametrize(
    "previous, sentence",
    [
        ("The mayor spoke.", "The council refused the plan."),
        ("The mayor spoke.", "Sofia refused the plan."),
        ("The mayor spoke.", "(Applause.) The council refused."),
        ("So said you and I.", "The council refused."),
        ("Le maire a parlé.", "Orly est fermé."),
    ],
)
def test_a_sentence_that_stands_alone(previous, sentence):
    assert not leans_on_previous(sentence, previous)


def test_the_address_of_a_link_does_not_count_in_the_length():
    link = "([12:04](https://example.org/" + "x" * 300 + "))"
    text = " ".join(f"{link} " + _sentence(f"Clerk {n}", 20) for n in range(3))
    assert len(text) > UNIT_MAX_CHARS - 100
    assert len(_units(text)) == 1


def test_a_sentence_longer_than_the_bound_is_one_unit():
    text = _sentence("The clerk", 400)
    assert len(text) > UNIT_MAX_CHARS
    assert _units(text) == [text]


def test_a_sentence_longer_than_the_bound_keeps_its_neighbours_apart():
    long = _sentence("The clerk", 400)
    text = f"The bridge closed.\n\n{long}\n\nThe tunnel opened."
    assert _units(text) == ["The bridge closed.", long, "The tunnel opened."]


def test_an_empty_text_gives_no_unit():
    assert cut_units("") == []
    assert cut_units(" \n\n ") == []


async def test_the_plugin_records_the_true_offset_of_each_unit():
    text = "\n\n".join(
        " ".join(_sentence(f"Clerk {n}{m}") for m in range(6)) for n in range(5)
    )
    arguments = await _extract(text, "blocks")
    assert len(arguments) > 4
    for argument in arguments:
        at = argument["text_offset"]
        assert text[at : at + len(argument["text"])] == argument["text"]
    assert [a["id"] for a in arguments] == [
        f"arg_{n}" for n in range(1, len(arguments) + 1)
    ]


async def test_the_control_arm_is_the_default(monkeypatch):
    monkeypatch.delenv(ENV, raising=False)
    default = json.loads(await TextToKBPlugin().extract_kb(_IN_WORD))
    control = json.loads(await TextToKBPlugin(unit_cut="markers").extract_kb(_IN_WORD))
    assert default == control
    assert len(default["arguments"]) == 4


async def test_both_kernel_functions_follow_the_arm():
    plugin = TextToKBPlugin(unit_cut="blocks")
    only = json.loads(await plugin.extract_arguments_only(_IN_WORD))
    full = json.loads(await plugin.extract_kb(_IN_WORD))
    assert only["arguments"] == full["arguments"]
    assert only["count"] == 1


async def test_the_phase_follows_the_context_not_the_environment(monkeypatch):
    monkeypatch.setenv(ENV, "markers")
    armed = await ic._invoke_text_to_kb(_IN_WORD, {"unit_cut": "blocks"})
    assert armed["count"] == 1
    monkeypatch.setenv(ENV, "blocks")
    control = await ic._invoke_text_to_kb(_IN_WORD, {"unit_cut": "markers"})
    assert control["count"] == 4
    alone = await ic._invoke_text_to_kb(_IN_WORD, {})
    assert alone["count"] == 1


def test_an_unknown_arm_refuses_the_run_at_setup(monkeypatch):
    monkeypatch.delenv(ENV, raising=False)
    assert _resolve_unit_cut({}) == "markers"
    assert _resolve_unit_cut(None) == "markers"
    assert _resolve_unit_cut({"unit_cut": "Blocks "}) == "blocks"
    monkeypatch.setenv(ENV, "sentences")
    with pytest.raises(ValueError, match=ENV):
        _resolve_unit_cut({})
    with pytest.raises(ValueError, match=ENV):
        TextToKBPlugin()


def test_the_state_names_the_arm_only_when_it_ran():
    assert unit_cut_state_value("markers") == ""
    assert unit_cut_state_value("blocks") == "blocks"


async def test_the_writer_places_the_units_of_the_armed_run():
    """Producer, writer and provenance table agree on where a unit starts."""
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState
    from argumentation_analysis.orchestration.state_writers import (
        _write_text_to_kb_to_state,
    )

    text = "\n\n".join(
        " ".join(_sentence(f"Clerk {n}{m}") for m in range(5)) for n in range(3)
    )
    state = UnifiedAnalysisState(text)
    output = await ic._invoke_text_to_kb(text, {"unit_cut": "blocks"})
    _write_text_to_kb_to_state(output, state, {})
    provenance = state.argument_provenance
    assert len(provenance) == output["count"] > 2
    for arg_id, row in provenance.items():
        assert row["producer"] == "kb_heuristic"
        assert text[row["offset"] :].startswith(state.identified_arguments[arg_id])


@pytest.mark.parametrize("arm, recorded", [("blocks", "blocks"), (None, "")])
async def test_a_run_records_the_arm_it_ran(monkeypatch, arm, recorded):
    """An empty registry: no phase reaches a model, the wiring alone runs."""
    from argumentation_analysis.core.capability_registry import CapabilityRegistry
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState
    from argumentation_analysis.orchestration.unified_pipeline import (
        run_unified_analysis,
    )

    if arm is None:
        monkeypatch.delenv(ENV, raising=False)
    else:
        monkeypatch.setenv(ENV, arm)
    state = UnifiedAnalysisState(_IN_WORD)
    context = {}
    result = await run_unified_analysis(
        _IN_WORD,
        workflow_name="spectacular",
        registry=CapabilityRegistry(),
        state=state,
        context=context,
    )
    # The phases read the arm resolved at setup, never the environment again.
    assert context["unit_cut"] == (arm or "markers")
    assert state.unit_cut_armed == recorded
    assert result.get("unit_cut_armed", "") == recorded
    assert ("unit_cut_armed" in result) is bool(recorded)
    summary = state.get_state_snapshot(summarize=True)
    assert ("unit_cut_armed" in summary) is bool(recorded)
    assert state.get_state_snapshot(summarize=False)["unit_cut_armed"] == recorded
