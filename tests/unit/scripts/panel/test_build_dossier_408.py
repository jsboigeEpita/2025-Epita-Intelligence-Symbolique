# -*- coding: utf-8 -*-
"""#3374, queue row 408 — the dossier a first-time reader opens.

The user reads last, once, if the exhaustion holds. The material was spread
over ten folders; this producer puts it together from what a cycle RECORDED.

What is witnessed here, on SYNTHETIC records only (invented documents,
invented reports, no corpus, no model call):

- a complete build writes one page to start from and one page per document,
  and the console names the panel the labels follow;
- a state or an item code never reaches a page without its words; a code
  this producer does not know stops the run before anything is written;
- how a cycle ended is said from its own record: a reading held is not said
  refused, the sentence the cycle wrote stays one click away, and every
  reason the runner can record has its words — read from its sources, both
  ways;
- what a judge found severe is written with the sentences it rests on;
- a missing piece stops the run and names itself — nothing is written; a
  piece waived on purpose is written, and the first page says so;
- what is shown is what was read: a frozen text that no longer reproduces
  its fingerprint, a zero-shot that is not the one the judges compared, a
  witness that carries the generic brief — each is refused by name;
- an output git would track is refused, and an existing dossier is replaced
  only when the run was told to;
- a document the record declares non-argumentative gets a notice, not a
  verdict and not a gap — and when judges read it anyway, the page says
  both, instead of hiding one;
- the producer is keyless: a full build loads no pipeline runtime and
  changes no key of the environment;
- the vocabulary of the grid is pinned to the judge's own, so a state added
  there cannot reach a page without its words here.
"""

from __future__ import annotations

import ast
import hashlib
import html
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.panel import _common  # noqa: E402
from scripts.panel import build_dossier as dossier  # noqa: E402

#: Invented texts: no corpus word, no real document id.
REPORT_A = (
    "### Acte I — cadrage\n\n"
    "Le texte inventé cherche à faire admettre qu'une règle provisoire "
    "s'impose à tous.\n\n"
    "### Acte II — récit\n\n"
    "Il avance par trois exemples inventés, puis par une généralisation.\n\n"
    "## Motifs transversaux\n\n"
    "Un motif inventé traverse le texte.\n\n"
    "## Notes du pipeline\n\n"
    "```\nancres: " + "x" * 160 + "\n```\n"
)
REPORT_B = (
    "### Acte I — cadrage\n\n"
    "Le texte inventé parle d'une file d'attente <script>alert('x')</script> "
    "et d'une date.\n"
)
GENERIC_A = (
    "# Réponse inventée\n\n"
    "La réponse inventée à la consigne générale, sur le texte A.\n"
)
GENERIC_B = "La réponse inventée à la consigne générale, sur le texte B.\n"
MAPPED_A = (
    "# Réponse inventée à la question bien posée\n\n"
    "La réponse inventée à la question bien posée, sur le texte A.\n"
)
MAPPED_B = "La réponse inventée à la question bien posée, sur le texte B.\n"

SEVERE_M2: Dict[str, Any] = {
    "code": "M2",
    "severity": "severe",
    "on_central_thesis": False,
    "pipeline_quote": "Notre rapport affirme que le texte veut une règle unique.",
    "zeroshot_quote": "Le zero-shot lit que le texte demande de la patience.",
    "document_quote": "Le document dit qu'il faut attendre.",
    "note": "relevée à deux lectures",
    "support": 5,
}
SEVERE_M1_CENTRAL: Dict[str, Any] = {
    "code": "M1",
    "severity": "severe",
    "on_central_thesis": True,
    "zeroshot_quote": "Le zero-shot remarque la date finale du texte.",
    "support": 4,
}
MODERATE_M1: Dict[str, Any] = {
    "code": "M1",
    "severity": "moderate",
    "on_central_thesis": False,
    "zeroshot_quote": "Le zero-shot remarque un détail mineur.",
    "support": 4,
}
CREDIT_S1: Dict[str, Any] = {
    "code": "S1",
    "on_central_thesis": False,
    "pipeline_quote": "Le rapport conclut par un verdict de logique formelle.",
    "support": 5,
}
CREDIT_S4: Dict[str, Any] = {
    "code": "S4",
    "on_central_thesis": False,
    "pipeline_quote": "Le rapport dit lui-même ce qu'il n'a pas couvert.",
    "support": 4,
}

#: What a build must not load: the pipeline's runtime, and its key holder.
HEAVY = ("semantic_kernel", "jpype", "torch", "openai", "project_core")

_CAPTURE = pytest.CaptureFixture[str]


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _shown(text: str) -> str:
    """A text as the page carries it: a quote of the record is written inert,
    so an apostrophe of the record is not an apostrophe of the page."""
    return html.escape(text, quote=True)


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")


def _row(
    doc: str,
    *,
    state: Optional[str] = "PIPELINE_SUPPLIES",
    kept: Optional[List[Mapping[str, Any]]] = None,
    votes: Optional[Mapping[str, int]] = None,
    fragile: bool = False,
) -> Dict[str, Any]:
    """A consensus row, shaped like the ones a judge's consensus records."""
    return {
        "opaque_id": doc,
        "state": state,
        "kept": list(kept or []),
        "consensus": {
            "passes": 6,
            "need": 4,
            "parsed": 6,
            "votes": dict(
                votes or {"core": 4, "severe": 1, "abstain": 0, "parsed": 6, "need": 4}
            ),
            "fragile": fragile,
        },
        "pipeline_degraded": False,
        "pipeline_empty_acts": [],
        "zeroshot_truncated": False,
    }


def _answer(doc: str, text: str, brief: str) -> Dict[str, Any]:
    """One zero-shot answer, as the arm stamps it (#4026)."""
    return {
        "provenance": {
            "model": "modele-invente",
            "command": "python scripts/dataset/run_zeroshot_arm.py",
            "prompt_name": brief,
            "prompt_sha256": _sha(brief),
        },
        "opaque_id": doc,
        "answer": text,
    }


def _arm(directory: Path, answers: Mapping[str, Mapping[str, Any]]) -> Path:
    """A zero-shot arm: one answer file per document."""
    directory.mkdir(parents=True, exist_ok=True)
    for doc, record in answers.items():
        _write_json(directory / f"{doc}.json", record)
    return directory


def _reader_table(path: Path) -> Path:
    """The table of the reader-alone measure, shaped like the one it writes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "table": [
                    {
                        "reader": "lecteur-invente-1",
                        "form": "pipeline",
                        "yes": 7,
                        "partial": 1,
                        "total": 10,
                        "centrale": 4,
                        "centrale_yes": 3,
                        "centrale_partial": 0,
                        "centrale_total": 4,
                    },
                    {
                        "reader": "lecteur-invente-2",
                        "form": "mapped",
                        "yes": 4,
                        "partial": 2,
                        "total": 10,
                        "centrale": 4,
                        "centrale_yes": 2,
                        "centrale_partial": 1,
                        "centrale_total": 4,
                    },
                ],
                "decoys": {"lecteur-invente-1": [1, 40], "lecteur-invente-2": [0, 40]},
                "agreement": [38, 40],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return path


class Family:
    """A judge family's consensus, before it is written."""

    def __init__(
        self,
        name: str = "l6",
        *,
        family: str = "famille-inventee",
        model: str = "modele-juge-invente",
        brief: str = "generic",
        rows: Optional[Dict[str, Mapping[str, Any]]] = None,
        size: int = 6,
        judged_sha: Optional[Mapping[str, str]] = None,
        compared_sha: Optional[Mapping[str, str]] = None,
    ) -> None:
        self.name = name
        self.family = family
        self.model = model
        self.brief = brief
        self.size = size
        self.judged_sha = judged_sha
        self.compared_sha = compared_sha
        self.rows: Dict[str, Mapping[str, Any]] = (
            dict(rows)
            if rows is not None
            else {
                "doc_a": _row(
                    "doc_a", kept=[SEVERE_M2, SEVERE_M1_CENTRAL, MODERATE_M1, CREDIT_S1]
                ),
                "doc_b": _row(
                    "doc_b",
                    state="PIPELINE_SUPPLIES_WITH_GAP",
                    kept=[CREDIT_S4],
                    votes={
                        "core": 4,
                        "severe": 3,
                        "abstain": 0,
                        "parsed": 6,
                        "need": 4,
                    },
                ),
            }
        )


