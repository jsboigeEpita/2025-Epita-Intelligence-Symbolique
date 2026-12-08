"""#3392 — a non-argumentative document gets an explained refusal in French.

The v1 panel's one non-argumentative document (cycle 0) was classified
right and rendered as an English batch line carrying an internal issue
number — the batch's LOG line, on the reader's surface. The zero-shot
named what the document was and why no argument could be analysed; the
render taught the reader less. That was the panel's only ZEROSHOT_WINS.

The fix is a reader paragraph built ONLY from what the extract and the
corpus record put on the state (the metadata, through the same reader
labels the acts use) — no LLM call, nothing invented, and the batch log
line stays in the log.

Offline: no JVM, no network, no LLM.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from scripts.dataset.render_campaign_reading_folder import render_fiche
from scripts.dataset.run_corpus_batch import render_non_argumentative_restitution

#: 320 characters, a header listing a kind of document, an institution,
#: an event and a title — the panel's measured shape, synthetic words.
_FACTS = {
    "title": "Ordre du jour",
    "speaker": "secrétariat",
    "year": "2026",
    "opaque_id": "doc_A",
    "workflow": "spectacular",
    "status": "non_argumentative",
    "chars": 320,
    "args": 0,
    "fallacies": 0,
    "fol": 0,
    "pl": 0,
    "modal": 0,
    "wall_s": 3.5,
    "calls": 1,
    "cost": 0.0002,
    "reading_window_status": None,
    "restitution_acts_degraded": None,
    "classification": "non_argumentative",
    "outcome": {"status": "non_argumentative", "phase": "extraction"},
}

_STATE = {
    "act1_framing": None,
    "act2_narrative": None,
    "act3_conclusion": None,
    "narrative_synthesis": None,
    "interpretive_question": None,
    # The document's own words, as production states carry them: the three
    # recorded classification values appear in it — « » is provable (#3389).
    "raw_text": (
        "Note de service émise par l'Institution X. Ordre du jour de "
        "l'assemblée synthétique, année 2026."
    ),
    "source_metadata": {
        "discourse_type": "note de service",
        "title": "Ordre du jour",
        "venue": "Institution X",
        "date_or_year": "2026",
    },
}


def _fiche(facts=None, state=None) -> str:
    return render_fiche(
        dict(facts or _FACTS), dict(state or _STATE), None, "abc1234", "gpt-x", "run"
    )


class TestTheReaderGetsAFrenchParagraph:
    def test_the_paragraph_explains_the_absence_of_analysis(self):
        """On main the fiche carried the batch's English line instead."""
        out = _fiche()
        assert "n'a pas été lu comme une argumentation" in out
        assert "aucun argument" in out
        assert "aucune thèse à examiner" in out
        assert "ce n'est pas un échec" in out

    def test_the_paragraph_cites_the_recorded_metadata_under_reader_labels(self):
        out = _fiche()
        # #3920 ask 1 — this fixture holds NO header element: nothing claims
        # to be the document's self-description. The registry's fields print
        # on their own sentence, as the corpus's classification.
        assert "Le registre du corpus le classe ainsi" in out
        assert "Le matériel enregistré le décrit ainsi" not in out
        # The recorded kind and venue, under the SAME reader labels the
        # acts use (#3311) — never the raw state keys, and never between
        # « » (#3920: a registry value is not the document's words).
        assert "type de discours : note de service" in out
        assert "lieu : Institution X" in out
        assert "« note de service »" not in out
        assert "« Institution X »" not in out
        assert "discourse_type" not in out
        assert "venue :" not in out

    def test_no_english_and_no_issue_number_reachable_from_github(self):
        out = _fiche()
        assert "classified non-argumentative" not in out
        assert "#1909" not in out
        # Not even the raw classification id: the surface says it in French.
        assert "non_argumentative" not in out

    def test_the_classification_and_the_skipped_phases_stay_unchanged(self):
        out = _fiche()
        assert "**Classification terminale : document non-argumentatif.**" in out
        # No acts are produced — and none is faked as "absent".
        assert "### Acte I" not in out
        assert "*(absent de l'état" not in out


class TestTheGapIsNamedNotInvented:
    def test_without_recorded_metadata_no_material_line_is_invented(self):
        """#3392 ask 2: an element the extract did not record is the gap —
        the paragraph says the absence, it does not write a description."""
        state = dict(_STATE)
        state["source_metadata"] = {}
        out = _fiche(state=state)
        assert "n'a pas été lu comme une argumentation" in out
        assert "Le matériel enregistré" not in out
        assert "Le registre du corpus" not in out
        assert "ce n'est pas un échec" in out

    def test_the_inputs_are_not_mutated(self):
        facts = dict(_FACTS)
        state = dict(_STATE)
        _fiche(facts, state)
        assert facts == _FACTS and state == _STATE


class TestTheBatchLogKeepsItsLine:
    def test_the_english_line_stays_where_it_belongs(self):
        """The log line is not removed — only taken out of the reader's
        text. This control must stay green on both trees."""
        line = render_non_argumentative_restitution(
            "doc_A", {"status": "non_argumentative", "phase": "extraction"}
        )
        assert "classified non-argumentative" in line
        assert "#1909" in line


