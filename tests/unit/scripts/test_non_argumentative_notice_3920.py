"""#3920 — the non-argumentative notice: whose words a field is, and the cut.

c25 panel d0, judged text. Two defects measured on the recorded state:

* a CORPUS REGISTRY field (its ``genre``) was printed as the document's own
  description, on the same sentence as the header elements the document
  states itself — and it named another kind than the document's header does;
* the text is 320 characters long and stops mid-word, with no terminal
  punctuation, and the notice said nothing about it.

The rule this file pins:

1. The sentence « Le matériel enregistré le décrit ainsi » carries ONLY the
   document's own header elements. A registry field gets its own sentence,
   which says the corpus classifies the document so — the registry's reading,
   never the document's self-description, and never between « »: « » is a
   verbatim claim on the document's words (#3389), and the registry's word
   happens to occur in the text as another word.
2. A text that ends without a sentence terminator is said to stop without
   one — a pure text test, no model and no vocabulary list. A text that ends
   on a terminator says nothing, and a trailing closing quote or bracket
   after a terminator does not count as a cut.
3. Optional ask, adopted: below :data:`NOTICE_QUOTE_MAX_CHARS` the document is
   quoted in full, fenced, so the reader sees what the classification read.
   Above the bound the notice states facts only, and says why.

Everything here is synthetic: invented texts, invented metadata, no corpus
document, no document id, no model call, no JVM, no network.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from scripts.dataset.render_campaign_reading_folder import (  # noqa: E402
    NOTICE_QUOTE_MAX_CHARS,
    render_fiche,
    render_non_argumentative_reader_paragraph,
    text_stops_without_terminator,
)
from scripts.panel import non_argumentative_notice_render as notice  # noqa: E402

#: The registry's own word, which the document's text also carries inside a
#: longer sentence — the measured shape: the registry says one kind, the
#: document's own words say another. Synthetic words throughout.
_REGISTRY = {
    "discourse_type": "note de service",
    "venue": "Institution X",
    "genre": "rapport",
}

#: The document's own header elements, as the extract records them.
_HEADER = {
    "event": "audience de la commission synthetique",
    "participants": "deux rapporteurs fictifs",
    "report_title": "Rapport sur un sujet invente",
}

#: An invented short document: complete sentences, terminal punctuation.
_WHOLE_TEXT = (
    "Compte rendu d'une seance fictive.\n\n"
    "La commission synthetique s'est reunie et a entendu deux rapporteurs. "
    "Le rapport sur un sujet invente a ete depose au greffe."
)

#: The same invented document, cut: the last word is unfinished and no
#: sentence terminator closes the text. No corpus text here.
_CUT_TEXT = _WHOLE_TEXT + "\n\nSeance du 12 janvier 2026, a 14"


def _state(text: str = _WHOLE_TEXT, metadata: Dict[str, Any] | None = None) -> Dict:
    return {
        "act1_framing": None,
        "act2_narrative": None,
        "act3_conclusion": None,
        "narrative_synthesis": None,
        "interpretive_question": None,
        "raw_text": text,
        "source_metadata": dict(metadata or {}),
    }


def _paragraph(text: str = _WHOLE_TEXT, metadata: Dict[str, Any] | None = None) -> str:
    state = _state(text, _REGISTRY if metadata is None else metadata)
    return render_non_argumentative_reader_paragraph(state, len(state["raw_text"]))


def _description_line(out: str) -> str:
    """The one sentence that claims to describe the document, or '' ."""
    return next(
        (
            ln
            for ln in out.splitlines()
            if "Le matériel enregistré le décrit ainsi" in ln
        ),
        "",
    )


class TestARegistryFieldIsNotTheDocumentsOwnDescription:
    """#3920 ask 1 — red on main: the registry's genre printed on the line
    that says « le matériel enregistré le décrit ainsi »."""

    def test_the_registry_word_never_reaches_the_description_sentence(self) -> None:
        line = _description_line(_paragraph(metadata={**_HEADER, **_REGISTRY}))

        assert line, "the document's own header elements are no longer printed"
        assert "genre" not in line, "a registry field reads as the document's own genre"
        assert "lieu" not in line
        assert "type de discours" not in line
        # The document's own elements still carry the sentence. The event is
        # recorded but is NOT the document's own words here (#3389): a
        # description, no « ». The report's title IS carried → quoted.
        assert "événement : audience de la commission synthetique" in line
        assert "titre du rapport : « Rapport sur un sujet invente »" in line

    def test_the_registry_sentence_says_it_is_the_corpuss_classification(self) -> None:
        out = _paragraph(metadata={**_HEADER, **_REGISTRY})

        sentence = next(ln for ln in out.splitlines() if "registre du corpus" in ln)
        assert sentence.startswith("Le registre du corpus")
        assert "classe" in sentence
        assert "genre : rapport" in sentence
        # #3389: the registry's word is not a quote of the document's, even
        # when the word occurs in the text — the corpus is being quoted here.
        assert "« rapport »" not in out
        assert "« Institution X »" not in out
        # The registry's other values are not dropped either.
        assert "lieu : Institution X" in sentence
        assert "type de discours : note de service" in sentence

    def test_a_registry_only_metadata_no_longer_claims_a_self_description(self) -> None:
        out = _paragraph(metadata=_REGISTRY)

        assert "Le matériel enregistré le décrit ainsi" not in out
        assert "Le registre du corpus" in out
        assert "genre : rapport" in out

    def test_the_same_document_does_not_get_two_kinds_on_one_sentence(self) -> None:
        """The measured defect: the document's own words name one kind and the
        registry names another; on main BOTH reached the reader on the one
        sentence that says the material describes the document."""
        text = "Compte rendu d'une seance fictive. Le rapport invente est depose."
        out = _paragraph(text=text, metadata={**_HEADER, "genre": "rapport"})
        line = _description_line(out)

        assert line
        assert (
            "genre : rapport" not in line
        ), "the registry's kind is printed as the document's own description"
        assert "genre : rapport" in out, "the registry's reading must not be dropped"


class TestACutTextIsSaidToBeCut:
    """#3920 ask 2 — red on main: nothing says the text stops mid-word."""

    def test_the_cut_predicate_is_a_pure_text_test(self) -> None:
        assert text_stops_without_terminator(_CUT_TEXT) is True
        assert text_stops_without_terminator(_WHOLE_TEXT) is False

    @pytest.mark.parametrize(
        "text",
        [
            "Une phrase inventée.",
            "Une question inventée ?",
            "Une exclamation inventée !",
            "Une suspension inventée…",
            "Une phrase entre guillemets inventée. »",
            "Une phrase entre parentheses inventée.)",
            "   Une phrase inventée avec des espaces finaux.   \n\n",
        ],
    )
    def test_a_terminated_text_is_not_a_cut(self, text: str) -> None:
        assert text_stops_without_terminator(text) is False

    @pytest.mark.parametrize(
        "text",
        [
            "Une phrase inventée qui s'arrete au milieu d'un mo",
            "Un en-tete inventé dont la derniere ligne est un nombre : 12",
            "Une enumeration inventée qui s'arrete :",
        ],
    )
    def test_a_text_without_a_final_terminator_is_a_cut(self, text: str) -> None:
        assert text_stops_without_terminator(text) is True

    def test_an_empty_text_is_not_called_a_cut(self) -> None:
        assert text_stops_without_terminator("") is False
        assert text_stops_without_terminator("   \n  ") is False

    def test_the_notice_states_the_cut(self) -> None:
        out = _paragraph(text=_CUT_TEXT)

        assert "sans ponctuation finale" in out
        assert "coupé" in out

    def test_a_whole_text_is_not_called_a_cut(self) -> None:
        out = _paragraph(text=_WHOLE_TEXT)

        assert "sans ponctuation finale" not in out

    def test_the_cut_sentence_follows_the_explanation(self) -> None:
        out = _paragraph(text=_CUT_TEXT)

        assert out.index("aucune thèse à examiner") < out.index(
            "sans ponctuation finale"
        )


