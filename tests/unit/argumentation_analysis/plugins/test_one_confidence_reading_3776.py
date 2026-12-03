"""#3776 — one reading of a stated confidence, on the descent and the parsed path.

Companion of ``test_refused_confidence_keeps_detection_3776`` (the wire). Here
the reading itself, table-driven, and the two guarantees the decision asks
for: the descent and the parsed path keep the same value for every input, and
both go through the one function — a copied logic reddens the last test. No
model call, no recording.
"""

import pytest

from argumentation_analysis.plugins import (
    exploration_plugin,
    fallacy_workflow_plugin,
    identification_models,
)
from argumentation_analysis.plugins.fallacy_workflow_plugin import _confidence_note
from argumentation_analysis.plugins.identification_models import (
    CONFIDENCE_LEVELS,
    confidence_note_reason,
    fallacy_measured_fields,
    read_confidence,
)

# (what the model stated, the value kept, the reason — "" for a faithful
# read). Absence is not in the table: its shape is each wire's own.
TABLE = [
    (0.8, 0.8, ""),
    (1, 1.0, ""),
    (0, 0.0, ""),
    (1.5, 1.0, ""),
    (-0.2, 0.0, ""),
    ("0.8", 0.8, ""),
    ("0,8", 0.8, ""),
    (" 0.9 ", 0.9, ""),
    ("85", 1.0, ""),
    ("high", 0.9, ""),
    ("Medium", 0.7, ""),
    ("beaucoup", None, "illisible"),
    ("fort", None, "illisible"),  # not a level the descent reads
    (True, None, "illisible"),
    (float("nan"), None, "illisible"),
    ("nan", None, "illisible"),
    (float("inf"), None, "illisible"),
    (float("-inf"), None, "illisible"),
    ("Infinity", None, "illisible"),
    (10**400, None, "illisible"),  # an integer no float can hold
    ([0.8], None, "illisible"),
    ({"value": 0.8}, None, "illisible"),
]


@pytest.mark.parametrize("omitted", [None, ""])
@pytest.mark.parametrize(("raw", "kept", "reason"), TABLE)
def test_one_reading_whatever_the_wire(omitted, raw, kept, reason):
    assert read_confidence(raw, omitted=omitted) == (kept, reason)


@pytest.mark.parametrize(("raw", "kept", "reason"), TABLE)
def test_the_descent_and_the_parsed_path_read_the_same_value(raw, kept, reason):
    """The value through each path's real producer, not through a literal."""
    descent_value, descent_note = exploration_plugin._confidence_score(raw)
    reply = {"confidence": raw}
    assert descent_value == kept == fallacy_measured_fields(reply)[0]
    parsed_note = _confidence_note(reply)
    if reason:
        # Two wordings, one reason class, and both name the stated input.
        assert confidence_note_reason(descent_note) == reason
        assert confidence_note_reason(parsed_note) == reason
        assert repr(raw) in descent_note and repr(raw) in parsed_note
    else:
        assert descent_note == parsed_note == ""


@pytest.mark.parametrize(
    ("path", "raw", "note"),
    [
        # the tool call without the argument: the signature's default
        ("descent", "", "confidence absente (argument omis par le modèle)"),
        ("descent", "  ", "confidence absente (argument omis par le modèle)"),
        ("descent", None, "unreadable confidence None, not measured"),
        # the JSON reply without the key, which ``dict.get`` reads as None
        ("parsed", None, "confidence absente de la reponse du modele"),
        ("parsed", "", "confidence illisible dans la reponse du modele : ''"),
    ],
)
def test_absence_is_each_wire_s_own_nothing(path, raw, note):
    if path == "descent":
        produced = exploration_plugin._confidence_score(raw)[1]
    else:
        produced = _confidence_note({"confidence": raw})
    assert produced == note


@pytest.mark.parametrize("level", sorted(CONFIDENCE_LEVELS))
def test_a_level_the_descent_reads_is_read_on_the_parsed_path(level):
    """Read as the descent reads: through its table, not through a copy of it."""
    score = CONFIDENCE_LEVELS[level]
    assert exploration_plugin._confidence_score(level)[0] == score
    assert fallacy_measured_fields({"confidence": level})[0] == score
    assert _confidence_note({"confidence": level}) == ""


def test_both_paths_go_through_the_one_reading(monkeypatch):
    """Not a copy: replace the one function, and every path answers with it."""

    def _fake(raw, *, omitted=None):
        return 0.42, ""

    for module in (identification_models, exploration_plugin, fallacy_workflow_plugin):
        assert hasattr(module, "read_confidence"), module.__name__
        monkeypatch.setattr(module, "read_confidence", _fake)
    assert exploration_plugin._confidence_score("beaucoup") == (0.42, "")
    assert fallacy_measured_fields({"confidence": "beaucoup"})[0] == 0.42
    assert _confidence_note({"confidence": "beaucoup"}) == ""
