# -*- coding: utf-8 -*-
"""#3741 — Act II counted a move that is not the speaker's as the speaker's.

The closed vocabulary of ``move_author`` carries five values (#3754). Act II's
split was BINARY: ``is_reported_move`` on one side, everything else on the
speaker's. So ``character``, ``audience`` and ``editorial`` — a gesture of a
character of the fiction, an interjection of the audience, a line of the text's
own apparatus (an editor's or a translator's note) — entered the speaker's
tally and their Procédé line read as a dérapage the locuteur commits.

The defect predates #3741 (#3390 opened ``character`` and ``audience``), but
#3741's definition of done says it plainly: « a bracketed editorial span is
attributed neither to the speaker nor to a reported party ».

The witnesses below are one per value of the vocabulary:

* ``speaker`` — the control: it still counts, still builds its movement, and
  no new block appears (green on both sides);
* ``reported`` — the control #3180 already owns: carried apart, named in the
  reported block, never the speaker's (green on both sides);
* ``character``, ``audience``, ``editorial`` — the three that fell through:
  out of the speaker's tally, out of every movement, named apart with the ONE
  clause their value carries (``move_author_note``). RED on the head that
  fixes them;
* the SILENT record — no ``move_author`` keeps today's attribution: not
  stated is not speaker-stated (#1019).

Plus the narrowed exception of ``_positioned_unit_entry`` (the coordinator's
minor point): a defect of the PRODUCER must not be filed under « no record ».

The labels here are synthetic: no source name, no corpus text.
"""

from types import SimpleNamespace

import pytest

_TARGET = "arg_86"


def _fallacy_record(**overrides):
    record = {
        "type": "Tu quoque",
        "family": "Obstruction",
        "justification": "Une justification synthétique : le geste décrit "
        "n'appartient pas au locuteur.",
        "target_argument_id": _TARGET,
    }
    record.update(overrides)
    return record


def _state(fallacies):
    return SimpleNamespace(
        propositional_analysis_results=None,
        fol_analysis_results=None,
        modal_analysis_results=None,
        identified_arguments={
            _TARGET: {"id": _TARGET, "description": "Une unité du texte."},
        },
        identified_fallacies=fallacies,
    )


def _evidence(fallacies):
    from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
        build_act2_evidence,
    )

    return build_act2_evidence(_state(fallacies))


def _prompt(fallacies):
    from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
        build_act2_prompt,
    )

    return build_act2_prompt(_evidence(fallacies))


_OTHER_BLOCK = "SOPHISMES D'AUTRE VOIX, NON COMMIS PAR LE LOCUTEUR"


class TestTheSpeakersOwnMoveIsUnchanged:
    """The control — today's attribution, green on both sides."""

    def test_it_still_counts_and_still_builds_its_movement(self):
        evidence = _evidence({"fallacy_1": _fallacy_record(move_author="speaker")})
        assert evidence.fallacies_total == 1
        assert "Procédé : « Tu quoque »" in _prompt(
            {"fallacy_1": _fallacy_record(move_author="speaker")}
        )

    def test_no_other_voice_block_appears_for_it(self):
        fallacies = {"fallacy_1": _fallacy_record(move_author="speaker")}
        assert _OTHER_BLOCK not in _prompt(fallacies)
        # getattr default: the control must test TODAY's attribution, not the
        # presence of the new field (green on both sides).
        assert getattr(_evidence(fallacies), "other_voice_fallacies", []) == []


class TestAReportedMoveKeepsItsOwnBlock:
    """The control #3180 already owns — green on both sides."""

    def test_it_stays_apart_from_the_speaker_and_in_the_reported_block(self):
        evidence = _evidence(
            {
                "fallacy_29": _fallacy_record(
                    move_author="reported", move_author_label="l'opposant"
                )
            }
        )
        assert evidence.fallacies_total == 0
        assert [f.fallacy_id for f in evidence.reported_fallacies] == ["fallacy_29"]
        assert getattr(evidence, "other_voice_fallacies", []) == []
        prompt = _prompt(
            {
                "fallacy_29": _fallacy_record(
                    move_author="reported", move_author_label="l'opposant"
                )
            }
        )
        assert "SOPHISMES RAPPORTÉS, NON COMMIS PAR LE LOCUTEUR" in prompt
        assert _OTHER_BLOCK not in prompt


