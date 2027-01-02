"""The annex of the formal findings the act refuses (#3560, item 108).

Counted is not a finding either. On the c23a replay, the 19 statements the
reader's gate refuses are three whole frames the reader could not see, and
the repository's own rule says where the machinery lives (#1908). So the
refused are printed in a second fold that closes the document — each one
verbatim, under the title of its frame, with the class of its refusal — and
the act does not change.

What these witnesses hold:

* the fold prints exactly what the act does not print whole, nothing else: it
  is the complement of the act, not a dump of what its gate refuses;
* one plan feeds the act's section and the annex: what the act carries in a
  shorter form is printed in full there (#4115);
* the fold stands after the dimensional appendix, which keeps its own
  contract (« agrégats de traçabilité uniquement — pas de contenu de corpus »);
* the act and its verdict do not change.

All synthetic: no corpus text, no document identifier, no source name.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import List

from argumentation_analysis.reporting.restitution import render_refused_annex
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    Act3Result,
    build_act3_conclusion,
    build_act3_evidence,
)
from argumentation_analysis.reporting.restitution.act3_refused_annex import (
    REFUSED_ANNEX_LEAD,
    REFUSED_ANNEX_TITLE,
)
from argumentation_analysis.reporting.restitution.act3_render_contract import (
    RefusedFinding,
    read_act3_refusal_note,
    annex_findings_of,
    uncounted_section_plan,
)
from argumentation_analysis.reporting.restitution.pipeline_adapter import (
    build_restitution_acts,
    render_spectacular_restitution,
)
from argumentation_analysis.reporting.restitution.renderer import (
    render_restitution_report,
)

from .test_act3_conclusion_plugin import (
    _WOVEN_CONCLUSION,
    _bipolar_state,
    _stub_llm,
)

#: The reader-facing names of the lenses the fixtures carry.
_BIPOLAR_NAME = "les relations de soutien entre arguments"
_ASPIC_NAME = "l'argumentation défaisable"
_REVISION_NAME = "la révision des croyances"

#: What the fixtures state.
_SUPPORT_WITH_IDS = "« arg_7 » appuie « arg_8 »"
_MORPHOLOGY = "La révision la plus longue va de la thèse initiale → hypothèse révisée."

#: Clean alone; beside an act that counts another population under one
#: syntagme, it moves the gate (#2037) — refused by the act, not by the line.
_ACT_REFUSED = (
    "l'appui repose sur 3 arguments extraits de la première partie du discours"
)
_TWO_POPULATIONS = "Le récit compte 9 arguments extraits ici."

_ASPIC_RESULTS = [
    {
        "extensions": [["socle", "derivation_1"], ["socle", "derivation_2"]],
        "statistics": {},
    }
]

_ACT1 = (
    "### Ce que le discours dit\n\n"
    "Le locuteur défend une position et l'appuie sur deux mouvements : "
    "attaquer l'adversaire, puis établir une revendication."
)
_ACT2 = (
    "### Ce qui tient et ce qui ne tient pas\n\n"
    "Le second mouvement tient : la vertu de pertinence éclaire un argument "
    "lié à sa conclusion. Le premier ne tient pas : il dérape vers un "
    "ad hominem circonstanciel."
)

_IDS = RefusedFinding(
    frame=_BIPOLAR_NAME, klass="identifiants internes", statement=_SUPPORT_WITH_IDS
)
_NOTATION = RefusedFinding(
    frame=_REVISION_NAME, klass="notations techniques", statement=_MORPHOLOGY
)


def _finding(capability: str, label: str, statement: str) -> SimpleNamespace:
    return SimpleNamespace(capability=capability, label=label, statement=statement)


def _evidence(*findings: SimpleNamespace) -> SimpleNamespace:
    return SimpleNamespace(structured_findings=list(findings))


def _act(state: SimpleNamespace) -> str:
    """The act as the producer leaves it — a fixed writer, no LLM, no network."""
    result: Act3Result = asyncio.run(
        build_act3_conclusion(state, llm_callable=_stub_llm(_WOVEN_CONCLUSION))  # type: ignore[arg-type]
    )
    return result.narrative


def _report_state(supports: List[List[str]]) -> SimpleNamespace:
    """A state the report is rendered from: bipolar names its nodes by
    ``supports`` (raw ids are refused, words are carried); ASPIC+ is clean."""
    bare = _bipolar_state(supports, aspic_results=_ASPIC_RESULTS)
    act3 = _act(bare)
    return _bipolar_state(
        supports,
        aspic_results=_ASPIC_RESULTS,
        act1_framing=_ACT1,
        act2_narrative=_ACT2,
        act3_conclusion=act3,
    )


def _lines(annex: str) -> List[str]:
    return [line for line in annex.splitlines() if line.startswith("- *(")]


class TestTheFold:
    def test_nothing_refused_prints_no_fold(self) -> None:
        assert render_refused_annex([]) == ""

    def test_the_fold_opens_on_its_title_and_says_what_it_carries(self) -> None:
        annex = render_refused_annex([_IDS])
        assert annex.startswith("\n<details>\n<summary>" + REFUSED_ANNEX_TITLE)
        assert "(repliée par défaut)</summary>" in annex
        assert REFUSED_ANNEX_LEAD in annex
        assert annex.rstrip().endswith("</details>")
        assert annex.count("<details>") == 1 and annex.count("</details>") == 1

    def test_the_fold_counts_its_findings_and_its_frames(self) -> None:
        assert "- 1 constat ; 1 cadre" in render_refused_annex([_IDS])
        assert "- 2 constats ; 2 cadres" in render_refused_annex([_IDS, _NOTATION])

    def test_each_finding_stands_under_its_frame_with_its_class(self) -> None:
        annex = render_refused_annex([_IDS, _NOTATION])
        lines = annex.splitlines()
        bipolar = lines.index(f"#### {_BIPOLAR_NAME}")
        revision = lines.index(f"#### {_REVISION_NAME}")
        assert bipolar < revision
        assert (
            lines[bipolar + 2] == f"- *(identifiants internes)* — {_SUPPORT_WITH_IDS}"
        )
        assert lines[revision + 2] == f"- *(notations techniques)* — {_MORPHOLOGY}"
        assert len(lines[bipolar + 1 : revision]) == 3  # blank, finding, blank

    def test_two_findings_of_one_frame_share_one_title(self) -> None:
        other = RefusedFinding(
            frame=_BIPOLAR_NAME, klass="notations techniques", statement="Autre énoncé."
        )
        annex = render_refused_annex([_IDS, other])
        assert annex.count("#### ") == 1
        assert _lines(annex) == [
            f"- *(identifiants internes)* — {_SUPPORT_WITH_IDS}",
            "- *(notations techniques)* — Autre énoncé.",
        ]

    def test_the_fold_holds_nothing_but_the_refused(self) -> None:
        """The complement of the act, item by item — never a dump."""
        annex = render_refused_annex([_IDS, _NOTATION])
        body = [line for line in annex.splitlines() if line.strip()]
        allowed = {
            "<details>",
            f"<summary>{REFUSED_ANNEX_TITLE} (repliée par défaut)</summary>",
            REFUSED_ANNEX_LEAD,
            "- 2 constats ; 2 cadres",
            f"#### {_BIPOLAR_NAME}",
            f"#### {_REVISION_NAME}",
            f"- *(identifiants internes)* — {_SUPPORT_WITH_IDS}",
            f"- *(notations techniques)* — {_MORPHOLOGY}",
            "</details>",
        }
        assert set(body) == allowed

    def test_a_frame_named_with_markup_is_printed_as_it_is_named(self) -> None:
        """The title is the frame's own name: nothing is reformatted."""
        framed = RefusedFinding(
            frame="l'argumentation par hypothèses et contraires",
            klass="identifiants internes",
            statement="Énoncé.",
        )
        annex = render_refused_annex([framed])
        assert "\n#### l'argumentation par hypothèses et contraires\n" in annex