class TestTheHeaderSElementsAreRecordedAndRead:
    """#3392 ask 2 — the extract records what its own header lists.

    The coordinator's ask: the gap closes by the EXTRACT recording the
    event, the participants and the report's title — not by an LLM call in
    the paragraph. Two producers carry it: ``expand_corpus`` reads
    extract-level metadata (dead before — a source-9-shaped extract carried
    fields nothing read), and the paragraph names the recorded elements
    under reader labels. Synthetic words throughout.
    """

    _HEADER_META = {
        "discourse_type": "compte rendu",
        "event": "audition de la commission synthétique",
        "participants": "deux rapporteures fictives",
        "report_title": "Rapport sur un sujet inventé",
    }

    #: The panel's measured shape (#3408 rework): the header CARRIES the
    #: report's title verbatim, words the event differently, and names the
    #: participants nowhere in its 320 characters.
    _HEADER_TEXT = (
        "Compte rendu. La commission s'est réunie en audition dans la "
        "journée. Rapport sur un sujet inventé, déposé au greffe."
    )

    def test_the_paragraph_names_the_three_elements(self):
        state = dict(_STATE)
        state["source_metadata"] = dict(self._HEADER_META)
        state["raw_text"] = self._HEADER_TEXT
        out = _fiche(state=state)
        # Carried by the document → between « » (#3389's rule, #3392).
        assert "titre du rapport : « Rapport sur un sujet inventé »" in out
        # Recorded but NOT the document's words → a description, no « ».
        assert "événement : audition de la commission synthétique" in out
        assert "participants : deux rapporteures fictives" in out
        assert "événement : «" not in out
        assert "participants : «" not in out
        # raw keys never reach the reader
        assert "report_title" not in out
        assert "event :" not in out

    def test_a_quoted_value_is_one_the_document_carries(self):
        """Born red on the first #3408 head: the paragraph « »-quoted every
        recorded value, so a composed event and absent participants read as
        the document's own words — the exact class #3389 exists to close.
        A value goes between « » only if the in-memory document carries it
        (``normalised_quote_in``); otherwise it prints as a description.
        #3920: the sentence that describes the document holds these header
        elements only — the registry's fields have left it."""
        state = dict(_STATE)
        state["source_metadata"] = dict(self._HEADER_META)
        state["raw_text"] = self._HEADER_TEXT
        out = _fiche(state=state)
        line = next(ln for ln in out.splitlines() if "Le matériel enregistré" in ln)
        # the carried one is quoted, the two uncarried ones are not
        assert "« Rapport sur un sujet inventé »" in line
        assert "« audition" not in line
        assert "« deux rapporteures" not in line
        # #3920: the registry's kind is the corpus's, and never quoted.
        registry_line = next(
            ln for ln in out.splitlines() if "Le registre du corpus" in ln
        )
        assert "type de discours : compte rendu" in registry_line
        assert "« compte rendu »" not in out

    def test_the_control_render_stays_byte_identical(self):
        """DoD: a render whose every recorded value the document carries
        keeps the exact bytes the paragraph always printed.

        #3542 ask 1 — the ONE expected string changes: the document's own
        header elements (the event, the participants, the report's title)
        now come before the registry's fields. The values, their quoting
        and their bytes are unchanged.
        #3920 — the registry's clause leaves that sentence: the document's
        own header is unchanged, byte for byte, and the corpus's
        classification is printed after it, unquoted, on its own line."""
        state = dict(_STATE)
        state["source_metadata"] = dict(self._HEADER_META)
        state["raw_text"] = (
            "Compte rendu de l'audition de la commission synthétique où "
            "deux rapporteures fictives ont présenté le rapport sur un "
            "sujet inventé aux membres."
        )
        out = _fiche(state=state)
        assert (
            "Le matériel enregistré le décrit ainsi — "
            "événement : « audition de la commission synthétique » ; "
            "participants : « deux rapporteures fictives » ; "
            "titre du rapport : « Rapport sur un sujet inventé »."
        ) in out
        assert (
            "Le registre du corpus le classe ainsi — type de discours : compte rendu."
            in out
        )

    def test_expand_corpus_reads_extract_level_metadata(self, monkeypatch):
        """Born red on main: the per-document record carried only the
        source-level classification — an extract recording its own event
        handed the reader nothing. The opaque-id salt comes from the test
        (monkeypatch), never from the CI's .env (#3408 rework: the seat's
        .env carries OPAQUE_ID_SALT, the CI's does not)."""
        monkeypatch.setenv("OPAQUE_ID_SALT", "sel-synthetique-3392")
        from scripts.dataset.run_corpus_batch import expand_corpus

        defs = [
            {
                "source_name": "Source synthétique",
                "extracts": [
                    {
                        "extract_id": "hdr",
                        "extract_name": "En-tête",
                        "extract_text": "Un en-tête synthétique sans argument.",
                        "metadata": {
                            "event": "audition de la commission synthétique",
                            "participants": "deux rapporteures fictives",
                            "report_title": "Rapport sur un sujet inventé",
                        },
                    }
                ],
            }
        ]
        docs, _omitted, _skipped = expand_corpus(defs)
        assert len(docs) == 1
        meta = docs[0]["metadata"]
        assert meta["event"] == "audition de la commission synthétique"
        assert meta["participants"] == "deux rapporteures fictives"
        assert meta["report_title"] == "Rapport sur un sujet inventé"

    def test_extract_metadata_does_not_erase_source_classification(self, monkeypatch):
        """#1906 precedence, extract layer: an explicit value wins, but the
        source-level fields the extract does not mention survive. Salt via
        monkeypatch — the CI's .env has no OPAQUE_ID_SALT."""
        monkeypatch.setenv("OPAQUE_ID_SALT", "sel-synthetique-3392")
        from scripts.dataset.run_corpus_batch import expand_corpus

        defs = [
            {
                "source_name": "Discourspolitiquefr",
                "metadata": {"era": "2020-2029"},
                "extracts": [
                    {
                        "extract_text": "Un extrait synthétique.",
                        "metadata": {"event": "un événement enregistré"},
                    }
                ],
            }
        ]
        docs, _omitted, _skipped = expand_corpus(defs)
        meta = docs[0]["metadata"]
        assert meta["event"] == "un événement enregistré"
        assert meta["era"] == "2020-2029"
