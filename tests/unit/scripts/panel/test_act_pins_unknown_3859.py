"""#3859 — ``act_pins.record()`` raises on a pin it cannot write by value.

``record()`` writes the block a tag carries: the pins **by value**, where
``null`` means *not set*. The cross-review of #3854 found that the same
``null`` was written for a pin whose state the reading does not say
(``set is None``) — and the reader reads it back as "not set". The only
caller passes known pins, so the shipped path is correct; the next caller
that hands it a tag reading would record "unknown" as "unset".

Decision (coordinator, R1265): a precondition in code, not in a docstring.

The witnesses hand ``record()`` the readings a caller can really hold — a
presence-only tag reading (the shape the c22a and c23 tags carry), a
reading that says nothing, a pin absent from the mapping — and read the
shipped path unchanged. Nothing here pays a call or reads a corpus: the
tags are invented.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.panel import act_pins
from tests.unit.scripts.panel.test_act_pins_3851 import _presence_only_tag

THINKING = "LLM_ANTHROPIC_THINKING"
SEED = "LLM_SEED"


def _known(**values: object) -> dict:
    """A complete reading: every pin known, as ``from_entries`` writes one."""
    return act_pins.from_entries(values)


class TestRecordRaisesOnAPinItCannotWriteByValue:
    def test_a_presence_only_tag_reading_makes_record_raise(
        self, tmp_path: Path
    ) -> None:
        """The case the issue names: the next caller hands ``record()`` a
        tag reading. The tag says the seat SET a pin and does not name its
        value — writing ``null`` there would say it was not set."""
        tag = _presence_only_tag(tmp_path / "results" / "panel_cycles" / "cXa")
        reading = act_pins.tag_pins(tag)

        with pytest.raises(ValueError) as caught:
            act_pins.record(reading.pins)

        assert THINKING in str(caught.value)
        assert "value not recorded" in str(caught.value)

    def test_a_reading_that_says_nothing_makes_record_raise(
        self, tmp_path: Path
    ) -> None:
        reading = act_pins.tag_pins(tmp_path / "no-such-tag")
        assert all(pin.set is None for pin in reading.pins.values())

        with pytest.raises(ValueError) as caught:
            act_pins.record(reading.pins)

        assert act_pins.ACTING_PINS[0] in str(caught.value)

    def test_a_pin_whose_state_is_unknown_makes_record_raise(self) -> None:
        pins = _known(**{SEED: "42"})
        pins[THINKING] = act_pins.Pin(set=None, source="gate")

        with pytest.raises(ValueError) as caught:
            act_pins.record(pins)

        assert THINKING in str(caught.value)
        assert "not recorded" in str(caught.value)

    def test_a_pin_absent_from_the_reading_makes_record_raise(self) -> None:
        pins = _known(**{SEED: "42"})
        del pins[THINKING]

        with pytest.raises(ValueError) as caught:
            act_pins.record(pins)

        assert THINKING in str(caught.value)

    def test_a_pin_set_whose_value_was_not_recorded_makes_record_raise(self) -> None:
        pins = _known(**{SEED: "42"})
        pins[THINKING] = act_pins.Pin(set=True, recorded=False, source="gate")

        with pytest.raises(ValueError) as caught:
            act_pins.record(pins)

        assert THINKING in str(caught.value)
        assert "value not recorded" in str(caught.value)

    def test_the_refusal_names_the_pin_and_the_way_out(self) -> None:
        """A refusal has to be actionable: which pin, and what reading is
        accepted."""
        pins = _known(**{SEED: "42"})
        pins[THINKING] = act_pins.Pin(set=None, source="gate")

        with pytest.raises(ValueError) as caught:
            act_pins.record(pins)

        message = str(caught.value)
        for name in ("from_entries", "env_pins"):
            assert name in message


class TestTheShippedPathIsUnchanged:
    """Guards, green before the fix: the one caller passes known pins."""

    def test_the_seat_pins_are_recorded_by_value_and_read_back(self) -> None:
        block = act_pins.record(act_pins.env_pins({SEED: "42"}))

        assert block["pins"][SEED] == "42"
        assert block["pins"][THINKING] is None
        back = act_pins.reading_from_record(block)
        assert back[SEED].set is True
        assert back[SEED].value == "42"
        assert back[THINKING].set is False

    def test_a_manifest_entry_is_recorded_by_value_with_its_verdict(self) -> None:
        block = act_pins.record(
            act_pins.from_entries({SEED: "42", "LLM_REASONING_EFFORT": "high"})
        )

        assert block["pins"][SEED] == "42"
        assert block["pins"]["LLM_REASONING_EFFORT"] == "high"