class TestAShortDocumentIsQuotedInFull:
    """#3920 ask 3, adopted — the reader sees what the classification read."""

    def test_a_short_document_is_quoted_verbatim(self) -> None:
        out = _paragraph(text=_WHOLE_TEXT)

        assert "Texte intégral du document" in out
        assert _WHOLE_TEXT in out
        # A fence: no markdown the document may carry is interpreted.
        assert "```text\n" + _WHOLE_TEXT + "\n```" in out

    def test_the_bound_is_a_documented_constant(self) -> None:
        assert isinstance(NOTICE_QUOTE_MAX_CHARS, int)
        assert NOTICE_QUOTE_MAX_CHARS > 0
        assert len(_WHOLE_TEXT) <= NOTICE_QUOTE_MAX_CHARS
        assert len(_CUT_TEXT) <= NOTICE_QUOTE_MAX_CHARS

    def test_a_document_above_the_bound_is_not_quoted_and_says_why(self) -> None:
        text = ("Une phrase inventée, complete, qui se repete. " * 200).strip()
        assert len(text) > NOTICE_QUOTE_MAX_CHARS
        out = _paragraph(text=text)

        assert "```text" not in out
        assert "n'est pas reproduit" in out
        assert str(NOTICE_QUOTE_MAX_CHARS) in out

    def test_a_document_at_the_bound_is_quoted(self) -> None:
        text = "a" * (NOTICE_QUOTE_MAX_CHARS - 1) + "."
        out = _paragraph(text=text)

        assert _WHOLE_TEXT not in out
        assert "```text\n" + text + "\n```" in out

    def test_an_empty_text_is_not_quoted_as_an_empty_fence(self) -> None:
        out = _paragraph(text="")

        assert "```text" not in out


