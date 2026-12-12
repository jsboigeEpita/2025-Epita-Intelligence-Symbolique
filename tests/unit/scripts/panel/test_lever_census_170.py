"""#170 (dispatch R1279) — the census of the panel levers, one table each.

The instrument reads a cycle's recorded states and prints one table per
lever, before and after, in counts only. Two properties are worth a witness:

* every lever is printed — a lever missing from the output is a lever that
  will not be closed by the reading;
* a lever that cannot run is **named**, never shown as a zero. The #3747
  record is absent on most cycles: absent means *no walk was counted*,
  never *no walk disagreed*, and the two are told apart by the key's
  presence, not by a count.

Privacy: invented text, opaque ids. The witness also checks that no text
of the state reaches the output — the tables carry counts only.

Deterministic: no JVM, no model call, no network.
"""

import json
from pathlib import Path

from scripts.panel import lever_census

#: Two units of one synthetic state. The first carries the writer's tail —
#: the shape #3961 counts; the second does not.
UNIT_PLAIN = "la proposition avancee par l'orateur ne tient pas"
UNIT_TAILED = "le rapport etablit trois chiffres que personne ne conteste"
TAIL = ' [quote: "une citation de tiers"]'

#: The justification that the quote-tail screen points at.
JUSTIFICATION = "la citation de l'auteur est lue comme la parole d'un tiers"


def _state() -> dict:
    raw = (
        "Le rapport etablit trois chiffres que personne ne conteste ici. "
        "La proposition avancee par l'orateur ne tient pas."
    )
    return {
        "raw_text": raw,
        "identified_arguments": {
            "u1": UNIT_PLAIN,
            "u2": UNIT_TAILED + TAIL,
        },
        "argument_provenance": {
            "u1": {"offset": raw.index("La proposition"), "move_author": "speaker"},
            "u2": {"offset": 0, "move_author": "speaker"},
        },
        "identified_fallacies": {
            "f1": {
                "target_argument_id": "u1",
                "move_author": "reported",
                "justification": JUSTIFICATION,
            },
            "f2": {
                "target_argument_id": "u2",
                "move_author": "editorial",
                "justification": "une note de l'appareil",
            },
        },
        # The coverage entry of a cycle that recorded no walk.
        "analysis_coverage": {"fallacy_per_argument": {}},
    }


def _cycle(tmp_path: Path, doc: str = "synthetic") -> Path:
    states = tmp_path / "states"
    states.mkdir()
    (states / f"state_full_{doc}.json").write_text(
        json.dumps(_state(), ensure_ascii=False), encoding="utf-8"
    )
    return states


def _read(states: Path, capsys) -> str:
    code = lever_census.main([str(states)])
    assert code == 0
    return capsys.readouterr().out


def _section(output: str, title: str) -> str:
    """The lines of one lever's table."""
    body = output.split(f"== {title}", 1)[1]
    return body.split("==", 1)[0]


def _rows(section: str) -> dict:
    """The counters of one lever's table, read from its rows."""
    counters = {}
    for line in section.splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[0] != "counter":
            try:
                counters[parts[0]] = int(parts[2])
            except ValueError:
                continue
    return counters


def test_every_lever_prints_its_own_table(tmp_path, capsys):
    """Each lever of the five is named in the output."""
    output = _read(_cycle(tmp_path), capsys)
    for title, _source, _lever in lever_census.LEVERS:
        assert f"== {title}" in output


def test_a_lever_that_cannot_run_is_named_not_zero(tmp_path, capsys):
    """The #3747 record is absent: the lever is named, and shows no zero."""
    output = _read(_cycle(tmp_path), capsys)
    section = _section(output, "#3747 author disagreements")
    assert "NOT MEASURABLE" in section
    # No counter row at all: a zero would be a lie.
    assert "disagreements" not in _rows(section)


def test_the_counts_are_the_records_of_the_states(tmp_path, capsys):
    """The tables count what the states hold, not what they hold elsewhere."""
    output = _read(_cycle(tmp_path), capsys)
    quote_tail = _rows(_section(output, "#3961 quote tail"))
    assert quote_tail["records"] == 2
    assert quote_tail["units_carrying_the_tail"] == 1
    editorial = _rows(_section(output, "#3919 editorial author"))
    assert editorial["outside"] == 1
    frames = _rows(_section(output, "#3741 frame window"))
    assert frames["frames_built"] == 2


def test_a_missing_states_directory_is_refused(tmp_path, capsys):
    """No directory, no measure: the instrument refuses instead of reading."""
    code = lever_census.main([str(tmp_path / "nowhere")])
    assert code == 2
    assert "states directory not found" in capsys.readouterr().out


def test_the_output_carries_no_text_of_the_state(tmp_path, capsys):
    """Counts only: no unit text, no justification, no tail."""
    output = _read(_cycle(tmp_path), capsys)
    assert UNIT_PLAIN not in output
    assert UNIT_TAILED not in output
    assert JUSTIFICATION not in output
    assert "une citation de tiers" not in output