class TestOnePlanFeedsTheActAndTheAnnex:
    def test_the_annex_holds_the_refused_and_not_the_carried(self) -> None:
        state = _bipolar_state([["arg_7", "arg_8"]], aspic_results=_ASPIC_RESULTS)
        act3 = _act(state)
        items = annex_findings_of(act3, build_act3_evidence(state))
        annex = render_refused_annex(items)
        assert _SUPPORT_WITH_IDS in annex
        # ASPIC+ is carried by the act: it is not printed a second time.
        assert "s'excluent mutuellement" not in annex
        assert len(items) == 1 and items[0].frame == _BIPOLAR_NAME

    def test_what_the_act_refuses_is_what_the_annex_prints(self) -> None:
        state = _bipolar_state([["arg_7", "arg_8"]], aspic_results=_ASPIC_RESULTS)
        act3 = _act(state)
        evidence = build_act3_evidence(state)
        carried, refused = uncounted_section_plan(act3, evidence)
        items = annex_findings_of(act3, evidence)
        assert items == refused and len(carried) == 1
        assert len(_lines(render_refused_annex(items))) == len(refused) == 1

    def test_a_finding_the_act_prints_shorter_keeps_its_full_form(self) -> None:
        """#4115 — the act prints the reader's sentence, the annex the frame's
        own wording: nothing the frame established is lost."""
        full = "« un passage » : 2 dépendants recensés (« le premier », « le second »)"
        short = "2 arguments s'appuient sur un même passage."
        finding = _finding("bipolar_argumentation", _BIPOLAR_NAME, full)
        finding.reader_statement = short
        evidence = _evidence(finding)
        carried, refused = uncounted_section_plan(_WOVEN_CONCLUSION, evidence)
        assert carried == [(_BIPOLAR_NAME, short)] and refused == []
        items = annex_findings_of(_WOVEN_CONCLUSION, evidence)
        assert _lines(render_refused_annex(items)) == [f"- *(forme complète)* — {full}"]

    def test_a_record_of_the_frame_is_in_the_annex_only(self) -> None:
        finding = _finding("bipolar_argumentation", _BIPOLAR_NAME, "3 règles lues.")
        finding.reader_statement = ""
        evidence = _evidence(finding)
        carried, _refused = uncounted_section_plan(_WOVEN_CONCLUSION, evidence)
        assert carried == []
        items = annex_findings_of(_WOVEN_CONCLUSION, evidence)
        assert _lines(render_refused_annex(items)) == [
            "- *(relevé du cadre)* — 3 règles lues."
        ]

    def test_a_recorded_act_and_the_live_act_read_the_same(self) -> None:
        """The act carries the section; the reading strips the contract and
        applies it again, so the annex is the same with or without it."""
        state = _bipolar_state([["arg_7", "arg_8"]], aspic_results=_ASPIC_RESULTS)
        evidence = build_act3_evidence(state)
        live = _act(state)
        recorded = live[: live.index("### Ce que les cadres formels établissent")]
        assert annex_findings_of(recorded, evidence) == annex_findings_of(
            live, evidence
        )

    def test_no_silent_lens_no_annex(self) -> None:
        """A writer that counted every lens leaves nothing to the annex."""
        evidence = _evidence(
            _finding("bipolar_argumentation", _BIPOLAR_NAME, _SUPPORT_WITH_IDS)
        )
        counted = (
            "Un acte de synthèse.\n"
            "1 constat des relations de soutien entre arguments non repris sur 1"
        )
        assert annex_findings_of(counted, evidence) == []