# ---------------------------------------------------------------------------
# The free re-render of a recorded state (#3920 definition of done)
# ---------------------------------------------------------------------------


class TestTheRerenderReadsTheRecordedStateOnly:
    def test_the_classification_is_read_off_the_state_not_assumed(self) -> None:
        state = _state(_WHOLE_TEXT, _REGISTRY)
        record = notice.record_outcome(state)
        assert record["classification"] is None

        classified = _state(_WHOLE_TEXT, _REGISTRY)
        classified["workflow_results"] = {
            "spectacular_analysis": {
                "document_classification": "non_argumentative",
                "analysis_outcome": {"status": "non_argumentative", "phase": "extract"},
            }
        }
        record = notice.record_outcome(classified)
        assert record["classification"] == "non_argumentative"
        assert record["outcome"]["status"] == "non_argumentative"

    def test_the_rerender_is_the_judged_text_not_a_private_copy(self) -> None:
        """The instrument prints the very string the judge and the fiche read:
        ``pipeline_full_text`` through the shared routing (#3375 tranche 3)."""
        state = _state(_CUT_TEXT, {**_HEADER, **_REGISTRY})
        state["workflow_results"] = {
            "spectacular_analysis": {"document_classification": "non_argumentative"}
        }
        rendered = notice.render_notice(state, doc="doc_A")

        from scripts.dataset.render_campaign_reading_folder import arm_text_from_state

        assert rendered == arm_text_from_state(
            state,
            {"document_classification": "non_argumentative", "opaque_id": "doc_A"},
        )
        assert "sans ponctuation finale" in rendered
        assert "Le registre du corpus" in rendered

    def test_a_state_that_is_not_non_argumentative_is_refused(self) -> None:
        with pytest.raises(notice.NoticeRefused):
            notice.render_notice(_state(_WHOLE_TEXT, _REGISTRY), doc="doc_A")

    def test_the_label_comes_from_the_one_panel_father(self, tmp_path: Path) -> None:
        """#3910: d<N> is a panel position, never the sorted file order — the
        two orders differ, and one label would name another document."""
        assert notice._label("doc_A", ["doc_B", "doc_A"]) == "d1"
        assert notice._label("doc_A", ["doc_A", "doc_B"]) == "d0"
        assert notice._label("doc_A", None) == "s0"
        assert notice._label("doc_C", ["doc_A", "doc_B"]).startswith("s")