class Cycle:
    """A synthetic cycle: frozen texts, judge families, two zero-shot arms."""

    def __init__(
        self,
        root: Path,
        tag: str = "t9",
        *,
        families: Optional[List[Family]] = None,
        panel: Optional[List[str]] = None,
        with_record: bool = True,
    ) -> None:
        """By default the cycle records a panel that lists ``doc_b`` first:
        the labels are then ``d0`` for ``doc_b`` and ``d1`` for ``doc_a`` —
        the order no file order gives."""
        self.tag = tag
        self.root = root
        self.cycle = root / "panel_cycles" / tag
        self.texts = {"doc_a": REPORT_A, "doc_b": REPORT_B}
        self.frozen_at = "2026-12-30T22:14:03+00:00"
        self.families = families if families is not None else [Family()]
        self.record: Dict[str, Any] = {
            "tag": tag,
            "stage": "all",
            "started": "2026-12-30T20:00:00+00:00",
            "ended": "2026-12-30T23:00:00+00:00",
            "zeroshot_dir": str(root / "zeroshot_generic"),
            "passes": 6,
            "head": "0" * 40,
            "exit_code": 0,
            "stopped": None,
        }
        self._write_texts()
        self.generic = _arm(
            root / "zeroshot_generic",
            {
                "doc_a": _answer("doc_a", GENERIC_A, "generic"),
                "doc_b": _answer("doc_b", GENERIC_B, "generic"),
            },
        )
        self.mapped = _arm(
            root / "zeroshot_mapped",
            {
                "doc_a": _answer("doc_a", MAPPED_A, "mapped"),
                "doc_b": _answer("doc_b", MAPPED_B, "mapped"),
            },
        )
        self.reader = _reader_table(root / "reader" / "table.json")
        self.gaps = root / "gaps.md"
        self.gaps.write_text(
            "# Ce qui reste\n\n| Classe | Nature |\n|---|---|\n"
            "| exemple | se répare |\n",
            encoding="utf-8",
        )
        self.panel: Optional[Path] = None
        if panel is None or panel:
            listed = panel if panel is not None else ["doc_b", "doc_a"]
            self.panel = root / "panel.txt"
            self.panel.write_text("\n".join(listed) + "\n", encoding="utf-8")
            self.record["panel_file"] = str(self.panel)
            self.record["panel_size"] = len(listed)
        for family in self.families:
            self.write_family(family)
        if with_record:
            self.write_record()

    # -- the pieces --------------------------------------------------------

    def _write_texts(self) -> None:
        folder = self.cycle / "judged_text"
        folder.mkdir(parents=True, exist_ok=True)
        documents = {}
        for doc, text in self.texts.items():
            (folder / f"{doc}.txt").write_text(text, encoding="utf-8")
            documents[doc] = {"sha256": _sha(text), "bytes": len(text)}
        _write_json(
            folder / "MANIFEST.json",
            {"frozen_at": self.frozen_at, "documents": documents},
        )

    def family_dir(self, family: Family) -> Path:
        return (
            self.root / f"judge_panel_3375_{self.tag}_{family.name}_cons{family.size}"
        )

    def family(self, name: str) -> Family:
        return next(one for one in self.families if one.name == name)

    def write_family(self, family: Family) -> Path:
        """The consensus folder of one family: its record and one row per
        document."""
        directory = self.family_dir(family)
        directory.mkdir(parents=True, exist_ok=True)
        judged = (
            dict(family.judged_sha)
            if family.judged_sha is not None
            else {doc: _sha(text) for doc, text in self.texts.items()}
        )
        compared = (
            dict(family.compared_sha)
            if family.compared_sha is not None
            else {"doc_a": _sha(GENERIC_A), "doc_b": _sha(GENERIC_B)}
        )
        _write_json(
            directory / "META.json",
            {
                "judge_model": family.model,
                "judge_family": family.family,
                "pipeline_model": "modele-invente",
                "consensus_of": [f"p{index}" for index in range(family.size)],
                "consensus_need": 4,
                "zeroshot_prompt": {"name": family.brief, "sha256": _sha(family.brief)},
                "judged_text": {"sha256": judged},
                "zeroshot_input": {"dir": str(self.generic), "fingerprint": compared},
            },
        )
        for doc, row in family.rows.items():
            _write_json(directory / f"{doc}.json", row)
        return directory

    def write_record(self) -> None:
        _write_json(self.cycle / "cycle.json", self.record)

    def rewrite_row(self, name: str, doc: str, **changes: Any) -> None:
        """One family's row for one document, changed."""
        family = self.family(name)
        row = dict(family.rows[doc])
        row.update(changes)
        family.rows[doc] = row
        _write_json(self.family_dir(family) / f"{doc}.json", row)

    def drop_row(self, name: str = "l6", doc: str = "doc_b") -> None:
        """One family holds no row for one document."""
        del self.family(name).rows[doc]
        (self.family_dir(self.family(name)) / f"{doc}.json").unlink()

    def notice(self, doc: str = "doc_b") -> None:
        """The record classifies a document as non-argumentative."""
        _write_json(
            self.cycle / "states" / f"state_full_{doc}.json",
            {
                "state": {
                    "workflow_results": {
                        "workflow-invente": {
                            "document_classification": "non_argumentative"
                        }
                    }
                }
            },
        )

    # -- the run -----------------------------------------------------------

    @property
    def out(self) -> Path:
        return self.root / "dossier" / self.tag

    def argv(self, **overrides: Any) -> List[str]:
        """The command line of a complete run; ``None`` drops an option."""
        args: Dict[str, Any] = {
            "--tag": self.tag,
            "--cycle-dir": str(self.cycle),
            "--results-root": str(self.root),
            "--zeroshot-dir": str(self.generic),
            "--witness-dir": str(self.mapped),
            "--reader": str(self.reader),
            "--gaps": str(self.gaps),
            "--out": str(self.out),
        }
        if self.panel is not None:
            args["--panel-file"] = str(self.panel)
        args.update(overrides)
        flat: List[str] = []
        for key, value in args.items():
            if value is None or value is False:
                continue
            if value is True:
                flat.append(key)
                continue
            for item in value if isinstance(value, list) else [value]:
                flat.extend([key, str(item)])
        return flat


def _run(cycle: Cycle, capsys: _CAPTURE, **overrides: Any) -> Tuple[int, str]:
    code = dossier.main(cycle.argv(**overrides))
    return code, capsys.readouterr().out


def _index(out: Path) -> str:
    return (out / "index.html").read_text(encoding="utf-8")


def _page(out: Path, label: str) -> str:
    return (out / f"document-{label}.html").read_text(encoding="utf-8")


def _labels_of(output: str) -> List[str]:
    """Every label the run printed at the head of a line."""
    labels: List[str] = []
    for line in output.splitlines():
        head = line.split(" |")[0].split(":")[0].strip()
        if re.fullmatch(r"[ds]\d+", head):
            labels.append(head)
    return labels