class TestAFrameKeepsTheEvidenceOrder:
    def test_two_kinds_of_refusal_follow_the_evidence_not_the_reading(self) -> None:
        """The plan refuses in two passes — the statement alone, then the act.
        The annex prints a frame's findings in the evidence's order."""
        evidence = _evidence(
            _finding("bipolar_argumentation", _BIPOLAR_NAME, _ACT_REFUSED),
            _finding("bipolar_argumentation", _BIPOLAR_NAME, _SUPPORT_WITH_IDS),
        )
        items = annex_findings_of(_TWO_POPULATIONS, evidence)
        assert [item.klass for item in items] == [
            "garde de l'acte",
            "identifiants internes",
        ]
        assert _lines(render_refused_annex(items)) == [
            f"- *(garde de l'acte)* — {_ACT_REFUSED}",
            f"- *(identifiants internes)* — {_SUPPORT_WITH_IDS}",
        ]


class TestTheNoteOfARecordedActIsRead:
    """No act written since #4115 carries the note; the recorded ones do."""

    def test_an_act_with_a_note_states_two_counts(self) -> None:
        assert read_act3_refusal_note(
            "### Ce que les cadres formels établissent\n\n"
            "(1 constat sur 2 n'est pas recopié : tel qu'il est formulé, "
            "il ne se lit pas en prose ; il vit en annexe.)"
        ) == (1, 2)

    def test_the_plural_form_reads_the_same(self) -> None:
        assert read_act3_refusal_note(
            "### Ce que les cadres formels établissent\n\n"
            "(3 constats sur 6 ne sont pas recopiés : tels qu'ils sont "
            "formulés, ils ne se lisent pas en prose ; ils vivent en annexe.)"
        ) == (3, 6)

    def test_an_act_without_a_section_holds_no_note(self) -> None:
        assert read_act3_refusal_note(_WOVEN_CONCLUSION) is None
        assert read_act3_refusal_note("") is None

    def test_a_section_that_carries_everything_holds_no_note(self) -> None:
        section = (
            "### Ce que les cadres formels établissent\n\n"
            "Les constats formels établis pour ce document : \n\n"
            "- **cadre** — énoncé"
        )
        assert read_act3_refusal_note(section) is None

    def test_a_look_alike_outside_the_section_is_not_a_note(self) -> None:
        """The count is read under the section's head, never in the prose:
        a writer's own sentence is not the producer's note."""
        look_alike = "(5 constats sur 9 ne sont pas recopiés : phrase du rédacteur)"
        assert read_act3_refusal_note(look_alike) is None
        assert (
            read_act3_refusal_note(
                look_alike
                + "\n\n### Ce que les cadres formels établissent\n\n- **cadre** — énoncé"
            )
            is None
        )


