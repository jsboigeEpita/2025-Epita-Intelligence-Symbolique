"""#3094 — the reading record names what each bound fed.

The R1101 defect (paid pass, doc_A): Act II tied a head-read bound to a
judgment produced by whole-unit specialists working mid-document (quality and
counter at 0.42/0.50 of the text), then widened it to "toute conclusion
globale". The father was the record's contract: it listed ONLY the bounded
sites — nothing said what each read had fed, and no line said the run's
whole-text basis (89 units, 83 anchored beyond the head).

Each reading line names what its read fed (capability + the results resting on
it, counts from the state's own tables), and the record carries the whole-text
basis from ``argument_provenance`` (units, producers, bands, span).

The record is read where the reader finds it, in the folded appendix
(:func:`format_reading_ledger`, #4115): the prompts no longer hold it (#4322),
so a writer has no bound left to attach to a judgment.

Counts and opaque ids only, synthetic document.
"""

from types import SimpleNamespace

from argumentation_analysis.reporting.restitution.reading_record import (
    _whole_text_basis,
    build_reading_record,
    format_reading_ledger,
)

_DOC_CHARS = 56_430
_EXTRACT_WINDOW = 3000
_PL_WINDOW = 4000

# Shaped like the R1101 run, scaled to 6 units: the LLM extraction read the
# head (3 units under the 3000 bound), the heuristic splitter anchored units
# at 0.42, 0.50 and 0.89 of the text — the mid-document material the quality
# and counter judgments actually rested on.
_OFFSETS_LLM = (100, 1_500, 2_900)
_OFFSETS_KB = (23_700, 28_200, 50_200)


def _state(with_units=True, llm_offsets=None, kb_offsets=None):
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
    state.reading_window_status = {
        "fact_extraction": {
            "status": "selected",
            "offset": 0,
            "window": _EXTRACT_WINDOW,
        },
        "propositional_logic": {
            "status": "selected",
            "offset": 0,
            "window": _PL_WINDOW,
        },
        "fol_reasoning": {"status": "selected", "offset": 0, "window": _PL_WINDOW},
        # The fallacy workflow's sites (lot 7): the descent line must name
        # its confirmed findings in the reader's French (R1102 rework).
        "fallacy_widenet": {"status": "selected", "offset": 0, "window": 8000},
        "fallacy_descent": {"status": "selected", "offset": 0, "window": 500},
    }
    if llm_offsets is None:
        llm_offsets = _OFFSETS_LLM
    if kb_offsets is None:
        kb_offsets = _OFFSETS_KB
    if with_units:
        prov = {}
        for i, off in enumerate(llm_offsets):
            prov[f"arg_{i}"] = {
                "producer": "llm_extract",
                "offset": off,
                "offset_basis": "producer-recorded",
            }
        for i, off in enumerate(kb_offsets):
            prov[f"arg_{10 + i}"] = {
                "producer": "kb_heuristic",
                "offset": off,
                "offset_basis": "producer-recorded",
            }
        state.argument_provenance = prov
    else:
        state.argument_provenance = {}
    # The results each capability actually wrote on this synthetic run: the
    # fed phrases must carry their counts from the state, not a hand list.
    # #3105: real states tag each retained fallacy with the path that
    # produced it — an untagged entry is legacy, counted apart from the
    # descent, so this fixture tags its one fallacy as the descent's.
    state.identified_fallacies = {
        "fallacy_1": {
            "type": "Appel à l'autorité",
            "detection_paths": ["fallacy_descent"],
        }
    }
    state.propositional_analysis_results = [{"satisfiable": True}]
    state.fol_analysis_results = [{"satisfiable": True}]
    state.counter_arguments = [{"target": "arg_10"}]
    state.governance_decisions = []
    return state


def _ledger(state):
    return "\n".join(format_reading_ledger(build_reading_record(state)))


def test_each_bounded_line_names_what_it_fed():
    """(a) The tie the R1101 render lacked: every bounded line says which
    results rest on it — the extraction line names its LLM units against the
    whole population, the logic lines what their reading gave the formulas."""
    ledger = _ledger(_state())
    assert "a alimenté" in ledger
    # The extraction line names its own units (3 llm_extract of 6 total): the
    # split that keeps a head bound from being read as the run's whole basis.
    assert "3 unités sur 6" in ledger
    # A logic line names the vocabulary its window gave, never the formulas.
    assert "l'inventaire des atomes propositionnels" in ledger
    assert "la signature FOL" in ledger


def test_the_ledger_carries_the_whole_text_basis():
    """(b) The line the R1101 render generalized away: the run's material is
    N units spread over the text (bands, span)."""
    ledger = _ledger(_state())
    assert "BASE DE L'ANALYSE" in ledger and "TEXTE ENTIER" in ledger
    assert "6 unités" in ledger
    assert "3/3 bandes" in ledger
    assert "0.89" in ledger


def test_head_only_control_the_basis_is_the_opening():
    """Control: when only head reads exist (no per-unit results past the
    bound), the basis line names the opening, never a fabricated whole-text
    basis, and the bounded k-of-N stays said."""
    ledger = _ledger(_state(with_units=False))
    assert "l'ouverture du document" in ledger
    assert "TEXTE ENTIER" not in ledger
    assert f"{_EXTRACT_WINDOW} des {_DOC_CHARS}" in ledger


def test_the_header_follows_the_measured_bands():
    """R1102 rework: the header's claim follows the measurement (#3073 shape
    — a label never stronger than its fact). Units anchored in the opening
    only (1/3 bands): the line states the measured span, never « TEXTE
    ENTIER »; the corpus campaign hits such documents (extraction stays in
    the head)."""
    # All six units anchored in the opening (max 2 100 / 56 430 = 0.04):
    # 1/3 bands, span 0.00–0.04 — the exact shape the campaign hits when
    # the extraction never leaves the head.
    ledger = _ledger(
        _state(llm_offsets=(100, 1_500, 2_000), kb_offsets=(300, 1_200, 2_100))
    )
    assert "BASE DE L'ANALYSE" in ledger
    assert "TEXTE ENTIER" not in ledger
    assert "1/3 bandes" in ledger and "0.00–0.04" in ledger


def test_unanchored_units_claim_no_span():
    """R1102 rework, absent-anchor control: units without offsets make no
    span claim at all — no « TEXTE ENTIER », the non-measurement is named."""
    state = _state()
    for entry in state.argument_provenance.values():
        entry.pop("offset", None)
    ledger = _ledger(state)
    assert "TEXTE ENTIER" not in ledger
    assert "étendue non dite" in ledger


def test_producers_render_under_reader_labels():
    """R1102 rework: raw producer ids never reach the reader (#2980 shape) —
    one label table, the way sites have theirs; an unknown producer keeps its
    id rather than being dropped."""
    ledger = _ledger(_state())
    assert "kb_heuristic" not in ledger and "llm_extract" not in ledger
    assert "découpage heuristique" in ledger and "extraction LLM" in ledger

    odd = SimpleNamespace(argument_provenance={"a": {"producer": "producer_mystery"}})
    assert "producer_mystery" in _whole_text_basis(odd, 100)


def test_fallacy_descent_fed_is_reader_french():
    """R1102 rework: « au state » is internal jargon — the descent line names
    its confirmed findings in the reader's French (« retenus »)."""
    ledger = _ledger(_state())
    assert "au state" not in ledger
    assert "1 retenu" in ledger or "retenus" in ledger