class TestTheOtherThreeAuthorsAreTheSpeakersNeither:
    """The three that fell through the binary split — red before the fix."""

    @pytest.mark.parametrize("author", ["character", "audience", "editorial"])
    def test_it_enters_no_speaker_tally(self, author):
        evidence = _evidence({"fallacy_1": _fallacy_record(move_author=author)})
        assert (
            evidence.fallacies_total == 0
        ), f"a {author} move is not the locuteur's dérapage"

    @pytest.mark.parametrize("author", ["character", "audience", "editorial"])
    def test_it_builds_no_movement(self, author):
        prompt = _prompt({"fallacy_1": _fallacy_record(move_author=author)})
        assert (
            "Procédé : « Tu quoque »" not in prompt
        ), "the Procédé line is where the report makes the locuteur commit it"

    @pytest.mark.parametrize("author", ["character", "audience", "editorial"])
    def test_it_is_carried_apart_and_named(self, author):
        evidence = _evidence({"fallacy_1": _fallacy_record(move_author=author)})
        carried = getattr(evidence, "other_voice_fallacies", [])
        assert [f.fallacy_id for f in carried] == ["fallacy_1"]
        assert carried[0].target_arg_id == _TARGET
        assert evidence.reported_fallacies == []

    @pytest.mark.parametrize(
        "author,clause",
        [
            ("character", "PERSONNAGE : geste commis par un personnage de la fiction"),
            ("audience", "PUBLIC : interjection du public, pas le fait du locuteur"),
            (
                "editorial",
                "NOTE : geste de l'appareil du texte",
            ),
        ],
    )
    def test_the_prompt_names_it_with_its_own_clause(self, author, clause):
        prompt = _prompt({"fallacy_1": _fallacy_record(move_author=author)})
        assert _OTHER_BLOCK in prompt
        assert clause in prompt
        # The unit stays VISIBLE (surfaced, not dropped — #1019); the prompt
        # names it by its legend label, never by its opaque id.
        assert "l'unité" in prompt
        assert "en fait état" in prompt

    @pytest.mark.parametrize("author", ["character", "audience", "editorial"])
    def test_it_is_not_in_the_reported_block(self, author):
        """Three different things: a reported party, a character, the apparatus."""
        prompt = _prompt({"fallacy_1": _fallacy_record(move_author=author)})
        assert "SOPHISMES RAPPORTÉS" not in prompt


class TestTheSilentRecordKeepsTodaysAttribution:
    """No ``move_author``: not stated is not speaker-stated (#1019)."""

    def test_it_still_counts_as_the_speakers(self):
        evidence = _evidence({"fallacy_29": _fallacy_record()})
        assert evidence.fallacies_total == 1
        assert getattr(evidence, "other_voice_fallacies", []) == []


class TestTheProducerDefectIsNotAMissingRecord:
    """The coordinator's minor point: the narrowed exception.

    ``_positioned_unit_entry`` caught EVERY exception of the producer, so a
    defect of the producer was filed under « no record » and the walk went on
    without the unit's frame — the failure mode the entry exists to prevent.
    """

    def test_a_malformed_state_still_reads_as_unplaced(self):
        """A state of the wrong shape must never sink the walk."""
        import argumentation_analysis.orchestration.invoke_callables as inv

        broken = SimpleNamespace(
            identified_arguments={"reading_1": "not a mapping"},
            argument_provenance={},
        )
        assert inv._positioned_unit_entry(broken, "reading_1") is None

    def test_a_defect_of_the_producer_raises_instead_of_being_hidden(self, monkeypatch):
        import argumentation_analysis.orchestration.invoke_callables as inv

        def _boom(state, unit_id):
            raise RuntimeError("producer defect")

        monkeypatch.setattr(inv, "anchored_unit_record", _boom)
        with pytest.raises(RuntimeError):
            inv._positioned_unit_entry(SimpleNamespace(), "reading_1")