class TestTheActDoesNotChange:
    def test_the_act_carries_no_fold(self) -> None:
        state = _bipolar_state([["arg_7", "arg_8"]], aspic_results=_ASPIC_RESULTS)
        act3 = _act(state)
        assert "<details>" not in act3
        assert REFUSED_ANNEX_TITLE not in act3
        assert _SUPPORT_WITH_IDS not in act3

    def test_the_document_with_the_annex_is_the_document_plus_the_annex(
        self,
    ) -> None:
        state = _report_state([["arg_7", "arg_8"]])
        acts = build_restitution_acts(state)
        items = annex_findings_of(acts.act3_conclusion, build_act3_evidence(state))
        plain = render_restitution_report(acts)
        folded = render_restitution_report(acts, refused_findings=items)
        assert folded.verdict == plain.verdict
        # The document with the annex is the document, and the annex at its end.
        assert folded.markdown.startswith(plain.markdown)
        assert folded.markdown.rstrip().endswith(render_refused_annex(items).rstrip())


class TestTheReportCarriesTheAnnex:
    def test_the_annex_closes_the_document_after_the_dimensional_appendix(
        self,
    ) -> None:
        document = render_spectacular_restitution(
            _report_state([["arg_7", "arg_8"]]), "doc_X"
        ).markdown
        assert document.count(REFUSED_ANNEX_TITLE) == 1
        at = document.index(REFUSED_ANNEX_TITLE)
        assert at > document.index("</details>")
        assert document.rstrip().endswith("</details>")
        assert _SUPPORT_WITH_IDS in document[at:]
        # folded by default, like the appendix
        assert document[at - 9 : at] == "<summary>"

    def test_the_dimensional_appendix_keeps_its_own_contract(self) -> None:
        """« Pas de contenu de corpus »: the refused statement, which quotes
        the document as the acts do, stands outside that block."""
        document = render_spectacular_restitution(
            _report_state([["arg_7", "arg_8"]]), "doc_X"
        ).markdown
        appendix = document[: document.index(REFUSED_ANNEX_TITLE)]
        assert "pas de contenu de corpus" in appendix
        assert _SUPPORT_WITH_IDS not in appendix

    def test_nothing_refused_no_annex(self) -> None:
        document = render_spectacular_restitution(_report_state([]), "doc_X").markdown
        assert REFUSED_ANNEX_TITLE not in document
        # A separate fold now lists the recorded fallacies, independently of
        # whether a formal finding was refused.
        assert document.count("<details>") == 2
        assert "<summary>Sophismes relevés, passage par passage</summary>" in document

    def test_the_annex_does_not_move_the_report_verdict(self) -> None:
        state = _report_state([["arg_7", "arg_8"]])
        report = render_spectacular_restitution(state, "doc_X")
        plain = render_restitution_report(build_restitution_acts(state))
        assert report.verdict == plain.verdict


class TestTheAnnexIsExported:
    def test_the_package_exports_the_renderers_of_its_folds(self) -> None:
        from argumentation_analysis.reporting.restitution import (  # noqa: F401
            render_appendix,
            render_refused_annex as exported,
        )

        assert exported is render_refused_annex
