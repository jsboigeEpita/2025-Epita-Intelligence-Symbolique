"""#2850 lot 6 — the recorded reading bounds are told once, in the appendix.

The trace has spoken each reading window since lot 4 (``Lecture : k des N``) and
the #1737 table records every selection a state-carrying site makes. Lot 6 had
Acts II and III quote them; the reports then told the reader our windows in
place of the document. The code now writes what was read after the writer
(#4115) and the folded appendix keeps every recorded line; the prompts hold
neither the lines nor the rule about them (#4322).

Synthetic opaque values only.
"""

from types import SimpleNamespace

from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_evidence,
    build_act2_prompt,
)
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    build_act3_evidence,
    build_act3_prompt,
)
from argumentation_analysis.reporting.restitution.reading_record import (
    build_reading_record,
    format_reading_ledger,
)

_DOC_CHARS = 50_000
_EXTRACT_WINDOW = 3000
_COLLAB_WINDOW = 1500


def _state(recorded=True):
    state = SimpleNamespace()
    state.raw_text = "x" * _DOC_CHARS
    state.source_metadata = {}
    state.stakes_and_stakeholders = {
        "stakes": [],
        "stakeholders": [],
        "rhetorical_register": "",
        "discursive_arena": "",
    }
    state.deanonymized = True
    state.reading_window_status = (
        {
            "fact_extraction": {
                "status": "selected",
                "offset": 0,
                "window": _EXTRACT_WINDOW,
            },
            # The lot-5-measured-live row: the collaborative debate's
            # fallback window, whose Acts clause lot 5 explicitly deferred.
            "collaborative_debate": {
                "status": "selected",
                "offset": _DOC_CHARS - _COLLAB_WINDOW,
                "window": _COLLAB_WINDOW,
            },
        }
        if recorded
        else {}
    )
    return state


def _ledger(state):
    return "\n".join(format_reading_ledger(build_reading_record(state)))


def test_the_ledger_quotes_every_recorded_bound():
    """One record: the k-of-N of every recorded site, the collaborative
    debate's fallback window (lot 5) with the others."""
    ledger = _ledger(_state())
    assert f"{_EXTRACT_WINDOW} des {_DOC_CHARS}" in ledger
    assert "débat collaboratif" in ledger
    assert f"{_COLLAB_WINDOW} des {_DOC_CHARS}" in ledger


def test_no_prompt_hands_our_windows_to_the_writer():
    state = _state()
    for prompt in (
        build_act2_prompt(build_act2_evidence(state)),
        build_act3_prompt(build_act3_evidence(state)),
    ):
        assert "LECTURES DE L'ANALYSE" not in prompt
        assert str(_EXTRACT_WINDOW) not in prompt
        assert str(_COLLAB_WINDOW) not in prompt


def test_no_recorded_reading_no_line():
    """Control: nothing recorded → nothing said (and never an invented bound)."""
    assert _ledger(_state(recorded=False)) == ""


def test_a_short_document_read_whole_says_so():
    """A window at or above the document length is a full read, said as
    such — never as a truncation."""
    state = _state()
    state.raw_text = "y" * 1000
    ledger = _ledger(state)
    assert "lu en entier" in ledger
    assert "lecture de 3000 des 1000" not in ledger
