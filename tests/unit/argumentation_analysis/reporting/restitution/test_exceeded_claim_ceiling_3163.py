"""#3163 — the EXCEEDED band counts axes, and no writer reads it as an extent.

The band counts axes that produced non-trivial content (6 of 6 on R1107c) — by
design. The defect was the ceiling text the prompt drew from it: « elle couvre
largement les dimensions », beside reading bounds where no axis read more than
15 of 90 units. The ceiling was reworded, then left the prompt (#4322): a grade
of our own axes says nothing about the document. The band stays, for the gate
that runs after the writer.

The band thresholds are untouched (`_EXCEEDED_MIN_AXES` and friends). R1108
review: EXCEEDED fires from `_EXCEEDED_MIN_AXES` = 5, so five of the six
five-axis shapes of `_ALL_AXES` are EXCEEDED (measured on every subset).
"""

from __future__ import annotations

from pathlib import Path

from argumentation_analysis.reporting.restitution import act3_conclusion_plugin
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    _ALL_AXES,
    _BAND_EXCEEDED,
    _EXCEEDED_MIN_AXES,
    _MATCH_MIN_AXES,
    _compute_verdict_band,
)


def test_the_module_carries_no_extent_phrase():
    source = Path(act3_conclusion_plugin.__file__).read_text(encoding="utf-8")
    assert "couvre largement" not in source


def test_six_axes_with_formal_depth_and_quality_are_exceeded():
    verdict = _compute_verdict_band(list(_ALL_AXES))
    assert verdict.band == _BAND_EXCEEDED
    assert verdict.axes_count == 6


def test_the_thresholds_are_untouched():
    assert _EXCEEDED_MIN_AXES == 5
    assert _MATCH_MIN_AXES == 4


def test_five_axes_are_still_exceeded():
    five_axes = [a for a in _ALL_AXES if a != "counter_arguments"]
    assert len(five_axes) == 5
    assert _compute_verdict_band(five_axes).band == _BAND_EXCEEDED