# ---------------------------------------------------------------------------
# The complete dossier
# ---------------------------------------------------------------------------


class TestTheCompleteDossier:
    def test_it_writes_one_page_to_start_from_and_one_page_per_document(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path, panel=["doc_b", "doc_a"])

        code, out = _run(cycle, capsys)

        assert code == dossier.EXIT_OK, out
        assert sorted(path.name for path in cycle.out.iterdir()) == [
            "BUILD.json",
            "document-d0.html",
            "document-d1.html",
            "index.html",
        ]
        assert "dossier: 3 pages written" in out

    def test_the_console_names_the_panel_the_labels_follow(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        """#3910: ``d<N>`` is a panel position, and the panel is named."""
        cycle = Cycle(tmp_path, panel=["doc_b", "doc_a"])

        _code, out = _run(cycle, capsys)

        assert "labels: d<N> = position in the panel file (" in out
        assert "panel.txt" in out
        assert sorted(_labels_of(out)) == ["d0", "d1"], out
        assert "doc_a" not in out and "doc_b" not in out, "an id reached the print"

    def test_the_console_prints_no_passage(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)

        _code, out = _run(cycle, capsys)

        assert "La réponse inventée" not in out
        assert "Le texte inventé" not in out
        assert "règle unique" not in out

    def test_the_index_opens_with_its_provenance(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)

        _run(cycle, capsys)

        index = _index(cycle.out)
        assert "provenance: python scripts/panel/build_dossier.py" in index
        assert "model calls: 0" in index
        assert "instrument_sha256=" in index

    def test_the_documents_come_in_the_panel_order(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        """The panel lists ``doc_b`` first: its label is ``d0``, and its page
        is linked first."""
        cycle = Cycle(tmp_path, panel=["doc_b", "doc_a"])

        _run(cycle, capsys)

        index = _index(cycle.out)
        assert index.index('href="document-d0.html"') < index.index(
            'href="document-d1.html"'
        )
        assert "Le texte inventé parle d'une file" in _page(cycle.out, "d0")

    def test_the_default_output_sits_under_the_results_root(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        """Without ``--out`` the dossier goes where the measures live — the
        one folder git ignores by default."""
        cycle = Cycle(tmp_path)

        code, _out = _run(cycle, capsys, **{"--out": None})

        assert code == dossier.EXIT_OK
        assert (tmp_path / "dossier" / "t9" / "index.html").is_file()
        # … and the default the command line names is one git ignores.
        _common.ensure_gitignored(
            _common.RESULTS_ROOT / "dossier" / "t9" / "index.html"
        )

    def test_a_state_is_never_written_without_its_words(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)

        _run(cycle, capsys)

        index = _index(cycle.out)
        assert "Apporte, sans faute grave retenue" in index
        assert "Apporte, avec une faute grave retenue" in index
        for state in ("PIPELINE_SUPPLIES", "PIPELINE_SUPPLIES_WITH_GAP"):
            for match in re.finditer(state, index):
                opening = index.rfind("<span ", 0, match.start())
                assert index[opening : match.start()] == '<span class="code">(', state

    def test_the_page_writes_the_words_of_a_verdict_and_its_votes(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)

        _run(cycle, capsys)

        page = _page(cycle.out, "d1")
        assert "Au moins un apport" in page
        assert "4 sur 6 retiennent un apport" in page
        assert "1 sur 6 une faute grave" in page

    def test_a_cycle_that_did_not_end_normally_says_so(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)
        cycle.record["exit_code"] = 1
        cycle.record["stopped"] = "memoire"
        cycle.write_record()

        _run(cycle, capsys)

        index = _index(cycle.out)
        assert "s’est arrêté avant sa fin" in index
        assert "que ce dossier ne traduit pas" in index
        assert "« memoire »" in index

    def test_what_the_judges_kept_is_counted_on_the_first_page(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)

        _run(cycle, capsys)

        index = _index(cycle.out)
        assert "Sur 2 verdicts : 1 « apporte, sans faute grave retenue »" in index
        assert "Fautes graves retenues : 2 (famille famille-inventee : 2)." in index


# ---------------------------------------------------------------------------
# How the cycle ended
# ---------------------------------------------------------------------------


#: A recorded stop: the reading of condition 2 held the cycle (exit 3).
HELD = "condition2 refused the cycle (rc 3) — see D:\\dossier\\logs\\condition2.log"


class TestHowTheCycleEnded:
    def test_a_stopped_cycle_says_why_in_words_and_keeps_the_reason(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)
        cycle.record["exit_code"] = 1
        cycle.record["stopped"] = HELD
        cycle.write_record()

        _run(cycle, capsys)

        index = _index(cycle.out)
        assert "s’est arrêté avant sa fin" in index
        assert "La raison, telle que le cycle l’a inscrite" in index
        assert "condition2 refused the cycle (rc 3)" in index

    def test_the_path_of_a_seat_never_reaches_the_page(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)
        cycle.record["exit_code"] = 1
        cycle.record["stopped"] = HELD
        cycle.write_record()

        _run(cycle, capsys)

        index = _index(cycle.out)
        assert "D:" not in index
        assert "condition2.log" not in index
        assert "…" in index

    def test_a_cycle_that_ended_well_says_nothing_of_an_end(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)

        _run(cycle, capsys)

        assert "La raison inscrite par le cycle" not in _index(cycle.out)

    def test_a_held_reading_is_not_said_refused(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        """Exit 3 of the reading is a hold — the counter does not move and
        the previous reading stays — not a refusal of the pair."""
        cycle = Cycle(tmp_path)
        cycle.record["exit_code"] = 1
        cycle.record["stopped"] = HELD
        cycle.write_record()

        _run(cycle, capsys)

        index = _index(cycle.out)
        assert "a été mise en attente" in index
        assert "le compteur n’avance pas" in index
        assert "a refusé ce cycle" not in index

    def test_a_refused_reading_is_said_refused(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)
        cycle.record["exit_code"] = 1
        cycle.record["stopped"] = HELD.replace("(rc 3)", "(rc 1)")
        cycle.write_record()

        _run(cycle, capsys)

        index = _index(cycle.out)
        assert "a refusé ce cycle" in index
        assert "mise en attente" not in index

    def test_the_recorded_reason_is_one_click_away_not_on_the_page(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        """The sentence the cycle wrote is English and carries the project's
        names: the words are on the page, the sentence under a fold."""
        cycle = Cycle(tmp_path)
        cycle.record["exit_code"] = 1
        cycle.record["stopped"] = HELD
        cycle.write_record()

        _run(cycle, capsys)

        index = _index(cycle.out)
        shown = index[: index.index("<details")]
        assert "la lecture de la condition 2" in shown
        assert "condition2" not in shown
        assert '<div class="flag">' in index and '<p class="flag">' not in index

    def test_a_reason_that_opens_with_a_path_still_has_its_words(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        """The refusal of a variant opens with the path of its record: words
        matched at the start of the sentence would never be read."""
        cycle = Cycle(tmp_path)
        cycle.record["exit_code"] = 1
        cycle.record["stopped"] = (
            "D:\\dossier\\pipeline.json: declared pin variant is not a series cycle"
        )
        cycle.write_record()

        _run(cycle, capsys)

        index = _index(cycle.out)
        assert "la comparaison est refusée" in index
        assert "que ce dossier ne traduit pas" not in index

    def test_an_exit_code_this_producer_does_not_know_stops_the_run(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)
        cycle.record["exit_code"] = 9
        cycle.write_record()

        code, out = _run(cycle, capsys)

        assert code == dossier.EXIT_REFUSED, out
        assert "exit code 9 has no words in this producer" in out
        assert not cycle.out.exists()

    def test_a_record_without_an_exit_code_stops_the_run(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)
        del cycle.record["exit_code"]
        cycle.write_record()

        code, out = _run(cycle, capsys)

        assert code == dossier.EXIT_REFUSED, out
        assert "the record carries no exit code for the cycle" in out
        assert not cycle.out.exists()

    def test_every_stop_reason_this_producer_names_is_still_written(self) -> None:
        """The words follow the writer: a reason ``run_cycle`` rewords must
        not be translated from a sentence that no longer exists."""
        sources = "\n".join(
            path.read_text(encoding="utf-8")
            for path in sorted((REPO_ROOT / "scripts" / "panel").glob("*.py"))
        )
        sources += (REPO_ROOT / "scripts" / "dataset" / "zeroshot_prompt.py").read_text(
            encoding="utf-8"
        )
        openings = [opening for opening, _words in dossier.STOP_WORDS]
        openings += [inside for inside, _words in dossier.STOP_WORDS_INSIDE]
        openings.append(dossier.CONDITION2_PREFIX)
        for opening in openings:
            assert opening in sources, opening

    def test_the_exit_codes_are_the_cycle_ones(self) -> None:
        source = (REPO_ROOT / "scripts" / "panel" / "run_cycle.py").read_text(
            encoding="utf-8"
        )
        assert (
            "EXIT_OK, EXIT_STOPPED, EXIT_JUDGES, EXIT_MEMORY_STOP = 0, 1, 2, 3"
            in source
        )
        assert set(dossier.EXIT_WORDS) == {0, 1, 2, 3}
        # The hold of the condition-2 reading is told apart by this code.
        reading = (REPO_ROOT / "scripts" / "panel" / "condition2.py").read_text(
            encoding="utf-8"
        )
        assert "EXIT_HELD = 3" in reading


#: The reasons the runner hands over as they are (``str(refused)``): the two
#: refusals of a variant, a comparator that changed, and the two act-pin
#: refusals.
HANDED_OVER_REASONS = (
    "D:\\dossier\\pipeline.json: declared pin variant is not a series cycle",
    "D:\\dossier\\pipeline.json: pipeline record is not an object",
    "tag c29 was judged against the zero-shot prompt `generic` and tag c30 "
    "against `mapped`: a verdict reads ONE comparator",
    "the sampling regime differs from the compared tag c29 on acts: the acts "
    "of the two cycles ran under another regime. Declare the change with "
    "--declare-act-pin-change acts",
    "the declared act pin change names acts, and this seat and the compared "
    "tag c29 agree on it: there is no change to declare",
)


def _string_of(node: ast.AST) -> str:
    """A string expression, rebuilt: the constants as written, a formatted
    value as ``X``, a call to ``str`` as its argument."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(
            (
                part.value
                if isinstance(part, ast.Constant)
                else (
                    _string_of(part.value)
                    if isinstance(part, ast.FormattedValue)
                    else "X"
                )
            )
            for part in node.values
        )
    if isinstance(node, ast.FormattedValue):
        return _string_of(node.value)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        if node.func.id == "str" and node.args:
            return _string_of(node.args[0])
        return "X"
    return ""


def _the_reasons_the_runner_can_record() -> List[str]:
    """Every sentence ``run_cycle`` can stop a cycle on, rebuilt from its
    syntax tree — not imported: the runner loads the pipeline's runtime."""
    source = (REPO_ROOT / "scripts" / "panel" / "run_cycle.py").read_text(
        encoding="utf-8"
    )
    samples: List[str] = []

    class Returned(ast.NodeVisitor):
        """What ``pipeline_problem`` hands back: directly, or by a name it
        bound to a sentence."""

        def __init__(self) -> None:
            self.bound: Dict[str, str] = {}

        def visit_Assign(self, node: ast.Assign) -> None:
            sample = _string_of(node.value)
            for target in node.targets:
                if sample and isinstance(target, ast.Name):
                    self.bound[target.id] = sample
            self.generic_visit(node)

        def visit_Return(self, node: ast.Return) -> None:
            if node.value is not None:
                sample = _string_of(node.value)
                if not sample and isinstance(node.value, ast.Name):
                    sample = self.bound.get(node.value.id, "")
                if sample:
                    samples.append(sample)
            self.generic_visit(node)

    returned = Returned()

    class Visitor(ast.NodeVisitor):
        def visit_Call(self, node: ast.Call) -> None:
            name = getattr(node.func, "id", "") or getattr(node.func, "attr", "")
            if name == "finish" and node.args:
                sample = _string_of(node.args[0])
                if sample:
                    samples.append(sample)
            self.generic_visit(node)

        def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
            if node.name == "pipeline_problem":
                returned.visit(node)
            self.generic_visit(node)

    Visitor().visit(ast.parse(source))
    samples.extend(HANDED_OVER_REASONS)
    return samples


class TestTheWordsFollowTheWriter:
    def test_every_reason_the_runner_can_record_has_its_words(self) -> None:
        """The other way round: a reason ``run_cycle`` starts to write, and
        this producer cannot say, reddens here — a sentence that opens with
        a number or a path never matched words looked for at its start."""
        reasons = _the_reasons_the_runner_can_record()
        assert len(reasons) > 15, "the runner's reasons were not found"
        without = [reason for reason in reasons if not dossier.stop_words(reason)]
        assert not without, without


class TestTwoJudgeFamilies:
    def _cycle(self, tmp_path: Path) -> Cycle:
        second = Family(
            "s3",
            family="famille-inventee-2",
            model="autre-modele-juge",
            rows={
                "doc_a": _row("doc_a", kept=[SEVERE_M2]),
                "doc_b": _row("doc_b", state="PARITY", kept=[CREDIT_S1]),
            },
        )
        return Cycle(tmp_path, families=[Family(), second], panel=["doc_b", "doc_a"])

    def test_a_fault_found_by_both_families_is_said_to_be(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = self._cycle(tmp_path)

        _run(cycle, capsys)

        assert "Relevée aussi par : famille-inventee-2." in _page(cycle.out, "d1")
        assert "dont 1 relevée par les deux familles" in _index(cycle.out)

    def test_a_fault_one_family_kept_alone_is_not_said_found_by_the_other(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        """A fault is said to be found twice only when two families kept it."""
        cycle = self._cycle(tmp_path)

        _run(cycle, capsys)

        page = _page(cycle.out, "d1")
        alone = [
            block for block in page.split('<div class="item') if "date finale" in block
        ]
        assert alone, "the fault the second family did not keep is not shown"
        assert all("Relevée aussi par" not in block for block in alone)

    def test_two_judges_of_one_family_are_flagged(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(
            tmp_path,
            families=[Family(), Family("s3", model="autre-modele-juge")],
            panel=["doc_b", "doc_a"],
        )

        _run(cycle, capsys)

        assert "Deux juges de ce dossier appartiennent à la même famille" in _index(
            cycle.out
        )

    def test_families_that_compared_different_briefs_are_refused(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path, families=[Family(), Family("s3", brief="mapped")])

        code, out = _run(cycle, capsys)

        assert code == dossier.EXIT_REFUSED, out
        assert "compared against different briefs" in out
        assert not cycle.out.exists()

    def test_a_named_family_is_the_one_read(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = self._cycle(tmp_path)

        code, out = _run(cycle, capsys, **{"--judge": ["s3"]})

        assert code == dossier.EXIT_OK, out
        assert "families: 1 (order of the columns below: s3)" in out

    def test_a_named_family_that_is_not_there_is_a_missing_piece(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = self._cycle(tmp_path)

        code, out = _run(cycle, capsys, **{"--judge": ["s9"]})

        assert code == dossier.EXIT_REFUSED, out
        assert "missing piece: the verdicts of the judges" in out
        assert "no consensus of judge 's9'" in out


class TestTheReadingsOfEachFamily:
    def test_one_family_is_counted_alone(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)

        _run(cycle, capsys)

        index = _index(cycle.out)
        assert "1 famille de juges" in index
        assert "6 lectures" in index
        assert "lectures chacune" not in index

    def test_families_that_read_a_different_number_of_times_are_told_apart(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        """The families did not read the same number of times: one figure for
        all of them would be a lie."""
        cycle = Cycle(
            tmp_path,
            families=[
                Family(),
                Family("s3", family="famille-inventee-2", model="autre-modele", size=5),
            ],
        )

        _run(cycle, capsys)

        index = _index(cycle.out)
        assert "2 familles de juges" in index
        assert (
            "lectures par famille : famille-inventee : 6 et famille-inventee-2 : 5"
            in index
        )
        assert "lectures chacune" not in index

    def test_a_fault_found_by_several_families_says_several(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(
            tmp_path,
            families=[
                Family(),
                Family("s3", family="famille-inventee-2", model="autre-modele"),
                Family("s5", family="famille-inventee-3", model="autre-modele-3"),
            ],
        )

        _run(cycle, capsys)

        index = _index(cycle.out)
        assert "relevées par plusieurs familles" in index
        assert "par les deux familles" not in index


class TestWhatAJudgeFoundSevere:
    def test_the_severe_section_carries_the_three_sentences(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)

        _run(cycle, capsys)

        page = _page(cycle.out, "d1")
        severe = page.split("Ce que ces juges ont trouvé grave")[1]
        assert "une affirmation de notre rapport que le document dément" in severe
        for who, sentence in (
            ("Notre rapport affirme", "que le texte veut une règle unique."),
            ("Le document, lui, dit", _shown("Le document dit qu'il faut attendre.")),
            ("Le zero-shot, lui, lit", "que le texte demande de la patience."),
        ):
            assert who in severe, who
            assert sentence in severe, sentence
        assert "retenue par 5 lectures sur 6" in severe
        assert "Note du juge : relevée à deux lectures" in severe

    def test_the_central_observation_of_the_zero_shot_is_written(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)

        _run(cycle, capsys)

        severe = _page(cycle.out, "d1").split("Ce que ces juges ont trouvé grave")[1]
        assert _shown("Le zero-shot remarque, et notre rapport n'en dit rien") in severe
        assert "Le zero-shot remarque la date finale du texte." in severe
        assert "au centre du document" in severe

    def test_a_moderate_observation_is_not_written_as_severe(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)

        _run(cycle, capsys)

        assert "Le zero-shot remarque un détail mineur." not in _page(cycle.out, "d1")

    def test_the_credits_are_listed_apart_and_marked_as_not_counting(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)

        _run(cycle, capsys)

        page = _page(cycle.out, "d0")
        assert (
            "Ce que ces juges retiennent en faveur de notre rapport (1 point)" in page
        )
        assert (
            _shown("un aveu : le rapport dit lui-même ce qu'il n'a pas couvert") in page
        )
        assert "ne compte pas dans le verdict" in page

    def test_what_the_row_records_about_the_health_of_the_texts_is_written(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)
        cycle.rewrite_row(
            "l6",
            "doc_a",
            pipeline_degraded=True,
            pipeline_empty_acts=["III"],
            zeroshot_truncated=True,
        )

        _run(cycle, capsys)

        page = _page(cycle.out, "d1")
        assert "Notre rapport est arrivé dégradé pour ce document" in page
        assert "1 acte de notre rapport est vide." in page
        assert "La réponse du zero-shot a été coupée avant sa fin." in page


class TestTheReaderAndWhatIsLeft:
    def test_the_reader_counts_and_the_two_safeguards_are_written(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)

        _run(cycle, capsys)

        index = _index(cycle.out)
        assert "Ce qu'un lecteur apprend du rapport seul" in index
        assert "<td>notre rapport</td><td>7 (70 %)</td><td>1</td><td>10</td>" in index
        assert "<td>3 sur 4</td><td>1 sur 40</td>" in index
        assert "<td>la question bien posée</td><td>4 (40 %)</td>" in index
        assert "Les deux garde-fous sont passés" in index
        assert "95 % des affirmations" in index

    def test_a_reader_that_accepted_too_many_decoys_is_refused_on_the_page(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)
        table = json.loads(cycle.reader.read_text(encoding="utf-8"))
        table["decoys"]["lecteur-invente-1"] = [5, 40]
        cycle.reader.write_text(json.dumps(table), encoding="utf-8")

        _run(cycle, capsys)

        assert (
            "Mesure refusée par ses propres garde-fous : un lecteur a accepté plus "
            "de 5 % de leurres" in _index(cycle.out)
        )

    def test_readers_that_disagree_are_refused_on_the_page(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)
        table = json.loads(cycle.reader.read_text(encoding="utf-8"))
        table["agreement"] = [30, 40]
        cycle.reader.write_text(json.dumps(table), encoding="utf-8")

        _run(cycle, capsys)

        assert "s'accordent sur moins de 80 % des affirmations" in _index(cycle.out)

    def test_the_table_of_what_is_left_is_rendered(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)

        _run(cycle, capsys)

        index = _index(cycle.out)
        assert "<h2>Ce qui reste</h2>" in index
        assert "<h3>Ce qui reste</h3>" in index, "no heading outranks the page's"
        assert "<table>" in index and "se répare" in index


class TestTheTwoTextsSideBySide:
    def test_the_report_and_the_well_posed_zero_shot_are_both_shown(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)

        _run(cycle, capsys)

        side = _page(cycle.out, "d1").split("Les deux textes, côte à côte")[1]
        assert '<h3 class="coltitle">Notre rapport</h3>' in side
        assert "Le texte inventé cherche à faire admettre" in side
        assert '<h3 class="act">Acte I — cadrage</h3>' in side
        assert "<h3>Acte I — cadrage</h3>" not in side
        assert "Le zero-shot — La question bien posée" in side
        assert "La réponse inventée à la question bien posée" in side

    def test_the_compared_zero_shot_is_underneath_with_its_brief(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)

        _run(cycle, capsys)

        side = _page(cycle.out, "d1").split("Les deux textes, côte à côte")[1]
        assert "L’autre zero-shot — celui que les juges ont comparé" in side
        assert "La consigne générale (" in side, "its brief is written under it"
        assert "La réponse inventée à la consigne générale, sur le texte A." in side

    def test_a_tag_in_a_report_is_shown_never_executed(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        """``d0`` carries the report that holds a tag: the words are shown."""
        cycle = Cycle(tmp_path)

        _run(cycle, capsys)

        page = _page(cycle.out, "d0")
        assert "<script>" not in page
        assert "&lt;script&gt;alert('x')&lt;/script&gt;" in page

    def test_the_headings_of_the_report_do_not_outrank_the_page(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        """A report that carries its own ``##`` headings must not put them at
        the level of the page's sections: the reader would lose the plan."""
        cycle = Cycle(tmp_path)

        _run(cycle, capsys)

        page = _page(cycle.out, "d1")
        assert "<h2>Motifs transversaux</h2>" not in page
        assert "<h3>Motifs transversaux</h3>" in page
        assert "Un motif inventé traverse le texte." in page

    def test_a_code_block_of_the_report_never_pushes_the_page_sideways(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        """Seen on a recorded cycle: the anchors of the analysis are a code
        block with lines longer than the column, and the page scrolled
        sideways. There is no layout engine here: the token is shown whole,
        and the two rules that keep it inside the column are pinned."""
        cycle = Cycle(tmp_path)

        _run(cycle, capsys)

        page = _page(cycle.out, "d1")
        assert "<pre><code>ancres: " + "x" * 160 in page
        assert "grid-template-columns: minmax(0, 1fr) minmax(0, 1fr)" in page
        assert ".text pre { white-space: pre-wrap; overflow-wrap: anywhere; }" in page

    def test_a_well_posed_answer_that_is_not_in_the_dossier_is_said(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        """The column must not show a brief the answer does not answer."""
        cycle = Cycle(tmp_path)

        code, out = _run(
            cycle, capsys, **{"--witness-dir": None, "--without": ["witness"]}
        )

        assert code == dossier.EXIT_WITH_GAPS, out
        side = _page(cycle.out, "d1").split("Les deux textes, côte à côte")[1]
        assert "ne fait pas partie de ce dossier" in side
        assert "Le zero-shot — celui que les juges ont comparé" in side
        assert "La réponse inventée à la consigne générale, sur le texte A." in side

    @staticmethod
    def _texts_shown(page: str) -> str:
        """The side-by-side block: what the page shows of the texts."""
        return page.split('<div class="side">')[1].split("<footer>")[0]

    def test_the_headings_of_a_zero_shot_do_not_outrank_the_page(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        """A zero-shot answers in sections of its own: under the page's, never
        above them. Seen on a recorded cycle, where the compared answer
        opened on a title of its own."""
        cycle = Cycle(tmp_path)

        _run(cycle, capsys)

        shown = self._texts_shown(_page(cycle.out, "d1"))
        assert "<h1>" not in shown and "<h2>" not in shown
        assert "<h3>Réponse inventée</h3>" in shown
        assert "<h3>Réponse inventée à la question bien posée</h3>" in shown

    def test_the_headings_of_the_compared_zero_shot_stay_under_when_it_stands_alone(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)

        _run(cycle, capsys, **{"--witness-dir": None, "--without": ["witness"]})

        shown = self._texts_shown(_page(cycle.out, "d1"))
        assert "<h1>" not in shown and "<h2>" not in shown
        assert "<h3>Réponse inventée</h3>" in shown

    def test_a_witness_from_another_model_than_the_reports_is_said(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path, panel=["doc_b", "doc_a"])
        _arm(
            cycle.mapped,
            {
                "doc_a": _answer("doc_a", MAPPED_A, "mapped"),
                "doc_b": {
                    "provenance": {
                        "model": "autre-modele",
                        "prompt_name": "mapped",
                        "prompt_sha256": _sha("mapped"),
                    },
                    "opaque_id": "doc_b",
                    "answer": MAPPED_B,
                },
            },
        )

        _run(cycle, capsys)

        index = _index(cycle.out)
        assert "Pour d0, la réponse à la question bien posée vient d'un autre " in index
        assert (
            "Ce n’est pas le modèle qui a écrit les rapports (modele-invente)"
            in _page(cycle.out, "d0")
        )


# ---------------------------------------------------------------------------
# Loud failure
# ---------------------------------------------------------------------------


class TestAPieceIsMissing:
    def test_a_missing_piece_stops_the_run_and_names_itself(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)

        code, out = _run(cycle, capsys, **{"--witness-dir": None})

        assert code == dossier.EXIT_REFUSED, out
        assert "missing piece: the well-posed zero-shot" in out
        assert "--without witness builds without it, and the first page says so" in out
        assert not cycle.out.exists(), "a page was written anyway"

    @pytest.mark.parametrize(
        ("option", "piece", "words"),
        [
            (
                "--witness-dir",
                "witness",
                "la réponse du zero-shot à la question bien posée",
            ),
            ("--reader", "reader", "la mesure d'un lecteur qui n'a que le rapport"),
            ("--gaps", "gaps", "la table de ce qui reste"),
        ],
    )
    def test_every_waivable_piece_is_named_when_waived(
        self,
        tmp_path: Path,
        capsys: _CAPTURE,
        option: str,
        piece: str,
        words: str,
    ) -> None:
        cycle = Cycle(tmp_path)

        code, out = _run(cycle, capsys, **{option: None, "--without": [piece]})

        assert code == dossier.EXIT_WITH_GAPS, out
        assert f"gaps: 1\n  - all: {dossier.PIECES[piece].console}\n" in out
        index = _index(cycle.out)
        assert (
            "Ce dossier est incomplet — il ne tient pas lieu de celui du cycle" in index
        )
        assert f"<li>{_shown(words)} — pour aucun des documents</li>" in index

    def test_the_record_of_the_cycle_is_waivable_too(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path, with_record=False)

        code, out = _run(cycle, capsys, **{"--without": ["cycle-record"]})

        assert code == dossier.EXIT_WITH_GAPS, out
        words = dossier.PIECES["cycle-record"].words
        assert f"<li>{_shown(words)} — pour aucun des documents</li>" in _index(
            cycle.out
        )

    def test_without_a_panel_the_labels_say_they_are_file_order(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        """No panel asked for, none recorded: the labels are file order, and
        they say so — a ``d<N>`` there would be a position nobody holds."""
        cycle = Cycle(tmp_path, with_record=False)

        _code, out = _run(
            cycle, capsys, **{"--panel-file": None, "--without": ["cycle-record"]}
        )

        assert "labels: s<N> = state-file order — not a panel position" in out
        assert sorted(_labels_of(out)) == ["s0", "s1"]
        assert (cycle.out / "document-s1.html").is_file()
        assert "Numéro dans l’ordre des fichiers" in _page(cycle.out, "s1")

    @pytest.mark.parametrize(
        "content",
        [None, "", "# un commentaire, rien d'autre\n"],
        ids=["absent", "vide", "commentaire"],
    )
    def test_a_panel_file_that_cannot_be_read_refuses_the_run(
        self, tmp_path: Path, capsys: _CAPTURE, content: Optional[str]
    ) -> None:
        cycle = Cycle(tmp_path)
        broken = tmp_path / "panel-refuse.txt"
        if content is not None:
            broken.write_text(content, encoding="utf-8")

        code, out = _run(cycle, capsys, **{"--panel-file": str(broken)})

        assert code == dossier.EXIT_REFUSED, out
        assert "panel file refused: " in out
        assert "panel-refuse.txt" in out
        assert _labels_of(out) == [], out
        assert not cycle.out.exists()

    def test_the_recorded_panel_is_the_one_read_by_default(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)

        _code, out = _run(cycle, capsys, **{"--panel-file": None})

        assert "labels: d<N> = position in the panel file (" in out
        assert sorted(_labels_of(out)) == ["d0", "d1"], out

    def test_the_reports_and_the_judges_are_never_waived(self) -> None:
        assert set(dossier.WAIVABLE) <= set(dossier.PIECES)
        assert "report" not in dossier.WAIVABLE
        assert "judges" not in dossier.WAIVABLE

    def test_a_cycle_without_frozen_text_stops_the_run(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)
        (cycle.cycle / "judged_text" / "MANIFEST.json").unlink()

        code, out = _run(cycle, capsys)

        assert code == dossier.EXIT_REFUSED, out
        assert "missing piece: the frozen judged text" in out
        assert "--without" not in out

    def test_a_cycle_without_judges_stops_the_run(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)
        for family in cycle.families:
            folder = cycle.family_dir(family)
            for path in folder.iterdir():
                path.unlink()
            folder.rmdir()

        code, out = _run(cycle, capsys)

        assert code == dossier.EXIT_REFUSED, out
        assert "missing piece: the verdicts of the judges" in out
        assert "--without" not in out


class TestWhatWasReadIsWhatIsShown:
    def test_a_frozen_text_that_no_longer_reproduces_its_fingerprint_is_refused(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)
        (cycle.cycle / "judged_text" / "doc_a.txt").write_text(
            "un autre texte, inventé\n", encoding="utf-8"
        )

        code, out = _run(cycle, capsys)

        assert code == dossier.EXIT_REFUSED, out
        assert "record refused: the frozen judged text" in out
        assert (
            "does not reproduce its fingerprint (entry 1 of 2 in judged_text/)" in out
        )
        assert "doc_a" not in out
        assert not cycle.out.exists()

    def test_a_family_that_read_another_text_is_refused(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(
            tmp_path,
            families=[
                Family(
                    judged_sha={
                        "doc_a": _sha("un autre texte"),
                        "doc_b": _sha(REPORT_B),
                    }
                )
            ],
        )

        code, out = _run(cycle, capsys)

        assert code == dossier.EXIT_REFUSED, out
        assert "read another text than the frozen one of d1" in out
        assert "another cycle's consensus" in out

    def test_a_zero_shot_that_is_not_the_one_the_judges_read_is_refused(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)
        other = _arm(
            tmp_path / "zeroshot_other",
            {
                "doc_a": _answer("doc_a", "une autre réponse inventée\n", "generic"),
                "doc_b": _answer("doc_b", GENERIC_B, "generic"),
            },
        )

        code, out = _run(cycle, capsys, **{"--zeroshot-dir": str(other)})

        assert code == dossier.EXIT_REFUSED, out
        assert "record refused: the compared zero-shot" in out
        assert "compared d1 with another zero-shot answer" in out

    def test_a_witness_carrying_the_generic_brief_is_refused(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)
        witness = _arm(
            tmp_path / "witness_generic",
            {
                "doc_a": _answer("doc_a", GENERIC_A, "generic"),
                "doc_b": _answer("doc_b", GENERIC_B, "generic"),
            },
        )

        code, out = _run(cycle, capsys, **{"--witness-dir": str(witness)})

        assert code == dossier.EXIT_REFUSED, out
        assert "holds answers to the generic brief" in out
        assert "the compared zero-shot, not the well-posed one" in out

    def test_a_witness_whose_answers_carry_no_brief_is_refused(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)
        witness = _arm(
            tmp_path / "witness_unstamped",
            {"doc_a": {"opaque_id": "doc_a", "answer": MAPPED_A}},
        )

        code, out = _run(cycle, capsys, **{"--witness-dir": str(witness)})

        assert code == dossier.EXIT_REFUSED, out
        assert "carry no brief" in out

    def test_a_witness_mixing_two_briefs_is_refused(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)
        witness = _arm(
            tmp_path / "witness_mixed",
            {
                "doc_a": _answer("doc_a", MAPPED_A, "mapped"),
                "doc_b": _answer("doc_b", GENERIC_B, "generic"),
            },
        )

        code, out = _run(cycle, capsys, **{"--witness-dir": str(witness)})

        assert code == dossier.EXIT_REFUSED, out
        assert "mixes briefs (generic, mapped)" in out

    def test_a_witness_holding_one_document_only_is_a_gap_for_that_document(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path, panel=["doc_b", "doc_a"])
        (cycle.mapped / "doc_b.json").unlink()

        code, out = _run(cycle, capsys)

        assert code == dossier.EXIT_WITH_GAPS, out
        assert "gaps: 1\n  - d0: the well-posed zero-shot\n" in out
        index = _index(cycle.out)
        assert (
            "<li>la réponse du zero-shot à la question bien posée — document d0</li>"
            in index
        )
        page = _page(cycle.out, "d0")
        assert "Il manque quelque chose pour ce document :" in page
        assert "La réponse du zero-shot manque pour ce document." in page

    def test_a_record_that_is_not_json_is_refused_by_entry(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)
        (cycle.cycle / "cycle.json").write_text("{not json", encoding="utf-8")

        code, out = _run(cycle, capsys)

        assert code == dossier.EXIT_REFUSED, out
        assert "record refused: the record of the cycle" in out
        assert "cannot be read as JSON" in out


class TestACodeWithoutWords:
    def test_a_state_this_producer_does_not_know_stops_the_run_before_writing(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)
        cycle.rewrite_row("l6", "doc_a", state="NOUVEL_ETAT")

        code, out = _run(cycle, capsys)

        assert code == dossier.EXIT_REFUSED, out
        assert "record refused: the verdicts of the judges" in out
        assert "state 'NOUVEL_ETAT' has no words in this producer" in out
        assert not cycle.out.exists(), "a page was written before the refusal"

    def test_an_item_code_this_producer_does_not_know_stops_the_run(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)
        cycle.rewrite_row("l6", "doc_a", kept=[dict(SEVERE_M2, code="X9")])

        code, out = _run(cycle, capsys)

        assert code == dossier.EXIT_REFUSED, out
        assert "item code 'X9' has no words in this producer" in out
        assert not cycle.out.exists()

    def test_a_row_with_no_verdict_at_all_is_written_as_unconcluded(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)
        cycle.rewrite_row("l6", "doc_a", state=None)

        code, out = _run(cycle, capsys)

        assert code == dossier.EXIT_OK, out
        assert "Non conclu" in _index(cycle.out)


class TestTheOutput:
    def test_an_output_git_would_track_is_refused(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)
        tracked = REPO_ROOT / "docs" / "panel_dossier_408"
        try:
            code, out = _run(cycle, capsys, **{"--out": str(tracked)})

            assert code == dossier.EXIT_REFUSED, out
            assert "output refused" in out
            assert not tracked.exists()
        finally:
            # A guard that lets the pages through must not leave them in the tree.
            shutil.rmtree(tracked, ignore_errors=True)

    def test_an_existing_dossier_is_replaced_only_when_told(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)
        _run(cycle, capsys)
        stale = cycle.out / "document-d9.html"
        stale.write_text("<html>ancienne page</html>", encoding="utf-8")
        record = json.loads((cycle.out / "BUILD.json").read_text(encoding="utf-8"))
        record["files"].append("document-d9.html")
        _write_json(cycle.out / "BUILD.json", record)

        code, out = _run(cycle, capsys)

        assert code == dossier.EXIT_REFUSED, out
        assert "output refused" in out and "--overwrite" in out
        assert stale.is_file(), "a file was removed without being told to"

        code, out = _run(cycle, capsys, **{"--overwrite": True})

        assert code == dossier.EXIT_OK, out
        assert not stale.exists(), "the stale page outlived the dossier it was of"

    def test_a_file_this_producer_did_not_record_is_never_removed(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)
        _run(cycle, capsys)
        mine = cycle.out / "notes.txt"
        mine.write_text("à moi", encoding="utf-8")

        code, out = _run(cycle, capsys, **{"--overwrite": True})

        assert code == dossier.EXIT_REFUSED, out
        assert "holds files this producer did not record: notes.txt" in out
        assert mine.read_text(encoding="utf-8") == "à moi"
        assert (cycle.out / "index.html").is_file()

    def test_a_folder_that_never_was_a_dossier_is_refused(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)
        cycle.out.mkdir(parents=True)
        (cycle.out / "autre.html").write_text("x", encoding="utf-8")

        code, out = _run(cycle, capsys, **{"--overwrite": True})

        assert code == dossier.EXIT_REFUSED, out
        assert "did not record (no BUILD.json there)" in out
        assert (cycle.out / "autre.html").is_file()

    def test_pages_are_written_as_utf8_with_unix_newlines(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path)

        _run(cycle, capsys)

        raw = (cycle.out / "index.html").read_bytes()
        assert b"\r\n" not in raw
        assert "Aucun appel de modèle".encode("utf-8") in raw
        assert "à côté".encode("utf-8") in raw


# ---------------------------------------------------------------------------
# The notice, and the document no judge read
# ---------------------------------------------------------------------------


class TestTheNotice:
    def test_a_notice_document_is_shown_as_one_and_is_no_gap(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path, panel=["doc_b", "doc_a"])
        cycle.notice("doc_b")
        cycle.drop_row(doc="doc_b")

        code, out = _run(cycle, capsys)

        assert code == dossier.EXIT_OK, out
        assert "gaps: 0" in out
        assert "2 texts, 1 judged, 1 notice, 0 unjudged" in out
        index = _index(cycle.out)
        assert '<td class="unjudged">avis, non jugé</td>' in index
        assert "1 document classé non argumentatif" in index
        page = _page(cycle.out, "d0")
        assert "Le projet a classé ce document non argumentatif" in page
        assert "Le verdict des juges" not in page
        assert "Le texte inventé parle d'une file" in page

    def test_a_notice_the_judges_read_anyway_shows_both_and_hides_neither(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path, panel=["doc_b", "doc_a"])
        cycle.notice("doc_b")

        code, out = _run(cycle, capsys)

        assert code == dossier.EXIT_OK, out
        assert "gaps: 0" in out
        index = _index(cycle.out)
        assert "Apporte, avec une faute grave retenue" in index
        assert "Le projet a classé le document d0 non argumentatif" in index
        assert "un texte a pourtant été écrit pour lui, que des juges ont lu" in index
        page = _page(cycle.out, "d0")
        assert "des juges l'ont lu" in page
        assert "Le verdict des juges" in page

    def test_the_verdicts_on_a_notice_are_shown_but_never_counted(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        """They measure a text the project did not write as a report: left in
        the table, out of the totals — and the totals say so."""
        cycle = Cycle(tmp_path, panel=["doc_b", "doc_a"])
        cycle.notice("doc_b")

        _run(cycle, capsys)

        index = _index(cycle.out)
        assert "Sur 1 verdict, sans 1 porté par un document classé non " in index
        assert "il n'entre pas dans les totaux du bas de cette page" in index
        assert "Sur 2 verdicts" not in index
        # … and the row itself says what it is: a reader who stops at the
        # table must not take it for the row of a report.
        assert (
            '<td class="doc"><a href="document-d0.html">d0</a><br>'
            '<span class="small">classé non argumentatif</span></td>' in index
        )

    def test_a_document_no_judge_read_is_a_gap_and_the_page_says_so(
        self, tmp_path: Path, capsys: _CAPTURE
    ) -> None:
        cycle = Cycle(tmp_path, panel=["doc_b", "doc_a"])
        cycle.drop_row(doc="doc_b")

        code, out = _run(cycle, capsys)

        assert code == dossier.EXIT_WITH_GAPS, out
        assert "gaps: 1\n  - d0: the verdicts of the judges\n" in out
        index = _index(cycle.out)
        assert "1 non jugé" in index
        assert "<li>le verdict des juges — document d0</li>" in index
        page = _page(cycle.out, "d0")
        assert "Aucun juge n’a lu ce document" in page
        assert "Ces juges n’ont pas lu ce document." in page


# ---------------------------------------------------------------------------
# The vocabulary is the judge's own
# ---------------------------------------------------------------------------


class TestTheVocabularyIsTheJudgesOwn:
    def test_every_state_and_code_of_the_grid_has_its_words(self) -> None:
        from scripts.dataset import judge_panel

        assert set(judge_panel.STATES) | {dossier.UNPARSED} <= set(dossier.STATE_WORDS)
        assert set(judge_panel.ITEM_CODES) == set(dossier.CODE_WORDS)
        assert set(dossier.CORE_CODES) == set(judge_panel.CORE_SURPLUS_CODES)

    def test_the_comparator_brief_is_read_the_way_the_judge_reads_it(self) -> None:
        from scripts.dataset import judge_panel

        for record in (
            {},
            {"zeroshot_prompt": {"name": "generic"}},
            {"zeroshot_prompt": {"name": "mapped"}},
            {"zeroshot_prompt": {"name": ""}},
            {"zeroshot_prompt": "mapped"},
        ):
            assert dossier.recorded_comparator_prompt(record) == (
                judge_panel.recorded_comparator_prompt(record)
            ), record

    def test_an_answer_brief_is_read_the_way_the_judge_reads_it(self) -> None:
        from scripts.dataset import judge_panel

        for record in (
            {},
            {"provenance": {"prompt_name": "mapped"}},
            {"provenance": {"prompt_name": "generic"}},
            {"provenance": {"prompt_name": "briefed"}},
            {"provenance": "mapped"},
        ):
            provenance = record.get("provenance")
            stamp = provenance if isinstance(provenance, dict) else {}
            answer = dossier.Answer(
                text="x", model=None, prompt=stamp.get("prompt_name"), prompt_sha=None
            )
            assert dossier.answer_brief(answer) == (
                judge_panel.zeroshot_record_prompt(record)["name"]
            ), record


# ---------------------------------------------------------------------------
# The producer is keyless
# ---------------------------------------------------------------------------

_PROBE_HEAD = (
    "import json, os, sys\n"
    "before = dict(os.environ)\n"
    "from scripts.panel import build_dossier as dossier\n"
)
_PROBE_TAIL = (
    "changed = sorted(k for k in set(os.environ) | set(before)\n"
    "                 if os.environ.get(k) != before.get(k))\n"
    "print('PROBE ' + json.dumps({'runtime': loaded, 'changed': changed}))\n"
)


def _probe(source: str, *args: str) -> Dict[str, Any]:
    """Run a script in a fresh interpreter, from the checkout's root."""
    completed = subprocess.run(
        [sys.executable, "-c", source, *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=str(REPO_ROOT),
        timeout=900,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr[-2000:]
    lines = [
        line for line in completed.stdout.splitlines() if line.startswith("PROBE ")
    ]
    assert len(lines) == 1, completed.stdout[-2000:]
    report: Dict[str, Any] = json.loads(lines[0][len("PROBE ") :])
    return report


class TestTheProducerIsKeyless:
    def test_importing_it_loads_nothing_of_the_package_and_changes_no_key(
        self,
    ) -> None:
        report = _probe(
            _PROBE_HEAD
            + "loaded = sorted(m for m in sys.modules if m.split('.')[0] in %r)\n"
            % (HEAVY + ("argumentation_analysis",),)
            + _PROBE_TAIL
        )

        assert report == {"runtime": [], "changed": []}, report

    def test_a_full_build_loads_no_runtime_and_changes_no_key(
        self, tmp_path: Path
    ) -> None:
        """The dossier is written from records: it must not pull the
        pipeline's runtime, and it must not put a key in the environment. A
        state is there to be read (the notice), as on a real cycle."""
        cycle = Cycle(tmp_path, panel=["doc_b", "doc_a"])
        cycle.notice("doc_b")
        cycle.drop_row(doc="doc_b")

        report = _probe(
            _PROBE_HEAD
            + "code = dossier.main(json.loads(sys.argv[1]))\n"
            + "loaded = sorted(m for m in sys.modules if m.split('.')[0] in %r)\n"
            % (HEAVY,)
            + _PROBE_TAIL,
            json.dumps(cycle.argv()),
        )
        assert (cycle.out / "index.html").is_file()

        assert report == {"runtime": [], "changed": []}, report
