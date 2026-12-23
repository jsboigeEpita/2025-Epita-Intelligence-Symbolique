"""#3556 (c25 item) — the name-replay instrument reads the production check.

The instrument must follow the producer rather than a private copy: every
count here is produced by ``anchor_player`` and the same helpers the door and
the render use. The fixtures are synthetic, opaque and tiny; no corpus text
enters the repository.
"""

from __future__ import annotations

import json

import pytest

from scripts.panel import strategist_naming_replay as replay
from scripts.panel._common import OutputRefused, REPO_ROOT

#: The c25 shape, invented: the reply's name is a compound the text rewrites
#: inside its second conjunct.
TEXT_REWORDED = (
    "Les archivistes et les greffiers des registres municipaux ont signé "
    "le relevé. Le secrétariat a diffusé la note."
)
NAME_REWORDED = "Archivistes et greffiers municipaux"

#: The 02/12 residual, invented: the document names the player across a double
#: space and a line break.
TEXT_SPACED = "Le comité  des\nusagers a publié son avis. Le préfet l'a commenté."

#: The c26 shape, invented: the reply's name is a given name and a surname;
#: the document carries the surname alone.
TEXT_SURNAME = "Brennot a demandé le retrait du texte avant la fin du mois."


def _write_state(directory, doc, raw_text, players):
    payload = {
        "state": {
            "raw_text": raw_text,
            "strategic_read": {"players": players},
        }
    }
    (directory / f"state_full_{doc}.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )


def _states_dir(tmp_path, players, raw_text=TEXT_REWORDED, doc="alpha"):
    directory = tmp_path / "states"
    directory.mkdir()
    _write_state(directory, doc, raw_text, players)
    return directory


class TestTheInstrumentFollowsTheProducer:
    def test_a_reworded_compound_flips_with_its_cause(self, tmp_path):
        players = [{"name": NAME_REWORDED, "role": "corps de greffe", "stance": "for"}]
        summary, rows_by_doc = replay.measure(
            _states_dir(tmp_path, players),
        )

        assert len(summary["flips_up"]) == 1
        assert summary["causes"]["conjunct"] == 1
        player = rows_by_doc["alpha"][0]
        assert player["named_before"] is False
        assert player["named_after"] is True
        assert player["offset_after"] == TEXT_REWORDED.find("archivistes")

    def test_a_whitespace_naming_flips_with_its_cause(self, tmp_path):
        players = [{"name": "comité des usagers", "role": "association"}]
        summary, _ = replay.measure(_states_dir(tmp_path, players, TEXT_SPACED))

        assert summary["causes"]["whitespace"] == 1
        assert summary["flips_up"][0]["offset_after"] == TEXT_SPACED.find("comité")

    def test_a_surname_naming_flips_with_its_cause(self, tmp_path):
        players = [{"name": "Camille Brennot", "role": "élue municipale"}]
        summary, rows_by_doc = replay.measure(
            _states_dir(tmp_path, players, TEXT_SURNAME)
        )

        assert summary["causes"]["surname"] == 1
        assert summary["flips_up"][0]["offset_after"] == TEXT_SURNAME.find("Brennot")
        assert rows_by_doc["alpha"][0]["named_after"] is True

    def test_a_three_token_personal_name_flips_with_the_surname_cause(self, tmp_path):
        """#3556 (c26, item 199) — the instrument follows the producer's
        shape guard: a personal name of three tokens or more flips on the
        same ``surname`` cause, and a descriptive label does not flip."""
        players = [{"name": "Camille A. Brennot", "role": "élue municipale"}]
        summary, rows_by_doc = replay.measure(
            _states_dir(tmp_path, players, TEXT_SURNAME)
        )

        assert summary["causes"]["surname"] == 1
        assert summary["flips_up"][0]["offset_after"] == TEXT_SURNAME.find("Brennot")
        assert rows_by_doc["alpha"][0]["named_after"] is True
        assert replay.cause_of("Camille A. Brennot", TEXT_SURNAME) == "surname"
        assert replay.cause_of("Auditoire de Brennot", TEXT_SURNAME) == "none"

    def test_a_quoted_player_is_not_part_of_the_no_quote_population(self, tmp_path):
        players = [
            {"name": "secrétariat", "quote": "a diffusé la note"},
            {"name": NAME_REWORDED, "role": "corps de greffe"},
        ]
        summary, rows_by_doc = replay.measure(_states_dir(tmp_path, players))

        assert summary["players"] == 2
        assert summary["no_quote"] == 1
        quoted = rows_by_doc["alpha"][0]
        assert quoted["quoted"] is True
        assert quoted["named_after"] is False  # a quoted player records no name

    def test_a_name_the_text_does_not_carry_never_flips(self, tmp_path):
        players = [{"name": "Commission des finances", "role": "budget"}]
        summary, _ = replay.measure(_states_dir(tmp_path, players))

        assert summary["flips_up"] == []
        assert summary["named_after"] == 0


class TestTheReport:
    def test_it_prints_the_counts_and_the_provenance(self, tmp_path, capsys):
        players = [{"name": NAME_REWORDED, "role": "corps de greffe"}]
        directory = _states_dir(tmp_path, players)

        code = replay.main([str(directory)])

        assert code == 0
        out = capsys.readouterr().out
        assert "flips +1/-0" in out
        assert "TOTAL states=1 players=1 flips_up=1" in out
        assert "model calls: 0" in out
        assert "state files loaded=1" in out

    def test_no_state_loaded_is_exit_two_and_not_a_zero(self, tmp_path, capsys):
        empty = tmp_path / "empty"
        empty.mkdir()

        code = replay.main([str(empty)])

        assert code == 2
        assert "a zero over no state is not a measurement" in capsys.readouterr().out

    def test_a_panel_file_labels_the_panel_positions(self, tmp_path, capsys):
        directory = tmp_path / "states"
        directory.mkdir()
        _write_state(directory, "beta", TEXT_REWORDED, [{"name": NAME_REWORDED}])
        _write_state(directory, "alpha", TEXT_SPACED, [{"name": "comité des usagers"}])
        panel = tmp_path / "panel.txt"
        panel.write_text("beta\nalpha\n", encoding="utf-8")

        replay.main([str(directory), "--panel-file", str(panel)])

        out = capsys.readouterr().out
        assert "d0: +1" in out
        assert "d1: +1" in out

    def test_without_a_panel_the_labels_are_not_positions(self, tmp_path, capsys):
        directory = tmp_path / "states"
        directory.mkdir()
        _write_state(directory, "beta", TEXT_REWORDED, [{"name": NAME_REWORDED}])
        _write_state(directory, "alpha", TEXT_SPACED, [{"name": "comité des usagers"}])

        replay.main([str(directory)])

        out = capsys.readouterr().out
        assert "s0: +1" in out
        assert "s1: +1" in out
        assert "d0:" not in out


class TestTheSheetStaysOutOfGit:
    def test_a_tracked_sheet_path_is_refused(self, tmp_path):
        players = [{"name": NAME_REWORDED, "role": "corps de greffe"}]
        directory = _states_dir(tmp_path, players)
        tracked = REPO_ROOT / "scripts" / "panel" / "_replay_should_be_refused.tsv"

        with pytest.raises(OutputRefused):
            replay.main([str(directory), "--sheet", str(tracked)])

        assert not tracked.exists()

    def test_a_sheet_outside_the_repository_is_written(self, tmp_path, capsys):
        players = [{"name": NAME_REWORDED, "role": "corps de greffe"}]
        directory = _states_dir(tmp_path, players)
        sheet = tmp_path / "flips.tsv"

        replay.main([str(directory), "--sheet", str(sheet)])

        assert sheet.exists()
        text = sheet.read_text(encoding="utf-8")
        assert text.startswith(
            "cycle\tdoc\tplayer\tname\trole\tcause\toffset\tsentence"
        )
        assert "conjunct" in text
        assert "1 flip(s) written" in capsys.readouterr().out


class TestTheCauseNamesTheStep:
    def test_the_steps_are_named_in_the_producer_order(self):
        assert replay.cause_of("archivistes", TEXT_REWORDED) == "plain"
        assert replay.cause_of("comité des usagers", TEXT_SPACED) == "whitespace"
        assert replay.cause_of("Préfet", TEXT_SPACED) == "plain"
        assert replay.cause_of("", TEXT_REWORDED) == "no_name"
        assert replay.cause_of("Commission des finances", TEXT_REWORDED) == "none"
        assert replay.cause_of("Camille Brennot", TEXT_SURNAME) == "surname"
        # The step that finds the surname: an ordinary word is not one.
        assert replay.cause_of("Camille Rivière", "Le texte suit la rivière.") == "none"