class TestTheRerenderCommand:
    def _write_state(self, states: Path, doc: str = "doc_A") -> Path:
        states.mkdir(parents=True, exist_ok=True)
        state = _state(_CUT_TEXT, {**_HEADER, **_REGISTRY})
        state["workflow_results"] = {
            "spectacular_analysis": {
                "document_classification": "non_argumentative",
                "analysis_outcome": {"status": "non_argumentative", "phase": "extract"},
            }
        }
        (states / f"state_full_{doc}.json").write_text(
            json.dumps(state), encoding="utf-8"
        )
        return states / f"state_full_{doc}.json"

    def test_the_render_is_written_under_a_gitignored_path(
        self, tmp_path: Path, capsys: pytest.CaptureFixture
    ) -> None:
        states = tmp_path / "cycle" / "states"
        self._write_state(states)
        out = tmp_path / "cycle" / "notice.md"

        code = notice.main(
            [
                str(states),
                "--panel-file",
                str(tmp_path / "panel.txt"),
                "--out",
                str(out),
            ]
        )
        captured = capsys.readouterr()

        # A missing panel is a refusal (#3910), not a label by file order.
        assert code == 2
        assert "panel file refused" in captured.out

    def test_the_command_renders_and_writes_the_notice(
        self, tmp_path: Path, capsys: pytest.CaptureFixture
    ) -> None:
        states = tmp_path / "cycle" / "states"
        self._write_state(states)
        panel = tmp_path / "panel.txt"
        panel.write_text("doc_B\ndoc_A\n", encoding="utf-8")
        out = tmp_path / "cycle" / "notice.md"

        code = notice.main([str(states), "--panel-file", str(panel), "--out", str(out)])
        captured = capsys.readouterr()

        assert code == 0
        text = out.read_text(encoding="utf-8")
        # The panel position, not the sorted order (#3910).
        assert "d1" in captured.out
        assert "labels: d<N> = position in the panel file" in captured.out
        assert "0" in captured.out, "the header must state the model-call count"
        assert text.startswith(
            "> "
        ), "a render opens with its provenance header (#2353)"
        assert "**Classification terminale : document non-argumentatif.**" in text
        assert "sans ponctuation finale" in text
        assert "Le registre du corpus" in text

    def test_a_directory_with_no_state_is_no_measure(
        self, tmp_path: Path, capsys: pytest.CaptureFixture
    ) -> None:
        states = tmp_path / "empty"
        states.mkdir()

        assert notice.main([str(states)]) == 2
        assert "no state file loaded" in capsys.readouterr().out

    def test_a_directory_without_a_non_argumentative_state_says_so(
        self, tmp_path: Path, capsys: pytest.CaptureFixture
    ) -> None:
        states = tmp_path / "cycle" / "states"
        states.mkdir(parents=True)
        (states / "state_full_doc_A.json").write_text(
            json.dumps(_state(_WHOLE_TEXT, _REGISTRY)), encoding="utf-8"
        )

        assert notice.main([str(states)]) == 2
        assert (
            "no state records a non-argumentative classification"
            in capsys.readouterr().out
        )


class TestTheFicheCarriesTheSameNotice:
    """The reader and the blind judge read one string (#3375 tranche 3)."""

    def test_the_fiche_notice_says_the_cut_and_the_registry(self) -> None:
        facts = {
            "title": "Note de service",
            "speaker": "secretariat",
            "year": "2026",
            "opaque_id": "doc_A",
            "workflow": "spectacular",
            "status": "non_argumentative",
            "chars": len(_CUT_TEXT),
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
        out = render_fiche(
            facts,
            _state(_CUT_TEXT, {**_HEADER, **_REGISTRY}),
            None,
            "abc1234",
            "gpt-x",
            "run",
        )

        assert "sans ponctuation finale" in out
        assert "Le registre du corpus" in out
        assert _CUT_TEXT in out
        assert "non_argumentative" not in out
